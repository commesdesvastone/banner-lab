"""Автозбереження незбереженого проєкту і відновлення після збою (без Qt)."""
from __future__ import annotations
import json
import os
import time
from pathlib import Path
from .models import Project
from .store import app_dir


def _dir() -> Path:
    d = app_dir() / "autosave"; d.mkdir(parents=True, exist_ok=True); return d


def write(project: Project, original_path: str | None):
    """Атомарно зберігає копію проєкту і відомості про неї."""
    d = _dir()
    tmp = d / "autosave.tmp"
    tmp.write_text(project.to_json(), encoding="utf-8")
    os.replace(tmp, d / "autosave.bsproj")
    meta = {"original_path": original_path or "", "saved_at": time.time(),
            "video_path": project.video_path, "placements": len(project.placements)}
    (d / "autosave.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")


def pending() -> dict | None:
    """Відомості про незавершену сесію або None."""
    d = _dir()
    if not (d / "autosave.bsproj").exists():
        return None
    try:
        meta = json.loads((d / "autosave.json").read_text(encoding="utf-8"))
    except Exception:
        meta = {}
    meta["path"] = str(d / "autosave.bsproj")
    return meta


def load() -> Project:
    return Project.load(str(_dir() / "autosave.bsproj"))


def clear():
    for n in ("autosave.bsproj", "autosave.json", "autosave.tmp"):
        try: (_dir() / n).unlink()
        except FileNotFoundError: pass
