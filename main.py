import sys
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFont
from ui.main_window import MainWindow

from ui.theme import QSS


def main():
    import os
    import traceback
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    from pathlib import Path
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QMessageBox
    from core import applog
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("BannerLab.Desktop.App.1")
        except Exception:
            pass
    app = QApplication(sys.argv)
    _ico = Path(__file__).resolve().parent / "assets" / "banner_lab.ico"
    if _ico.exists():
        app.setWindowIcon(QIcon(str(_ico)))
    app.setStyle("Fusion")
    app.setStyleSheet(QSS)
    app.setFont(QFont("Segoe UI Variable Text" if sys.platform == "win32" else "Sans Serif", 10))

    def _show_crash(err: str):
        from ui.dialogs.report import show_crash_dialog
        show_crash_dialog(None, err)

    try:
        applog.setup(on_crash=_show_crash)
    except Exception:
        pass  # журнал — не причина не запускатись
    try:
        w = MainWindow()
        w.show()
        sys.exit(app.exec())
    except Exception:
        err = traceback.format_exc()
        applog.get_logger().critical("Помилка запуску:\n%s", err)
        applog.write_crash(err)
        QMessageBox.critical(None, "BANNER LAB — Помилка запуску",
                             f"Не вдалося запустити програму:\n\n{err[-900:]}\n\n"
                             f"Журнал: {applog.log_dir()}")
        sys.exit(1)


if __name__ == "__main__":
    main()
