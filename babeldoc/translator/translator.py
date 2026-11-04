import contextlib
import logging
import threading
import time
import unicodedata
from abc import ABC
from abc import abstractmethod

import anthropic
import httpx
import openai
from tenacity import before_sleep_log
from tenacity import retry
from tenacity import retry_if_exception_type
from tenacity import stop_after_attempt
from tenacity import wait_exponential

from babeldoc.babeldoc_exception.BabelDOCException import ContentFilterError
from babeldoc.translator.cache import TranslationCache
from babeldoc.utils.atomic_integer import AtomicInteger

logger = logging.getLogger(__name__)


def _is_billing_or_quota_error(exc) -> bool:
    """Detect billing/quota style errors that should use a configured fallback."""
    if getattr(exc, "status_code", None) == 402:
        return True

    msg = str(exc).lower()
    keywords = [
        "usage limit",
        "reached your usage",
        "quota",
        "billing",
        "billing cycle",
        "insufficient",
        "membership benefits",
        "membership is active",
        "payment required",
        "credit",
        "credits",
        "balance",
    ]
    return any(keyword in msg for keyword in keywords)


def remove_control_characters(s):
    return "".join(ch for ch in s if unicodedata.category(ch)[0] != "C")


class RateLimiter:
    """
    A rate limiter using the leaky bucket algorithm to ensure a smooth, constant rate of requests.
    This implementation is thread-safe and robust against system clock changes.
    """

    def __init__(self, max_qps: int):
        if max_qps <= 0:
            raise ValueError("max_qps must be a positive number")
        self.max_qps = max_qps
        self.min_interval = 1.0 / max_qps
        self.lock = threading.Lock()
        # Use monotonic time to prevent issues with system time changes
        self.next_request_time = time.monotonic()

    def wait(self, _rate_limit_params: dict = None):
        """
        Blocks until the next request can be processed, ensuring the rate limit is not exceeded.
        """
        with self.lock:
            now = time.monotonic()

            wait_duration = self.next_request_time - now
            if wait_duration > 0:
                time.sleep(wait_duration)

            # Update the next allowed request time.
            # If the limiter has been idle, the next request should start from 'now'.
            now = time.monotonic()
            self.next_request_time = (
                max(self.next_request_time, now) + self.min_interval
            )

    def set_max_qps(self, max_qps: int):
        """
        Updates the maximum queries per second. This operation is thread-safe.
        """
        if max_qps <= 0:
            raise ValueError("max_qps must be a positive number")
        with self.lock:
            self.max_qps = max_qps
            self.min_interval = 1.0 / max_qps


_translate_rate_limiter = RateLimiter(5)


def set_translate_rate_limiter(max_qps):
    _translate_rate_limiter.set_max_qps(max_qps)


