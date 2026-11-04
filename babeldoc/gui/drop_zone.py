"""Drag-and-drop PDF selector."""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtCore import Signal
from PySide6.QtGui import QDragEnterEvent
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QFrame
from PySide6.QtWidgets import QLabel
from PySide6.QtWidgets import QVBoxLayout


class PdfDropZone(QFrame):
    file_selected = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("pdfDropZone")
        self.setAcceptDrops(True)
        self.setMinimumHeight(128)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(6)

        self.title_label = QLabel("拖入 PDF 文件")
        self.title_label.setObjectName("dropTitle")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.detail_label = QLabel("或点击下方按钮选择文件")
        self.detail_label.setObjectName("dropDetail")
        self.detail_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.detail_label.setWordWrap(True)

        layout.addStretch()
        layout.addWidget(self.title_label)
        layout.addWidget(self.detail_label)
        layout.addStretch()

    @staticmethod
    def _first_pdf(event: QDragEnterEvent | QDropEvent) -> Path | None:
        mime_data = event.mimeData()
        if not mime_data.hasUrls():
            return None
        for url in mime_data.urls():
            path = Path(url.toLocalFile())
            if path.is_file() and path.suffix.lower() == ".pdf":
                return path
        return None

    def set_file(self, path: Path) -> None:
        self.title_label.setText(path.name)
        self.detail_label.setText(str(path.parent))

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if self.isEnabled() and self._first_pdf(event) is not None:
            event.acceptProposedAction()
            self.setProperty("dragActive", True)
            self.style().unpolish(self)
            self.style().polish(self)
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self.setProperty("dragActive", False)
        self.style().unpolish(self)
        self.style().polish(self)
        event.accept()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        self.setProperty("dragActive", False)
        self.style().unpolish(self)
        self.style().polish(self)
        path = self._first_pdf(event)
        if path is None:
            event.ignore()
            return
        self.file_selected.emit(str(path))
        event.acceptProposedAction()
