"""Імпорт усіх ui-модулів з підробленим PySide6 — ловить циклічні імпорти й помилки на рівні модуля."""
import sys
import types
import importlib
class _Any:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return _Any()
    def __getattr__(self, n): return _Any()
    def __or__(self, o): return self
    __ror__ = __or__
    def __iter__(self): return iter(())
class _Mod(types.ModuleType):
    def __getattr__(self, n):
        if n.startswith("__"): raise AttributeError(n)
        c = type(n, (_Any,), {}); setattr(self, n, c); return c
for m in ["PySide6", "PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets", "PySide6.QtMultimedia",
          "PySide6.QtMultimediaWidgets", "PySide6.QtOpenGLWidgets"]:
    sys.modules[m] = _Mod(m)
import os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for mod in ["ui.common", "ui.preview", "ui.timeline", "ui.dialogs", "ui.winnative", "ui.theme",
            "ui.mw_build", "ui.mw_library", "ui.mw_queue", "ui.mw_project", "ui.mw_playback", "ui.mw_inspector",
            "ui.mw_actions", "ui.main_window", "ui.export_dialog", "ui.start_panel"]:
    importlib.import_module(mod)
from ui.main_window import MainWindow
mro = [c.__name__ for c in MainWindow.__mro__]

names = {}
for c in MainWindow.__mro__[:-3]:
    for k, v in vars(c).items():
        if callable(v) and not k.startswith("__"):
            names.setdefault(k, []).append(c.__name__)
dups = {k: v for k, v in names.items() if len(v) > 1}
assert not dups, f"Метод визначено в кількох міксинах: {dups}"
print("[OK] All UI modules import; no duplicate mixin methods")
