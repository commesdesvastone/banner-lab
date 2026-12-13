"""Згорнута ліва колонка (Ctrl+B): смужка мініатюр плашок, вибір кліком, «+», лічильник відео, стан у ui_state.
Запуск: python tests/test_left_rail.py"""
import sys
import os
import subprocess
import tempfile
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="bl_rail_")


def _fail(*exc):           # помилка → одразу код 1 (інакше Qt-вікно не дає процесу завершитись і CI висить)
    import traceback
    traceback.print_exception(*exc); sys.stdout.flush(); sys.stderr.flush(); os._exit(1)


sys.excepthook = _fail
from core.probe import find_tool
FF = find_tool("ffmpeg")
TMP = tempfile.mkdtemp(prefix="bl_rail_media_")
MAIN, B1, B2 = (os.path.join(TMP, n) for n in ("main.mp4", "b1.mp4", "b2.mp4"))
subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=540x960:d=4:r=25", MAIN], check=True)
for b, c in ((B1, "0x00FF00"), (B2, "0x00EE00")):
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={c}:s=320x180:d=2", b], check=True)
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
app = QApplication([])
from ui.main_window import MainWindow
from ui.mw_build import LEFT_W
from core.store import load_ui_state
w = MainWindow(); w.resize(1300, 850); w.show(); app.processEvents()
w._settings["auto_banner"] = False
w.load_video(MAIN); w.add_profiles_from_paths([B1, B2]); app.processEvents()
ids = list(w.library.profiles)
from PySide6.QtGui import QShortcut, QKeySequence
ctrl_b = next(sc for sc in w.findChildren(QShortcut) if sc.key() == QKeySequence("Ctrl+B"))   # без фокусу вікна (CI)

assert not w._left_collapsed and w.left_panel.isVisible() and not w.left_rail.isVisible()
ctrl_b.activated.emit(); app.processEvents()
assert w._left_collapsed and w.left_rail.isVisible() and not w.left_panel.isVisible(), "Ctrl+B згортає"
assert w.left_card.width() == 56, w.left_card.width()
assert load_ui_state().get("left_collapsed") is True, "стан пам'ятається"
assert w.rail_list.count() == len(ids)
names = [w.rail_list.item(i).toolTip() for i in range(w.rail_list.count())]
assert names == [w.library.profiles[i].name for i in ids], names
cur = w.rail_list.currentItem(); assert cur is not None and cur.data(Qt.ItemDataRole.UserRole) == w.current_profile_id
other = next(i for i in range(w.rail_list.count()) if w.rail_list.item(i).data(Qt.ItemDataRole.UserRole) != w.current_profile_id)
target = w.rail_list.item(other).data(Qt.ItemDataRole.UserRole)
r = w.rail_list.visualItemRect(w.rail_list.item(other))
QTest.mouseClick(w.rail_list.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, r.center()); app.processEvents()
assert w.current_profile_id == target, "клік по мініатюрі вибирає плашку"
assert "1" in w.btn_rail_videos.text() and w.btn_rail_new.isVisible()
w.btn_rail_videos.click(); app.processEvents()
assert not w._left_collapsed and w.left_stack.currentIndex() == 1, "значок відео розгортає список відео"
ctrl_b.activated.emit(); app.processEvents()
w.btn_left_expand.click(); app.processEvents()
assert not w._left_collapsed and w.left_card.width() == LEFT_W and load_ui_state().get("left_collapsed") is False
print("[OK] left column collapses to a 56 px rail (Ctrl+B): thumbnails select, +, video badge, state remembered")
os._exit(0)
