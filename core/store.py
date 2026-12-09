"""Постійна бібліотека профілів, шаблонів та стану інтерфейсу (зберігається між запусками)."""
import json
import os
import copy
from pathlib import Path
from .models import BannerProfile, PatternTemplate, new_id
from .applog import get_logger
from . import fsutil

_log = get_logger(__name__)


def app_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    d = Path(base) / ("BannerStudio" if os.environ.get("APPDATA") else ".bannerstudio")
    d.mkdir(parents=True, exist_ok=True)
    return d


def load_ui_state() -> dict:
    p = app_dir() / "ui_state.json"
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_ui_state(state: dict) -> bool:
    """Стан інтерфейсу некритичний: невдача лише в журнал, без винятку (викликається зі слотів Qt)."""
    try:
        return fsutil.write_text(app_dir() / "ui_state.json", json.dumps(state, ensure_ascii=False, indent=2))
    except Exception:
        _log.warning("Не вдалося зберегти стан інтерфейсу", exc_info=True)
        return False


class Library:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else app_dir() / "library.json"
        self.profiles: dict[str, BannerProfile] = {}
        self.templates: list[PatternTemplate] = []
        self.load()

    def load(self):
        if not self.path.exists():
            return
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            _log.error("library.json пошкоджено, перейменовано на .broken", exc_info=True)
            self.path.rename(self.path.with_suffix(".broken"))
            return
        self.profiles = {p["id"]: BannerProfile.from_dict(p) for p in d.get("profiles", [])}
        self.templates = [PatternTemplate.from_dict(t) for t in d.get("templates", [])]

    def save(self) -> bool:
        return fsutil.write_text(self.path, json.dumps({
            "profiles": [p.to_dict() for p in self.profiles.values()],
            "templates": [t.to_dict() for t in self.templates]}, ensure_ascii=False, indent=2))

    # --- профілі ---
    def add_profile(self, path: str, name: str | None = None) -> BannerProfile:
        p = BannerProfile(name=name or Path(path).stem, path=path)
        self.profiles[p.id] = p; self.save(); return p

    def rename(self, pid: str, name: str):
        self.profiles[pid].name = name; self.save()

    def duplicate(self, pid: str) -> BannerProfile:
        c = copy.deepcopy(self.profiles[pid]); c.id = new_id(); c.name += " (копія)"
        self.profiles[c.id] = c; self.save(); return c

    def delete(self, pid: str):
        self.profiles.pop(pid, None); self.save()

    def merge_missing(self, profiles: dict):
        """Підтягує профілі з проєкту, яких немає в бібліотеці."""
        for k, v in profiles.items():
            self.profiles.setdefault(k, v)
        self.save()

    # --- шаблони ---
    def save_template(self, t: PatternTemplate):
        self.templates = [x for x in self.templates if x.name != t.name] + [t]; self.save()

    def delete_template(self, name: str):
        self.templates = [x for x in self.templates if x.name != name]; self.save()

    def template_by_name(self, name: str):
        return next((x for x in self.templates if x.name == name), None)
