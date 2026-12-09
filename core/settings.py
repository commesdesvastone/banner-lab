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

# режим запуску: "last" — як під час останнього закриття (поведінка до появи налаштування),
# "compact" — завжди компактний, "normal" — завжди звичайний
LAUNCH_MODES = ("last", "compact", "normal")
AUTOSAVE_CHOICES = (0, 30, 60, 120, 300)      # секунди; 0 — вимкнено
TAIL_GUARD_MAX = 60

DEFAULTS: dict = {
    "launch_mode": "last",
    "auto_update_check": True,     # перевіряти оновлення під час запуску і раз на 6 год
    "autosave_s": 60,              # автозбереження відновлення після збою
    "export_folder": "",           # "" — остання папка експорту
    "hw_accel": True,              # апаратне декодування й GPU-кодер
    "warn_no_banner": True,        # попередження «Ці відео будуть експортовані без плашки»
    "tail_guard_s": 15,            # Pause не ставиться в останні N с відео
    "auto_banner": True,           # остання використана плашка сама стає на нові відео
    "export_parallel": 0,          # скільки відео експортувати одночасно; 0 — авто (за відеокартою)
    "fast_preview": True,          # легка копія для прев'ю важких відео (вище 1080p або високий бітрейт)
}


def settings_path() -> Path:
    return app_dir() / "settings.json"


def _valid(s: dict) -> dict:
    out = dict(DEFAULTS)
    out.update(s)
    if out.get("launch_mode") not in LAUNCH_MODES:
        out["launch_mode"] = DEFAULTS["launch_mode"]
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
    g = out.get("tail_guard_s")
    if isinstance(g, bool) or not isinstance(g, (int, float)):
        out["tail_guard_s"] = DEFAULTS["tail_guard_s"]
    else:
        out["tail_guard_s"] = int(min(TAIL_GUARD_MAX, max(0, round(g))))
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
    """Передати в core те, що діє без Qt: захисний хвіст Pause (timing) і апаратне прискорення (exporter)."""
    from . import batch, exporter, timing
    timing.set_tail_guard(s.get("tail_guard_s", DEFAULTS["tail_guard_s"]))
    exporter.set_hw_accel(bool(s.get("hw_accel", True)))
    batch.set_workers_override(int(s.get("export_parallel", 0) or 0))


def launch_compact(settings: dict, last_compact: bool) -> bool:
    """Чи запускати програму в компактному режимі."""
    mode = settings.get("launch_mode", "last")
    if mode == "compact":
        return True
    if mode == "normal":
        return False
    return bool(last_compact)
