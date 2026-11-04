"""Main BabelDOC desktop window."""

from pathlib import Path

from PySide6.QtCore import QThread
from PySide6.QtCore import QTimer
from PySide6.QtCore import QUrl
from PySide6.QtGui import QCloseEvent
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QCheckBox
from PySide6.QtWidgets import QComboBox
from PySide6.QtWidgets import QFileDialog
from PySide6.QtWidgets import QFormLayout
from PySide6.QtWidgets import QGroupBox
from PySide6.QtWidgets import QHBoxLayout
from PySide6.QtWidgets import QLabel
from PySide6.QtWidgets import QLineEdit
from PySide6.QtWidgets import QMainWindow
from PySide6.QtWidgets import QMessageBox
from PySide6.QtWidgets import QProgressBar
from PySide6.QtWidgets import QPushButton
from PySide6.QtWidgets import QScrollArea
from PySide6.QtWidgets import QSpinBox
from PySide6.QtWidgets import QVBoxLayout
from PySide6.QtWidgets import QWidget

from babeldoc.app import OcrMode
from babeldoc.app import PdfOutputMode
from babeldoc.app import ProviderKind
from babeldoc.app import ProviderSettings
from babeldoc.app import TranslationEvent
from babeldoc.app import TranslationEventType
from babeldoc.app import TranslationOutcome
from babeldoc.app import TranslationRequest
from babeldoc.app import TranslationService
from babeldoc.app import WatermarkMode
from babeldoc.gui.drop_zone import PdfDropZone
from babeldoc.gui.translation_worker import TranslationWorker

STAGE_LABELS = {
    "Preparing translation resources": "正在准备翻译资源",
    "Parse PDF and Create Intermediate Representation": "正在解析 PDF",
    "DetectScannedFile": "正在检测扫描页面",
    "Parse Page Layout": "正在分析页面布局",
    "Parse Table": "正在识别表格",
    "Parse Paragraphs": "正在识别段落",
    "Parse Formulas and Styles": "正在分析公式与样式",
    "Automatic Term Extraction": "正在提取术语",
    "Translate Paragraphs": "正在翻译段落",
    "Typesetting": "正在排版译文",
    "Add Fonts": "正在嵌入字体",
    "Generate drawing instructions": "正在生成 PDF",
}


