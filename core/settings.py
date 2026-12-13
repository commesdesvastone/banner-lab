r"""Налаштування програми (вікно «Налаштування…»): %APPDATA%\BannerStudio\settings.json.

Без Qt. Відсутній або пошкоджений файл — значення за замовчуванням (= поведінка програми до появи налаштувань);
невідомі ключі зберігаються як є (нова версія може додати свої), неприпустимі значення замінюються типовими.
"""
from __future__ import annotations
import json
from pathlib import Path
from .applog import get_logger
from .store import app_dir

_log = get_logger(__name__)

# ключі, яких більше немає (компактний режим прибрано в 1.7.1): зі старих settings.json просто відкидаються
LEGACY_KEYS = ("launch_mode",)
AUTOSAVE_CHOICES = (0, 30, 60, 120, 300)      # секунди; 0 — вимкнено
TAIL_GUARD_MAX = 60

DEFAULTS: dict = {
    "auto_update_check": True,     # перевіряти оновлення під час запуску і раз на 6 год
    "autosave_s": 60,              # автозбереження відновлення після збою
    "export_folder": "",           # "" — остання папка експорту
    "hw_accel": True,              # апаратне декодування й GPU-кодер
    "warn_no_banner": True,        # попередження «Ці відео будуть експортовані без плашки»
    "tail_guard_s": 15,            # Pause не ставиться в останні N с відео
    "auto_banner": True,           # остання використана плашка сама стає на нові відео
    "export_parallel": 0,          # скільки відео експортувати одночасно; 0 — авто (за відеокартою)
    "fast_preview": True,          # легка копія для прев'ю важких відео (вище 1080p або високий бітрейт)
    "pause_video_min_s": 15,       # після кінця Pause відео йде щонайменше N с (до наступної Pause і до кінця)
}


def settings_path() -> Path:
    return app_dir() / "settings.json"


def _valid(s: dict) -> dict:
    out = dict(DEFAULTS)
    out.update(s)
    for k in LEGACY_KEYS:
        out.pop(k, None)
    for k in ("auto_update_check", "hw_accel", "warn_no_banner", "auto_banner", "fast_preview"):
        if not isinstance(out.get(k), bool):
            out[k] = DEFAULTS[k]
    if out.get("autosave_s") not in AUTOSAVE_CHOICES or isinstance(out.get("autosave_s"), bool):
        out["autosave_s"] = DEFAULTS["autosave_s"]
    if not isinstance(out.get("export_folder"), str):
        out["export_folder"] = DEFAULTS["export_folder"]
    ep = out.get("export_parallel")
    if isinstance(ep, bool) or not isinstance(ep, int) or not 0 <= ep <= 4:
        out["export_parallel"] = DEFAULTS["export_parallel"]
    for k in ("tail_guard_s", "pause_video_min_s"):
        g = out.get(k)
        if isinstance(g, bool) or not isinstance(g, (int, float)):
            out[k] = DEFAULTS[k]
        else:
            out[k] = int(min(TAIL_GUARD_MAX, max(0, round(g))))
    return out


def load_settings(path: Path | str | None = None) -> dict:
    p = Path(path) if path else settings_path()
    if not p.exists():
        return dict(DEFAULTS)
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(d, dict):
            raise ValueError("settings.json: очікувався об'єкт")
    except Exception:
        _log.warning("settings.json пошкоджено — беру налаштування за замовчуванням", exc_info=True)
        return dict(DEFAULTS)
    return _valid(d)


def save_settings(s: dict, path: Path | str | None = None) -> bool:
    from . import fsutil
    return fsutil.write_text(Path(path) if path else settings_path(), json.dumps(_valid(s), ensure_ascii=False, indent=2))


def apply_core_settings(s: dict) -> None:
    """Передати в core те, що діє без Qt: захисний хвіст і мінімум відео після Pause (timing), апаратне прискорення (exporter)."""
    from . import batch, exporter, timing
    timing.set_tail_guard(s.get("tail_guard_s", DEFAULTS["tail_guard_s"]))
    timing.set_pause_video_min(s.get("pause_video_min_s", DEFAULTS["pause_video_min_s"]))
    exporter.set_hw_accel(bool(s.get("hw_accel", True)))
    batch.set_workers_override(int(s.get("export_parallel", 0) or 0))

