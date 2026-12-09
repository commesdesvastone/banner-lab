import sys
import time
_T0 = time.perf_counter()          # замір часу до вікна (журнал: «Старт: вікно за …»)
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFont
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
    from ui.single_instance import SingleInstance
    paths = [os.path.abspath(a) for a in sys.argv[1:] if os.path.exists(a)]
    inst = SingleInstance()
    if not inst.acquire(paths):          # уже запущено: шляхи передано тому вікну
        if inst.busy:
            QMessageBox.information(None, "BANNER LAB", "Програма вже запущена, але зараз не відповідає.\n"
                                    "Зачекайте кілька секунд або закрийте її в Диспетчері завдань.")
        sys.exit(0)
    app.aboutToQuit.connect(inst.release)   # замок знімається одразу, щоб перезапуск не чекав
    try:
        from ui.main_window import MainWindow   # після перевірки екземпляра: другий запуск виходить швидко
        w = MainWindow()
        if inst.server is not None:
            inst.server.activated.connect(w.open_external)
        w.show()
        app.processEvents()
        applog.get_logger("startup").info("Старт: вікно за %.2f с (від main.py)", time.perf_counter() - _T0)
        if paths:
            w.open_external(paths, bring_front=False)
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
