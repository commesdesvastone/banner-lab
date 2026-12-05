"""Будує головне вікно з підробленим Qt (без дисплея і без PySide6): ловить помилки в коді побудови інтерфейсу."""
import sys
import types
import os
class _Any:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return _Any()
    def __getattr__(self, n):
        if n.startswith("__") and n.endswith("__"): raise AttributeError(n)
        return _Any()
    def __or__(self, o): return self
    __ror__ = __or__; __and__ = __or__; __rand__ = __or__
    def __iter__(self): return iter(())
    def __bool__(self): return False
    def __int__(self): return 0
    def __index__(self): return 0
    def __float__(self): return 0.0
    def __len__(self): return 0
    def __gt__(self, o): return False
    __lt__ = __ge__ = __le__ = __gt__
    def __add__(self, o): return _Any()
    __radd__ = __sub__ = __rsub__ = __mul__ = __rmul__ = __truediv__ = __rtruediv__ = __neg__ = __pow__ = __rpow__ = __add__
    def __str__(self): return ""
    def __hash__(self): return 1
    def __eq__(self, o): return False
class _Meta(type):
    def __getattr__(cls, n):
        if n.startswith("__") and n.endswith("__"): raise AttributeError(n)
        return _Any()
class _Mod(types.ModuleType):
    def __getattr__(self, n):
        if n.startswith("__"): raise AttributeError(n)
        c = _Meta(n, (_Any,), {}); setattr(self, n, c); return c
for m in ["PySide6", "PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets", "PySide6.QtMultimedia",
          "PySide6.QtMultimediaWidgets", "PySide6.QtOpenGLWidgets"]:
    sys.modules[m] = _Mod(m)
sys.modules["PySide6.QtCore"].Signal = lambda *a, **k: _Any()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import tempfile
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="bl_ui_")
import core.store as _cs
_cs.save_ui_state = lambda *a, **k: None
from ui.main_window import MainWindow
w = MainWindow()
w.toggle_compact(True); w.toggle_compact(False)
w._refresh_queue_ui(); w.refresh_profiles(); w.refresh_all(); w._adapt_header(); w._sync_pos_cells()
w._update_pause_badge(); w.jump_placement(1); w._autosave(); w._offer_recovery()
from ui.export_dialog import ExportDialog
d = ExportDialog(w, ["/tmp/a.mp4", "/tmp/b.mp4"], {}, {}, [], ui_state={})
d._update_summary(); d._on_planned([("/tmp/a.mp4", "/tmp/out/a.mp4")]); d.rows[0].update_state(0.5, "work"); d.rows[1].update_state(1.0, "done: x")
print("[OK] MainWindow, compact mode, refresh paths and ExportDialog construct without errors (stub Qt)")
