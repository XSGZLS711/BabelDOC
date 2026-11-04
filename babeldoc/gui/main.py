"""Desktop application entry point."""

import logging
import sys

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

import babeldoc.format.pdf.high_level
from babeldoc import __version__
from babeldoc.gui.main_window import MainWindow


def main() -> int:
    logging.basicConfig(level=logging.WARNING)
    babeldoc.format.pdf.high_level.init()

    QCoreApplication.setOrganizationName("BabelDOC")
    QCoreApplication.setApplicationName("BabelDOC Desktop")
    QCoreApplication.setApplicationVersion(__version__)

    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
