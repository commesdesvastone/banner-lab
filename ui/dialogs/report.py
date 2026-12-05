"""Звіт про помилку одним кліком: zip з журналами на Робочий стіл + відкрити папку."""
import os

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QMessageBox

from core import applog


def _desktop() -> str:
    d = os.path.join(os.path.expanduser("~"), "Desktop")
    return d if os.path.isdir(d) else os.path.expanduser("~")


def save_report(parent=None, ask_path: bool = True) -> str | None:
    """Зберегти звіт. Повертає шлях або None (скасовано / помилка)."""
    dest = os.path.join(_desktop(), applog.default_report_name())
    if ask_path:
        dest, _ = QFileDialog.getSaveFileName(parent, "Зберегти звіт про помилку", dest, "ZIP (*.zip)")
        if not dest:
            return None
    try:
        path = str(applog.build_report(dest))
    except Exception as e:
        applog.get_logger(__name__).exception("Не вдалося зібрати звіт")
        QMessageBox.warning(parent, "Звіт", f"Не вдалося зберегти звіт:\n{e}")
        return None
    QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))
    return path


def open_log_folder() -> None:
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(applog.log_dir())))


def show_crash_dialog(parent, err: str) -> None:
    """Вікно необробленої помилки з кнопкою «Зберегти звіт»."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Critical)
    box.setWindowTitle("BANNER LAB — Помилка")
    box.setText("Виникла помилка. Програма спробує працювати далі.\n"
                "Збережіть звіт і надішліть його розробнику — так помилку легше виправити.")
    box.setDetailedText(err[-4000:])
    b_save = box.addButton("Зберегти звіт…", QMessageBox.ButtonRole.AcceptRole)
    box.addButton("Закрити", QMessageBox.ButtonRole.RejectRole)
    box.exec()
    if box.clickedButton() is b_save:
        save_report(parent, ask_path=False)