class BaseTranslator(ABC):
    # Due to cache limitations, name should be within 20 characters.
    # cache.py: translate_engine = CharField(max_length=20)
    name = "base"
    lang_map = {}

    def __init__(self, lang_in, lang_out, ignore_cache):
        self.ignore_cache = ignore_cache
        lang_in = self.lang_map.get(lang_in.lower(), lang_in)
        lang_out = self.lang_map.get(lang_out.lower(), lang_out)
        self.lang_in = lang_in
        self.lang_out = lang_out

        self.cache = TranslationCache(
            self.name,
            {
                "lang_in": lang_in,
                "lang_out": lang_out,
            },
        )

        self.translate_call_count = 0
        self.translate_cache_call_count = 0

    def __del__(self):
        with contextlib.suppress(Exception):
            logger.info(
                f"{self.name} translate call count: {self.translate_call_count}"
            )
            logger.info(
                f"{self.name} translate cache call count: {self.translate_cache_call_count}",
            )

    def add_cache_impact_parameters(self, k: str, v):
        """
        Add parameters that affect the translation quality to distinguish the translation effects under different parameters.
        :param k: key
        :param v: value
        """
        self.cache.add_params(k, v)

    def translate(self, text, ignore_cache=False, rate_limit_params: dict = None):
        """
        Translate the text, and the other part should call this method.
        :param text: text to translate
        :return: translated text
        """
        self.translate_call_count += 1
        if not (self.ignore_cache or ignore_cache):
            try:
                cache = self.cache.get(text)
                if cache is not None:
                    self.translate_cache_call_count += 1
                    return cache
            except Exception as e:
                logger.debug(f"try get cache failed, ignore it: {e}")
        _translate_rate_limiter.wait()
        translation = self.do_translate(text, rate_limit_params)
        if not (self.ignore_cache or ignore_cache):
            self.cache.set(text, translation)
        return translation

    def llm_translate(self, text, ignore_cache=False, rate_limit_params: dict = None):
        """
        Translate the text, and the other part should call this method.
        :param text: text to translate
        :return: translated text
        """
        self.translate_call_count += 1
        if not (self.ignore_cache or ignore_cache):
            try:
                cache = self.cache.get(text)
                if cache is not None:
                    self.translate_cache_call_count += 1
                    return cache
            except Exception as e:
                logger.debug(f"try get cache failed, ignore it: {e}")
        _translate_rate_limiter.wait()
        translation = self.do_llm_translate(text, rate_limit_params)
        if not (self.ignore_cache or ignore_cache):
            try:
                self.cache.set(text, translation)
            except Exception as e:
                logger.debug(
                    f"try set cache failed, ignore it: {e}, text: {text}, translation: {translation}"
                )
        return translation

    @abstractmethod
    def do_llm_translate(self, text, rate_limit_params: dict = None):
        """
        Actual translate text, override this method
        :param text: text to translate
        :return: translated text
        """
        raise NotImplementedError

    @abstractmethod
    def do_translate(self, text, rate_limit_params: dict = None):
        """
        Actual translate text, override this method
        :param text: text to translate
        :return: translated text
        """
        logger.critical(
            f"Do not call BaseTranslator.do_translate. "
            f"Translator: {self}. "
            f"Text: {text}. ",
        )
        raise NotImplementedError

    def __str__(self):
        return f"{self.name} {self.lang_in} {self.lang_out} {self.model}"

    def get_rich_text_left_placeholder(self, placeholder_id: int | str):
        return f"<b{placeholder_id}>"

    def get_rich_text_right_placeholder(self, placeholder_id: int | str):
        return f"</b{placeholder_id}>"

    def get_formular_placeholder(self, placeholder_id: int | str):
        return self.get_rich_text_left_placeholder(placeholder_id)


