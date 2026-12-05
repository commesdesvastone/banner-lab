"""Журнал помилок і звіт для підтримки (core/applog.py): без Qt, без мережі."""
import os
import sys
import tempfile
import threading
import zipfile
import logging
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="bl_log_")

from core import applog


def test_log_and_report():
    d = Path(tempfile.mkdtemp(prefix="bl_logs_"))
    crashes = []
    logfile = applog.setup(d, on_crash=crashes.append)
    log = applog.get_logger("core.exporter")
    assert log.name == "bannerlab.exporter", log.name
    log.warning("тестове попередження %s", Path.home() / "секрет.mp4")

    # необроблена помилка в головному потоці → журнал + crash.log + колбек
    try:
        raise ValueError("бум")
    except ValueError:
        sys.excepthook(*sys.exc_info())
    assert crashes and "ValueError: бум" in crashes[0]
    assert "ValueError: бум" in (d / applog.CRASH_FILE).read_text(encoding="utf-8")

    # помилка у фоновому потоці теж потрапляє в журнал
    t = threading.Thread(target=lambda: 1 / 0, name="bg-test")
    t.start(); t.join()

    for h in logging.getLogger(applog.LOGGER_NAME).handlers:
        h.flush()
    text = logfile.read_text(encoding="utf-8")
    assert "тестове попередження" in text and "ZeroDivisionError" in text and "bg-test" in text, text

    z = applog.build_report(d / "out" / "r.zip")
    with zipfile.ZipFile(z) as zf:
        names = set(zf.namelist())
        assert {"system.txt", applog.LOG_FILE, applog.CRASH_FILE} <= names, names
        body = zf.read(applog.LOG_FILE).decode("utf-8")
        assert str(Path.home()) not in body, "домашня папка користувача має бути прихована"
        assert "BannerLab" in zf.read("system.txt").decode("utf-8")
    print("[OK] applog: file log, crash hook, thread hook, report zip without home path")


def test_rotation_is_bounded():
    d = Path(tempfile.mkdtemp(prefix="bl_rot_"))
    applog.setup(d)
    log = applog.get_logger()
    for i in range(4000):
        log.info("x" * 600)
    files = list(d.glob(applog.LOG_FILE + "*"))
    assert len(files) <= applog._BACKUPS + 1, files
    assert sum(f.stat().st_size for f in files) < (applog._BACKUPS + 1) * applog._MAX_BYTES * 1.1
    print("[OK] applog: rotation keeps logs under", (applog._BACKUPS + 1), "MB")


if __name__ == "__main__":
    test_log_and_report()
    test_rotation_is_bounded()