class MainWindow(QMainWindow):
    def __init__(self, service: TranslationService | None = None) -> None:
        super().__init__()
        self._service = service or TranslationService()
        self._input_file: Path | None = None
        self._last_outcome: TranslationOutcome | None = None
        self._thread: QThread | None = None
        self._worker: TranslationWorker | None = None
        self._close_when_finished = False
        self._config_widgets: list[QWidget] = []

        self.setWindowTitle("BabelDOC Desktop")
        self.setMinimumSize(760, 700)
        self.resize(860, 780)
        self._build_ui()
        self._apply_styles()
        self._apply_provider_defaults()

    def _build_ui(self) -> None:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setCentralWidget(scroll)

        page = QWidget()
        page.setObjectName("page")
        scroll.setWidget(page)
        root = QVBoxLayout(page)
        root.setContentsMargins(30, 26, 30, 30)
        root.setSpacing(18)

        title = QLabel("BabelDOC Desktop")
        title.setObjectName("appTitle")
        subtitle = QLabel("保留原始排版的本地 PDF 翻译工具")
        subtitle.setObjectName("appSubtitle")
        root.addWidget(title)
        root.addWidget(subtitle)

        self.drop_zone = PdfDropZone()
        self.drop_zone.file_selected.connect(self.set_input_file)
        root.addWidget(self.drop_zone)

        choose_row = QHBoxLayout()
        self.choose_file_button = QPushButton("选择 PDF")
        self.choose_file_button.clicked.connect(self._choose_input_file)
        choose_row.addStretch()
        choose_row.addWidget(self.choose_file_button)
        root.addLayout(choose_row)

        service_group = QGroupBox("翻译服务")
        service_form = QFormLayout(service_group)
        service_form.setSpacing(12)
        self.provider_combo = QComboBox()
        self.provider_combo.addItem(
            "OpenAI 兼容接口（DeepSeek 等）", ProviderKind.OPENAI
        )
        self.provider_combo.addItem("Anthropic Claude", ProviderKind.ANTHROPIC)
        self.provider_combo.currentIndexChanged.connect(self._apply_provider_defaults)
        self.base_url_edit = QLineEdit()
        self.model_edit = QLineEdit()
        self.api_key_edit = QLineEdit()
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText("仅在本次运行中使用")
        self.show_key_check = QCheckBox("显示密钥")
        self.show_key_check.toggled.connect(self._toggle_api_key_visibility)
        key_row = QHBoxLayout()
        key_row.addWidget(self.api_key_edit)
        key_row.addWidget(self.show_key_check)
        service_form.addRow("服务类型", self.provider_combo)
        service_form.addRow("API 地址", self.base_url_edit)
        service_form.addRow("模型", self.model_edit)
        service_form.addRow("API Key", key_row)
        root.addWidget(service_group)

        options_group = QGroupBox("翻译选项")
        options_form = QFormLayout(options_group)
        options_form.setSpacing(12)

        language_row = QHBoxLayout()
        self.lang_in_combo = self._language_combo("en")
        self.lang_out_combo = self._language_combo("zh")
        language_row.addWidget(self.lang_in_combo)
        language_row.addWidget(QLabel("→"))
        language_row.addWidget(self.lang_out_combo)

        self.output_mode_combo = QComboBox()
        self.output_mode_combo.addItem("双语对照 PDF", PdfOutputMode.DUAL)
        self.output_mode_combo.addItem("仅译文 PDF", PdfOutputMode.MONO)
        self.output_mode_combo.addItem("同时生成两种", PdfOutputMode.BOTH)

        self.ocr_mode_combo = QComboBox()
        self.ocr_mode_combo.addItem("关闭（普通 PDF）", OcrMode.OFF)
        self.ocr_mode_combo.addItem("自动检测", OcrMode.AUTO)
        self.ocr_mode_combo.addItem("强制 OCR 兼容模式", OcrMode.FORCE)

        self.pages_edit = QLineEdit()
        self.pages_edit.setPlaceholderText("留空表示全部，例如 1-5,8")
        self.qps_spin = QSpinBox()
        self.qps_spin.setRange(1, 20)
        self.qps_spin.setValue(4)
        self.split_pages_spin = QSpinBox()
        self.split_pages_spin.setRange(1, 100)
        self.split_pages_spin.setValue(15)

        self.output_dir_edit = QLineEdit()
        self.output_dir_edit.setReadOnly(True)
        self.output_dir_button = QPushButton("选择…")
        self.output_dir_button.clicked.connect(self._choose_output_directory)
        output_row = QHBoxLayout()
        output_row.addWidget(self.output_dir_edit)
        output_row.addWidget(self.output_dir_button)

        options_form.addRow("翻译语言", language_row)
        options_form.addRow("输出模式", self.output_mode_combo)
        options_form.addRow("OCR", self.ocr_mode_combo)
        options_form.addRow("翻译页码", self.pages_edit)
        options_form.addRow("并发 QPS", self.qps_spin)
        options_form.addRow("每段最大页数", self.split_pages_spin)
        options_form.addRow("输出目录", output_row)
        root.addWidget(options_group)

        action_row = QHBoxLayout()
        self.start_button = QPushButton("开始翻译")
        self.start_button.setObjectName("primaryButton")
        self.start_button.clicked.connect(self._start_translation)
        self.cancel_button = QPushButton("取消")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self._cancel_translation)
        action_row.addWidget(self.start_button, 1)
        action_row.addWidget(self.cancel_button)
        root.addLayout(action_row)

        progress_group = QGroupBox("任务状态")
        progress_layout = QVBoxLayout(progress_group)
        self.status_label = QLabel("请选择一个 PDF 文件")
        self.status_label.setWordWrap(True)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        result_row = QHBoxLayout()
        self.open_file_button = QPushButton("打开译文")
        self.open_file_button.setEnabled(False)
        self.open_file_button.clicked.connect(self._open_output_file)
        self.open_folder_button = QPushButton("打开输出目录")
        self.open_folder_button.setEnabled(False)
        self.open_folder_button.clicked.connect(self._open_output_folder)
        result_row.addWidget(self.open_file_button)
        result_row.addWidget(self.open_folder_button)
        result_row.addStretch()
        progress_layout.addWidget(self.status_label)
        progress_layout.addWidget(self.progress_bar)
        progress_layout.addLayout(result_row)
        root.addWidget(progress_group)
        root.addStretch()

        self._config_widgets = [
            self.drop_zone,
            self.choose_file_button,
            service_group,
            options_group,
        ]

    @staticmethod
    def _language_combo(selected: str) -> QComboBox:
        combo = QComboBox()
        languages = [
            ("English", "en"),
            ("简体中文", "zh"),
            ("繁體中文", "zh-TW"),
            ("日本語", "ja"),
            ("한국어", "ko"),
            ("Français", "fr"),
            ("Deutsch", "de"),
            ("Español", "es"),
        ]
        for label, code in languages:
            combo.addItem(f"{label} ({code})", code)
        combo.setCurrentIndex(combo.findData(selected))
        return combo

    def _apply_styles(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow, QScrollArea, QWidget#page {
                background: #f6f7fb;
            }
            QWidget {
                color: #172033;
                font-size: 14px;
            }
            QLabel, QCheckBox { background: transparent; }
            QLabel#appTitle {
                font-size: 28px;
                font-weight: 700;
                color: #18213a;
            }
            QLabel#appSubtitle { color: #68728a; font-size: 14px; }
            QFrame#pdfDropZone {
                border: 2px dashed #9aa7c2;
                border-radius: 14px;
                background: #ffffff;
            }
            QFrame#pdfDropZone[dragActive="true"] {
                border-color: #536dfe;
                background: #eef1ff;
            }
            QLabel#dropTitle { font-size: 17px; font-weight: 600; }
            QLabel#dropDetail { color: #7b8498; }
            QGroupBox {
                background: #ffffff;
                border: 1px solid #dde2ec;
                border-radius: 12px;
                margin-top: 12px;
                padding: 16px 14px 14px 14px;
                font-weight: 600;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 14px;
                padding: 0 5px;
            }
            QLineEdit, QComboBox, QSpinBox {
                min-height: 32px;
                border: 1px solid #cfd6e4;
                border-radius: 7px;
                background: #ffffff;
                padding: 0 9px;
                font-weight: 400;
            }
            QLineEdit:focus, QComboBox:focus, QSpinBox:focus {
                border: 1px solid #536dfe;
            }
            QPushButton {
                min-height: 34px;
                border: 1px solid #c9d1df;
                border-radius: 8px;
                background: #ffffff;
                padding: 0 16px;
                font-weight: 600;
            }
            QPushButton:hover { background: #f0f3f9; }
            QPushButton:disabled { color: #a4adbe; background: #f2f3f6; }
            QPushButton#primaryButton {
                min-height: 42px;
                color: #ffffff;
                border: none;
                background: #536dfe;
                font-size: 15px;
            }
            QPushButton#primaryButton:hover { background: #4058e8; }
            QProgressBar {
                min-height: 18px;
                border: none;
                border-radius: 9px;
                background: #e6e9f0;
                text-align: center;
            }
            QProgressBar::chunk { border-radius: 9px; background: #536dfe; }
            """
        )

    def _apply_provider_defaults(self) -> None:
        provider = ProviderKind(self.provider_combo.currentData())
        if provider is ProviderKind.ANTHROPIC:
            self.base_url_edit.setText("https://api.anthropic.com")
            self.model_edit.setText("claude-3-5-sonnet-20241022")
        else:
            self.base_url_edit.setText("https://api.deepseek.com/v1")
            self.model_edit.setText("deepseek-chat")

    def _toggle_api_key_visibility(self, visible: bool) -> None:
        mode = QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password
        self.api_key_edit.setEchoMode(mode)

    def _choose_input_file(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "选择 PDF",
            str(self._input_file.parent if self._input_file else Path.home()),
            "PDF files (*.pdf)",
        )
        if selected:
            self.set_input_file(selected)

    def set_input_file(self, file_path: str | Path) -> None:
        path = Path(file_path).expanduser()
        if not path.is_file() or path.suffix.lower() != ".pdf":
            QMessageBox.warning(self, "无法选择文件", "请选择有效的 PDF 文件。")
            return
        self._input_file = path
        self.drop_zone.set_file(path)
        self.output_dir_edit.setText(str(path.parent))
        self.status_label.setText("文件已就绪，可以开始翻译")
        self._last_outcome = None
        self.open_file_button.setEnabled(False)
        self.open_folder_button.setEnabled(False)

    def _choose_output_directory(self) -> None:
        start_dir = self.output_dir_edit.text() or str(Path.home())
        selected = QFileDialog.getExistingDirectory(self, "选择输出目录", start_dir)
        if selected:
            self.output_dir_edit.setText(selected)

    def build_request(self) -> TranslationRequest:
        if self._input_file is None:
            raise ValueError("请先选择一个 PDF 文件。")
        api_key = self.api_key_edit.text().strip()
        if not api_key:
            raise ValueError("请输入翻译服务的 API Key。")

        lang_in = self.lang_in_combo.currentData()
        lang_out = self.lang_out_combo.currentData()
        if lang_in == lang_out:
            raise ValueError("源语言和目标语言不能相同。")

        provider = ProviderSettings(
            kind=ProviderKind(self.provider_combo.currentData()),
            model=self.model_edit.text().strip(),
            api_key=api_key,
            base_url=self.base_url_edit.text().strip() or None,
        )
        return TranslationRequest(
            input_file=self._input_file,
            output_dir=self.output_dir_edit.text().strip() or self._input_file.parent,
            provider=provider,
            lang_in=lang_in,
            lang_out=lang_out,
            pages=self.pages_edit.text().strip() or None,
            output_mode=PdfOutputMode(self.output_mode_combo.currentData()),
            watermark_mode=WatermarkMode.NO_WATERMARK,
            ocr_mode=OcrMode(self.ocr_mode_combo.currentData()),
            qps=self.qps_spin.value(),
            max_pages_per_part=self.split_pages_spin.value(),
            auto_extract_glossary=False,
        )

    def _start_translation(self) -> None:
        try:
            request = self.build_request()
        except ValueError as exc:
            QMessageBox.warning(self, "无法开始翻译", str(exc))
            return

        self._last_outcome = None
        self.progress_bar.setValue(0)
        self.status_label.setText("正在启动翻译任务…")
        self.open_file_button.setEnabled(False)
        self.open_folder_button.setEnabled(False)
        self._set_running(True)

        thread = QThread(self)
        worker = TranslationWorker(self._service, request)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.event_received.connect(self._handle_translation_event)
        worker.fatal_error.connect(self._handle_worker_error)
        worker.finished.connect(thread.quit)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(self._translation_thread_finished)
        thread.finished.connect(thread.deleteLater)
        self._thread = thread
        self._worker = worker
        thread.start()

    def _cancel_translation(self) -> None:
        if self._worker is None:
            return
        self.cancel_button.setEnabled(False)
        self.status_label.setText("正在取消翻译…")
        self._worker.request_cancel()

    def _set_running(self, running: bool) -> None:
        for widget in self._config_widgets:
            widget.setEnabled(not running)
        self.start_button.setEnabled(not running)
        self.cancel_button.setEnabled(running)

    @staticmethod
    def _stage_text(event: TranslationEvent) -> str:
        stage = event.stage or "正在处理"
        label = STAGE_LABELS.get(stage, stage)
        if event.part_index is not None and event.total_parts is not None:
            label += f"（{event.part_index}/{event.total_parts}）"
        return label

    def _handle_translation_event(self, event: TranslationEvent) -> None:
        if event.kind in {
            TranslationEventType.PREPARING,
            TranslationEventType.PROGRESS_START,
            TranslationEventType.PROGRESS_UPDATE,
            TranslationEventType.PROGRESS_END,
        }:
            self.status_label.setText(self._stage_text(event))
            if event.overall_progress is not None:
                progress = max(0, min(100, round(event.overall_progress)))
                self.progress_bar.setValue(progress)
            return

        if event.kind is TranslationEventType.FINISH and event.result is not None:
            self._last_outcome = event.result
            self.progress_bar.setValue(100)
            self.status_label.setText("翻译完成")
            has_output = bool(event.result.output_paths)
            self.open_file_button.setEnabled(has_output)
            self.open_folder_button.setEnabled(has_output)
            return

        if event.kind is TranslationEventType.CANCELLED:
            self.status_label.setText("翻译已取消")
            return

        if event.kind is TranslationEventType.ERROR:
            message = event.error or "翻译过程中发生未知错误。"
            self.status_label.setText("翻译失败")
            QMessageBox.critical(self, "翻译失败", message)

    def _handle_worker_error(self, message: str) -> None:
        self.status_label.setText("翻译任务异常终止")
        QMessageBox.critical(self, "程序错误", message)

    def _translation_thread_finished(self) -> None:
        self._set_running(False)
        self._thread = None
        self._worker = None
        if self._close_when_finished:
            self._close_when_finished = False
            QTimer.singleShot(0, self.close)

    def _open_output_file(self) -> None:
        if self._last_outcome is None or not self._last_outcome.output_paths:
            return
        QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(self._last_outcome.output_paths[0]))
        )

    def _open_output_folder(self) -> None:
        if self._last_outcome is not None and self._last_outcome.output_paths:
            output_dir = self._last_outcome.output_paths[0].parent
        elif self.output_dir_edit.text():
            output_dir = Path(self.output_dir_edit.text())
        else:
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(output_dir)))

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self._thread is None or not self._thread.isRunning():
            event.accept()
            return
        answer = QMessageBox.question(
            self,
            "翻译仍在进行",
            "是否取消当前翻译并退出？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer is QMessageBox.StandardButton.Yes:
            self._close_when_finished = True
            self._cancel_translation()
        event.ignore()