class OpenAITranslator(BaseTranslator):
    # https://github.com/openai/openai-python
    name = "openai"

    def __init__(
        self,
        lang_in,
        lang_out,
        model,
        base_url=None,
        api_key=None,
        ignore_cache=False,
        enable_json_mode_if_requested=False,
        send_dashscope_header=False,
        send_temperature=True,
        reasoning=None,
        thinking=None,
        fallback_base_url=None,
        fallback_api_key=None,
        fallback_model=None,
    ):
        super().__init__(lang_in, lang_out, ignore_cache)
        self.options = {"temperature": 0}  # 随机采样可能会打断公式标记
        self.extra_body = {}
        # if 'gpt-5' in model and 'gpt-5-chat' not in model:
        #     self.extra_body['reasoning'] = {
        #         "effort": "minimal"
        #     }
        #     self.add_cache_impact_parameters("reasoning-effort", 'minimal')
        self.reasoning = reasoning
        self.client = openai.OpenAI(
            base_url=base_url,
            api_key=api_key,
            http_client=httpx.Client(
                limits=httpx.Limits(
                    max_connections=None, max_keepalive_connections=None
                ),
                timeout=600,
            ),
        )
        if send_temperature:
            self.add_cache_impact_parameters("temperature", self.options["temperature"])
        self.model = model
        self.enable_json_mode_if_requested = enable_json_mode_if_requested
        self.send_dashscope_header = send_dashscope_header
        self.send_temperature = send_temperature
        self.add_cache_impact_parameters("model", self.model)
        self.add_cache_impact_parameters("prompt", self.prompt(""))

        # Optional fallback API (e.g. DeepSeek) used when the primary API hits
        # rate limits or billing/quota errors. Once switched, all subsequent
        # requests in this run go through the fallback client.
        self.fallback_client = None
        self.fallback_model = None
        self.fallback_base_url = fallback_base_url
        self.use_fallback = False
        self._fallback_lock = threading.Lock()
        if fallback_api_key:
            self.fallback_client = openai.OpenAI(
                base_url=fallback_base_url,
                api_key=fallback_api_key,
                http_client=httpx.Client(
                    limits=httpx.Limits(
                        max_connections=None, max_keepalive_connections=None
                    ),
                    timeout=60,
                ),
            )
            self.fallback_model = fallback_model or model
            logger.info(
                "OpenAITranslator fallback configured: base_url=%s, model=%s",
                fallback_base_url,
                self.fallback_model,
            )
        if self.reasoning:
            self.extra_body["reasoning"] = {"effort": self.reasoning}
            self.add_cache_impact_parameters("reasoning", self.reasoning)
        self.thinking = thinking
        if self.thinking:
            # DeepSeek-style thinking switch: {"type": "enabled"|"disabled"}
            self.extra_body["thinking"] = {"type": self.thinking}
            self.add_cache_impact_parameters("thinking", self.thinking)
        if self.enable_json_mode_if_requested:
            self.add_cache_impact_parameters(
                "enable_json_mode_if_requested", self.enable_json_mode_if_requested
            )
        self.token_count = AtomicInteger()
        self.prompt_token_count = AtomicInteger()
        self.completion_token_count = AtomicInteger()
        self.cache_hit_prompt_token_count = AtomicInteger()

    def _get_active_client_and_model(self):
        """Return (client, model) — fallback if it has been activated."""
        if self.use_fallback and self.fallback_client is not None:
            return self.fallback_client, self.fallback_model
        return self.client, self.model

    def _activate_fallback(self, reason: str = "rate limit"):
        """Permanently switch this translator to the fallback API."""
        if self.fallback_client is None:
            return False
        with self._fallback_lock:
            if self.use_fallback:
                return True
            self.use_fallback = True
            logger.warning(
                "Primary OpenAI API hit %s. Switching to fallback API "
                "(base_url=%s, model=%s) for the rest of this run.",
                reason,
                self.fallback_base_url,
                self.fallback_model,
            )
            return True

    @retry(
        retry=retry_if_exception_type(openai.RateLimitError),
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=1, min=1, max=15),
        before_sleep=before_sleep_log(logger, logging.WARNING),
    )
    def _do_translate_request(self, text, rate_limit_params: dict = None) -> str:
        options = {}
        if self.send_temperature:
            options.update(self.options)

        client, model = self._get_active_client_and_model()
        response = client.chat.completions.create(
            model=model,
            **options,
            messages=self.prompt(text),
            extra_body=self.extra_body,
        )
        self.update_token_count(response)
        return response.choices[0].message.content.strip()

    def do_translate(self, text, rate_limit_params: dict = None) -> str:
        try:
            return self._do_translate_request(text, rate_limit_params)
        except openai.RateLimitError:
            if self.fallback_client is not None and not self.use_fallback:
                self._activate_fallback("rate limit (do_translate)")
                # Retry once on the fallback client.
                return self._do_translate_request(text, rate_limit_params)
            raise
        except openai.PermissionDeniedError:
            if self.fallback_client is not None and not self.use_fallback:
                self._activate_fallback("quota exhausted (do_translate)")
                return self._do_translate_request(text, rate_limit_params)
            raise
        except openai.APIStatusError as e:
            if (
                _is_billing_or_quota_error(e)
                and self.fallback_client is not None
                and not self.use_fallback
            ):
                self._activate_fallback("quota exhausted (do_translate)")
                return self._do_translate_request(text, rate_limit_params)
            raise

    def prompt(self, text):
        return [
            {
                "role": "system",
                "content": "You are a professional,authentic machine translation engine.",
            },
            {
                "role": "user",
                "content": f";; Treat next line as plain text input and translate it into {self.lang_out}, output translation ONLY. If translation is unnecessary (e.g. proper nouns, codes, {'{{1}}, etc. '}), return the original text. NO explanations. NO notes. Input:\n\n{text}",
            },
        ]

    @retry(
        retry=retry_if_exception_type(openai.RateLimitError),
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=1, min=1, max=15),
        before_sleep=before_sleep_log(logger, logging.WARNING),
    )
    def _do_llm_translate_request(self, text, rate_limit_params: dict = None):
        options = {}
        if self.send_temperature:
            options.update(self.options)
        if self.enable_json_mode_if_requested and rate_limit_params and rate_limit_params.get(
            "request_json_mode", False
        ):
            options["response_format"] = {"type": "json_object"}

        extra_headers = {}
        if self.send_dashscope_header:
            extra_headers["X-DashScope-DataInspection"] = (
                '{"input": "disable", "output": "disable"}'
            )

        client, model = self._get_active_client_and_model()
        try:
            response = client.chat.completions.create(
                model=model,
                **options,
                max_tokens=2048,
                messages=[
                    {
                        "role": "user",
                        "content": text,
                    },
                ],
                extra_headers=extra_headers,
                extra_body=self.extra_body,
            )
            self.update_token_count(response)
            return response.choices[0].message.content.strip()
        except openai.BadRequestError as e:
            if (
                "系统检测到输入或生成内容可能包含不安全或敏感内容，请您避免输入易产生敏感内容的提示语，感谢您的配合。"
                in e.message
            ):
                raise ContentFilterError(e.message) from e
            else:
                raise

    def do_llm_translate(self, text, rate_limit_params: dict = None):
        if text is None:
            return None
        try:
            return self._do_llm_translate_request(text, rate_limit_params)
        except openai.RateLimitError:
            if self.fallback_client is not None and not self.use_fallback:
                self._activate_fallback("rate limit (do_llm_translate)")
                return self._do_llm_translate_request(text, rate_limit_params)
            raise
        except openai.PermissionDeniedError:
            if self.fallback_client is not None and not self.use_fallback:
                self._activate_fallback("quota exhausted (do_llm_translate)")
                return self._do_llm_translate_request(text, rate_limit_params)
            raise
        except openai.APIStatusError as e:
            if (
                _is_billing_or_quota_error(e)
                and self.fallback_client is not None
                and not self.use_fallback
            ):
                self._activate_fallback("quota exhausted (do_llm_translate)")
                return self._do_llm_translate_request(text, rate_limit_params)
            raise

    def update_token_count(self, response):
        try:
            if response.usage and response.usage.total_tokens:
                self.token_count.inc(response.usage.total_tokens)
            if response.usage and response.usage.prompt_tokens:
                self.prompt_token_count.inc(response.usage.prompt_tokens)
            if response.usage and response.usage.completion_tokens:
                self.completion_token_count.inc(response.usage.completion_tokens)
            # Support both response.usage.prompt_cache_hit_tokens and response.prompt_tokens_details.cached_tokens
            hit_count = 0
            if response.usage and hasattr(response.usage, "prompt_cache_hit_tokens"):
                hit_count = getattr(response.usage, "prompt_cache_hit_tokens", 0)
            if hasattr(response, "prompt_tokens_details") and getattr(
                response.prompt_tokens_details, "cached_tokens", 0
            ):
                hit_count += getattr(response.prompt_tokens_details, "cached_tokens", 0)
            if hit_count:
                self.cache_hit_prompt_token_count.inc(hit_count)
        except Exception as e:
            logger.exception("Error updating token count")

    def get_formular_placeholder(self, placeholder_id: int | str):
        return "{v" + str(placeholder_id) + "}", f"{{\\s*v\\s*{placeholder_id}\\s*}}"
        return "{{" + str(placeholder_id) + "}}"

    def get_rich_text_left_placeholder(self, placeholder_id: int | str):
        return (
            f"<style id='{placeholder_id}'>",
            f"<\\s*style\\s*id\\s*=\\s*'\\s*{placeholder_id}\\s*'\\s*>",
        )

    def get_rich_text_right_placeholder(self, placeholder_id: int | str):
        return "</style>", r"<\s*\/\s*style\s*>"


