"""Журнал помилок і звіт для підтримки (без Qt).

- `setup()` — один раз на старті: пише `bannerlab.log` (ротація 1 МБ × 3) у `<app_dir>/logs`,
  ловить необроблені винятки в головному і фонових потоках.
- `get_logger(__name__)` — у модулях: `log.warning("...", exc_info=True)` замість тихого `pass`.
- `build_report(dest_zip)` — zip «одним кліком»: журнали, останній експорт, версії, без шляхів користувача.
"""
from __future__ import annotations

import logging
import logging.handlers
import os
import platform
import sys
import threading
import time
import zipfile
from pathlib import Path
from types import TracebackType
from collections.abc import Callable

LOGGER_NAME = "bannerlab"
LOG_FILE = "bannerlab.log"
CRASH_FILE = "crash.log"
_MAX_BYTES = 1_000_000
_BACKUPS = 3
_FMT = "%(asctime)s %(levelname)-7s [%(threadName)s] %(name)s: %(message)s"

_configured_dir: Path | None = None


def log_dir() -> Path:
    """Папка журналів: %APPDATA%/BannerStudio/logs (поруч із library.json), її можна писати навіть
    коли програма встановлена в Program Files."""
    from .store import app_dir
    d = app_dir() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_logger(name: str = "") -> logging.Logger:
    if not name or name == LOGGER_NAME:
        return logging.getLogger(LOGGER_NAME)
    short = name.split(".", 1)[-1] if name.startswith(("core.", "ui.")) else name
    return logging.getLogger(f"{LOGGER_NAME}.{short}")


def setup(directory: Path | None = None, level: int = logging.INFO,
          on_crash: Callable[[str], None] | None = None) -> Path:
    """Налаштувати журнал. Повторний виклик безпечний. Повертає шлях до файлу журналу.
    on_crash(text) викликається після запису необробленого винятку з головного потоку (напр. показати вікно)."""
    global _configured_dir
    d = Path(directory) if directory else log_dir()
    d.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger(LOGGER_NAME)
    if _configured_dir != d:
        for h in list(root.handlers):
            root.removeHandler(h)
            h.close()
        fh = logging.handlers.RotatingFileHandler(d / LOG_FILE, maxBytes=_MAX_BYTES,
                                                  backupCount=_BACKUPS, encoding="utf-8", delay=True)
        fh.setFormatter(logging.Formatter(_FMT))
        root.addHandler(fh)
        root.propagate = False
        _configured_dir = d
    root.setLevel(level)
    _install_hooks(on_crash)
    root.info("=== старт: %s", _versions_line())
    return d / LOG_FILE


def _format_exc(exc_type: type[BaseException], exc: BaseException, tb: TracebackType | None) -> str:
    import traceback
    return "".join(traceback.format_exception(exc_type, exc, tb))


def _install_hooks(on_crash: Callable[[str], None] | None) -> None:
    log = get_logger()

    def excepthook(exc_type: type[BaseException], exc: BaseException, tb: TracebackType | None) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        text = _format_exc(exc_type, exc, tb)
        log.critical("Необроблена помилка:\n%s", text)
        write_crash(text)
        if on_crash is not None:
            try:
                on_crash(text)
            except Exception:
                log.exception("on_crash не спрацював")

    def thread_hook(args: threading.ExceptHookArgs) -> None:
        if args.exc_type is SystemExit:
            return
        text = _format_exc(args.exc_type, args.exc_value or args.exc_type(), args.exc_traceback)
        name = args.thread.name if args.thread else "?"
        log.error("Помилка у фоновому потоці %s:\n%s", name, text)

    sys.excepthook = excepthook
    threading.excepthook = thread_hook


def write_crash(text: str) -> None:
    """Останній збій окремим файлом (перезаписується)."""
    try:
        d = _configured_dir or log_dir()
        (d / CRASH_FILE).write_text(f"{time.strftime('%Y-%m-%d %H:%M:%S')}\n{_versions_line()}\n\n{text}",
                                    encoding="utf-8")
    except OSError:
        pass


def _versions_line() -> str:
    try:
        from .updater import APP_VERSION
    except Exception:
        APP_VERSION = "?"
    return (f"BannerLab {APP_VERSION} · Python {platform.python_version()} · "
            f"{platform.system()} {platform.release()} ({platform.machine()})")


def _scrub(text: str) -> str:
    """Прибрати ім'я користувача з шляхів (звіт може піти стороннім людям)."""
    home = str(Path.home())
    out = text.replace(home, "~").replace(home.replace("\\", "/"), "~")
    user = os.environ.get("USERNAME") or os.environ.get("USER")
    if user and len(user) > 2:
        out = out.replace(f"\\{user}\\", "\\<user>\\").replace(f"/{user}/", "/<user>/")
    return out


def _system_info() -> str:
    lines = [_versions_line(), f"Час звіту: {time.strftime('%Y-%m-%d %H:%M:%S %z')}"]
    from importlib.metadata import PackageNotFoundError, version
    for pkg in ("PySide6", "numpy"):   # лише версії з метаданих: core/ не імпортує Qt (ADR 0002)
        try:
            lines.append(f"{pkg} {version(pkg)}")
        except PackageNotFoundError:
            lines.append(f"{pkg}: немає")
    try:
        import subprocess
        from .probe import _NOWIN, find_tool
        r = subprocess.run([find_tool("ffmpeg"), "-hide_banner", "-version"], capture_output=True,
                           text=True, timeout=10, **_NOWIN)
        lines.append((r.stdout or "").splitlines()[0] if r.stdout else "ffmpeg: немає виводу")
    except Exception as e:
        lines.append(f"ffmpeg: {e}")
    return "\n".join(lines) + "\n"


def report_files() -> list[Path]:
    """Файли, що потрапляють у звіт (лише ті, що існують)."""
    d = _configured_dir or log_dir()
    files = sorted(d.glob(LOG_FILE + "*")) + [d / CRASH_FILE]
    app_root = Path(__file__).resolve().parent.parent
    files.append(app_root / "logs" / "last_export.log")
    files.append(d / "last_export.log")
    return [f for f in files if f.is_file()]


def build_report(dest_zip: str | os.PathLike[str]) -> Path:
    """Зібрати звіт для підтримки в zip. Повертає шлях до архіву."""
    for h in logging.getLogger(LOGGER_NAME).handlers:
        h.flush()
    dest = Path(dest_zip)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("system.txt", _scrub(_system_info()))
        seen: set[str] = set()
        for f in report_files():
            arc = f.name if f.name not in seen else f"{f.parent.name}_{f.name}"
            seen.add(arc)
            try:
                z.writestr(arc, _scrub(f.read_text(encoding="utf-8", errors="replace")))
            except OSError:
                continue
    get_logger().info("Звіт збережено: %s", _scrub(str(dest)))
    return dest


def default_report_name() -> str:
    return time.strftime("BannerLab_report_%Y%m%d_%H%M%S.zip")
