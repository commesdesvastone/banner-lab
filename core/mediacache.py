"""Дисковий кеш результатів FFmpeg: паузи мовлення, межі плашки, можливості FFmpeg (без Qt).
Відомості ffprobe мають свій кеш — `core/probe.py` (probecache.json).

Кожен запуск ffmpeg на Windows коштує до ~1 с, а відповідь для незмінного файлу завжди та сама.
Ключ = вид даних + файл (шлях, розмір, час зміни) + параметри; змінений файл аналізується заново.
Одночасні запити того самого (GUI, фонова підготовка, експорт) чекають на один запуск, а не роблять кілька.
Помилки не кешуються. Втрата файлу кешу безпечна: дані порахуються знову.
"""
from __future__ import annotations

import atexit
import hashlib
import json
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import fsutil
from .applog import get_logger

_log = get_logger(__name__)

VERSION = 1               # змінити, якщо змінюється вміст записів
MAX_ENTRIES = 5000
SAVE_EVERY_S = 2.0        # частіше на диск не пишемо; решту — під час виходу

_lock = threading.RLock()
_key_locks: dict[str, threading.Lock] = {}
_data: dict[str, Any] = {}           # порядок = LRU (найдавніші — перші)
_loaded_from: Path | None = None
_dirty = False
_saved_at = 0.0


def _file() -> Path:
    from .store import app_dir
    return app_dir() / "media_cache.json"


def _ensure_loaded() -> None:
    global _data, _loaded_from
    if _loaded_from is not None:
        return
    p = _file()
    _loaded_from = p
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        if d.get("version") == VERSION and isinstance(d.get("items"), dict):
            _data = d["items"]
    except FileNotFoundError:
        pass
    except Exception:
        _log.warning("media_cache.json пошкоджено — починаю з порожнього", exc_info=True)


def file_key(kind: str, path: str, extra: str = "") -> str | None:
    """None — файл недоступний: такі відповіді не кешуємо."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    raw = f"{kind}|{os.path.normcase(os.path.abspath(path))}|{st.st_size}|{st.st_mtime_ns}|{extra}"
    return hashlib.sha1(raw.encode("utf-8", "surrogatepass")).hexdigest()


def flush() -> None:
    """Записати кеш на диск (атомарно), якщо є нове."""
    global _dirty, _saved_at
    with _lock:
        if not _dirty or _loaded_from is None:
            return
        _dirty = False
        _saved_at = time.monotonic()
        while len(_data) > MAX_ENTRIES:
            del _data[next(iter(_data))]
        fsutil.write_text(_loaded_from, json.dumps({"version": VERSION, "items": _data}, ensure_ascii=False))


def is_cached(kind: str, path: str, extra: str = "") -> bool:
    key = file_key(kind, path, extra)
    with _lock:
        _ensure_loaded()
        return key is not None and key in _data


def cached(kind: str, path: str, compute: Callable[[], Any], extra: str = "") -> Any:
    """Значення з кешу або compute() (результат має зберігатися в JSON). Виняток із compute() не кешується."""
    global _dirty
    key = file_key(kind, path, extra)
    if key is None:
        return compute()
    with _lock:
        _ensure_loaded()
        if key in _data:
            _data[key] = v = _data.pop(key)          # найсвіжіший — у кінець
            return v
        key_lock = _key_locks.setdefault(key, threading.Lock())
    with key_lock:
        with _lock:
            if key in _data:                         # порахував інший потік, поки ми чекали
                return _data[key]
        v = compute()
        with _lock:
            _data[key] = v
            _key_locks.pop(key, None)
            _dirty = True
            if time.monotonic() - _saved_at >= SAVE_EVERY_S:
                flush()
        return v


atexit.register(flush)
