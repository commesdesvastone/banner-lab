"""Атомарний запис файлів, який не валить програму.

Унікальний тимчасовий файл (pid + випадковий суфікс), потім os.replace з кількома повторами:
на Windows файл може тримати антивірус, індексатор чи інший екземпляр програми (PermissionError).
Невдача — попередження в журнал і False, а не виняток у слот Qt.
"""
from __future__ import annotations
import os
import secrets
import time
from pathlib import Path
from .applog import get_logger

_log = get_logger(__name__)
RETRIES = 5
DELAY_S = 0.05          # 0.05 → 0.1 → 0.2 → 0.4 с, разом < 1 с


def tmp_for(dst: str | os.PathLike[str]) -> Path:
    """Унікальний тимчасовий шлях поруч із `dst` з тим самим розширенням (ffmpeg/np.save визначають формат за ним)."""
    p = Path(dst)
    return p.with_name(f"{p.stem}.{os.getpid()}-{secrets.token_hex(3)}.tmp{p.suffix}")


def _drop(p: Path) -> None:
    try:
        p.unlink()
    except OSError:
        pass


def replace(tmp: str | os.PathLike[str], dst: str | os.PathLike[str], retries: int = RETRIES) -> bool:
    """os.replace з повторами на PermissionError. False — не вдалося (tmp прибрано)."""
    err: OSError | None = None
    for i in range(max(1, retries)):
        try:
            os.replace(tmp, dst)
            return True
        except PermissionError as e:
            err = e
            if i < retries - 1:
                time.sleep(DELAY_S * (2 ** i))
        except OSError as e:
            err = e
            break
    _log.warning("Не вдалося замінити файл %s: %s", dst, err)
    _drop(Path(tmp))
    return False


def write_text(dst: str | os.PathLike[str], text: str) -> bool:
    """Атомарно записати текст (UTF-8). False — не вдалося, причина в журналі."""
    tmp = tmp_for(dst)
    try:
        tmp.write_text(text, encoding="utf-8")
    except OSError:
        _log.warning("Не вдалося записати %s", dst, exc_info=True)
        _drop(tmp)
        return False
    return replace(tmp, dst)