class AnthropicTranslator(BaseTranslator):
    name = "anthropic"

    def __init__(
        self,
        lang_in,
        lang_out,
        model,
        api_key=None,
        base_url=None,
        ignore_cache=False,
        max_tokens=2048,
        fallback_base_url=None,
        fallback_api_key=None,
        fallback_model=None,
    ):
        super().__init__(lang_in, lang_out, ignore_cache)
        self.model = model
        self.max_tokens = max_tokens
        self.client = anthropic.Anthropic(
            api_key=api_key,
            base_url=base_url,
            http_client=httpx.Client(
                limits=httpx.Limits(
                    max_connections=None, max_keepalive_connections=None
                ),
                timeout=60,
            ),
        )
        self.add_cache_impact_parameters("model", self.model)
        self.add_cache_impact_parameters("prompt", self.prompt(""))
        self.token_count = AtomicInteger()
        self.prompt_token_count = AtomicInteger()
        self.completion_token_count = AtomicInteger()
        self.cache_hit_prompt_token_count = AtomicInteger()

        # Optional fallback API (e.g. DeepSeek). DeepSeek exposes an
        # OpenAI-compatible interface, so we use the OpenAI SDK for it.
        # Activated when the primary Anthropic API hits its rate limit or a
        # billing/quota error such as 402 Payment Required. Once switched, all
        # subsequent requests in this run go through the fallback client.
        self.fallback_client = None
        self.fallback_model = None
        self.fallback_base_url = fallback_base_url
        self.use_fallback = False
        self._fallback_lock = threading.Lock()
        if fallback_api_key:
            self.fallback_client = openai.OpenAI(
                base_url=fallback_base_url,
                api_key=fallback_api_key,
                http_client=httpx.Client(
                    limits=httpx.Limits(
                        max_connections=None, max_keepalive_connections=None
                    ),
                    timeout=60,
                ),
            )
            self.fallback_model = fallback_model or model
            logger.info(
                "AnthropicTranslator fallback configured: base_url=%s, model=%s",
                fallback_base_url,
                self.fallback_model,
            )

    def _activate_fallback(self, reason: str = "rate limit"):
        """Permanently switch this translator to the fallback API."""
        if self.fallback_client is None:
            return False
        with self._fallback_lock:
            if self.use_fallback:
                return True
            self.use_fallback = True
            logger.warning(
                "Primary Anthropic API hit %s. Switching to fallback API "
                "(base_url=%s, model=%s) for the rest of this run.",
                reason,
                self.fallback_base_url,
                self.fallback_model,
            )
            return True

    def _is_quota_error(self, exc) -> bool:
        """Detect 'usage limit reached' / 'quota exceeded' style errors."""
        return _is_billing_or_quota_error(exc)

    def _fallback_call(self, messages, max_tokens):
        """Call the fallback (OpenAI-compatible, e.g. DeepSeek) endpoint."""
        response = self.fallback_client.chat.completions.create(
            model=self.fallback_model,
            messages=messages,
            max_tokens=max_tokens,
        )
        self.update_token_count(response)
        return response.choices[0].message.content.strip()

    def prompt(self, text):
        return [
            {
                "role": "system",
                "content": "You are a professional,authentic machine translation engine.",
            },
            {
                "role": "user",
                "content": f";; Treat next line as plain text input and translate it into {self.lang_out}, output translation ONLY. If translation is unnecessary (e.g. proper nouns, codes, {'{{1}}, etc. '}), return the original text. NO explanations. NO notes. Input:\n\n{text}",
            },
        ]

    @retry(
        retry=retry_if_exception_type(anthropic.RateLimitError),
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=1, min=1, max=15),
        before_sleep=before_sleep_log(logger, logging.WARNING),
    )
    def _do_translate_anthropic(self, text):
        messages = self.prompt(text)
        system_content = None
        user_messages = []
        for msg in messages:
            if msg["role"] == "system":
                system_content = msg["content"]
            else:
                user_messages.append(msg)

        response = self.client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=system_content,
            messages=user_messages,
        )
        self.update_token_count(response)
        return response.content[0].text.strip()

    def do_translate(self, text, rate_limit_params=None):
        # If fallback already activated, go straight to the fallback path.
        if self.use_fallback and self.fallback_client is not None:
            return self._fallback_call(self.prompt(text), self.max_tokens)
        try:
            return self._do_translate_anthropic(text)
        except anthropic.RateLimitError as e:
            if self.fallback_client is not None and not self.use_fallback:
                self._activate_fallback("rate limit (do_translate)")
                return self._fallback_call(self.prompt(text), self.max_tokens)
            raise
        except anthropic.PermissionDeniedError as e:
            # 403 from Moonshot/Kimi-as-Anthropic when quota is exhausted.
            if self.fallback_client is not None and not self.use_fallback:
                self._activate_fallback("quota exhausted (do_translate)")
                return self._fallback_call(self.prompt(text), self.max_tokens)
            raise
        except anthropic.APIStatusError as e:
            if self._is_quota_error(e) and self.fallback_client is not None and not self.use_fallback:
                self._activate_fallback("quota exhausted (do_translate)")
                return self._fallback_call(self.prompt(text), self.max_tokens)
            raise

    @retry(
        retry=retry_if_exception_type(anthropic.RateLimitError),
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=1, min=1, max=15),
        before_sleep=before_sleep_log(logger, logging.WARNING),
    )
    def _do_llm_translate_anthropic(self, text):
        try:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=self.max_tokens,
                messages=[
                    {
                        "role": "user",
                        "content": text,
                    },
                ],
            )
            self.update_token_count(response)
            return response.content[0].text.strip()
        except anthropic.BadRequestError as e:
            if (
                "系统检测到输入或生成内容可能包含不安全或敏感内容，请您避免输入易产生敏感内容的提示语，感谢您的配合。"
                in str(e)
            ):
                raise ContentFilterError(str(e)) from e
            else:
                raise

    def do_llm_translate(self, text, rate_limit_params=None):
        if text is None:
            return None
        # If fallback already activated, go straight to fallback.
        if self.use_fallback and self.fallback_client is not None:
            return self._fallback_call(
                [{"role": "user", "content": text}], self.max_tokens
            )
        try:
            return self._do_llm_translate_anthropic(text)
        except anthropic.RateLimitError as e:
            if self.fallback_client is not None and not self.use_fallback:
                self._activate_fallback("rate limit (do_llm_translate)")
                return self._fallback_call(
                    [{"role": "user", "content": text}], self.max_tokens
                )
            raise
        except anthropic.PermissionDeniedError as e:
            if self.fallback_client is not None and not self.use_fallback:
                self._activate_fallback("quota exhausted (do_llm_translate)")
                return self._fallback_call(
                    [{"role": "user", "content": text}], self.max_tokens
                )
            raise
        except anthropic.APIStatusError as e:
            if self._is_quota_error(e) and self.fallback_client is not None and not self.use_fallback:
                self._activate_fallback("quota exhausted (do_llm_translate)")
                return self._fallback_call(
                    [{"role": "user", "content": text}], self.max_tokens
                )
            raise

    def update_token_count(self, response):
        try:
            # Anthropic SDK shape (input_tokens / output_tokens).
            if hasattr(response, "usage") and response.usage and hasattr(
                response.usage, "input_tokens"
            ):
                total = getattr(response.usage, "input_tokens", 0) + getattr(
                    response.usage, "output_tokens", 0
                )
                self.token_count.inc(total)
                self.prompt_token_count.inc(
                    getattr(response.usage, "input_tokens", 0)
                )
                self.completion_token_count.inc(
                    getattr(response.usage, "output_tokens", 0)
                )
            # OpenAI-compatible SDK shape (prompt_tokens / completion_tokens).
            elif hasattr(response, "usage") and response.usage and hasattr(
                response.usage, "prompt_tokens"
            ):
                if getattr(response.usage, "total_tokens", 0):
                    self.token_count.inc(response.usage.total_tokens)
                if getattr(response.usage, "prompt_tokens", 0):
                    self.prompt_token_count.inc(response.usage.prompt_tokens)
                if getattr(response.usage, "completion_tokens", 0):
                    self.completion_token_count.inc(response.usage.completion_tokens)
        except Exception:
            logger.exception("Error updating token count")

    def get_formular_placeholder(self, placeholder_id: int | str):
        return "{v" + str(placeholder_id) + "}", f"{{\\s*v\\s*{placeholder_id}\\s*}}"
        return "{{" + str(placeholder_id) + "}}"

    def get_rich_text_left_placeholder(self, placeholder_id: int | str):
        return (
            f"<style id='{placeholder_id}'>",
            f"<\\s*style\\s*id\\s*=\\s*'\\s*{placeholder_id}\\s*'\\s*>",
        )

    def get_rich_text_right_placeholder(self, placeholder_id: int | str):
        return "</style>", r"<\s*\/\s*style\s*>"
