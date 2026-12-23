"""Мультивибір плашок на таймлайні: Ctrl/Shift+клік, рамка, Ctrl+A / «Вибрати всі», перетягування всіх разом
(у межах правил хвоста), Delete / Ctrl+C / Ctrl+V для вибору, рух і розмір на кадрі для всіх вибраних.
Запуск: python tests/test_multiselect.py"""
import os
import subprocess
import sys
import tempfile
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="bl_multisel_")

from core.probe import find_tool
from core.models import PAUSE, OVERLAY
from core.timing import tail_guard

FF = find_tool("ffmpeg")
TMP = tempfile.mkdtemp(prefix="bl_multisel_media_")
V = os.path.join(TMP, "v.mp4")
subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=180x320:d=46:r=25", "-f", "lavfi",
                "-i", "sine=d=46", "-shortest", "-c:v", "libx264", "-preset", "ultrafast", V], check=True)
BAN = os.path.join(TMP, "ban.mp4")
subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x00FF00:s=160x90:d=4", BAN], check=True)

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt, QPoint
from PySide6.QtTest import QTest
from tests.qtwait import qwait
app = QApplication([])
from ui.main_window import MainWindow


def wait(n=8):
    for _ in range(n):
        app.processEvents(); qwait(10)


w = MainWindow(); w.resize(1400, 900); w.show(); wait()
w._settings["auto_banner"] = False      # автоплашка — tests/test_auto_banner.py
w.add_profiles_from_paths([BAN]); wait()
p = w.cur_profile()
p.auto_smart_pause, p.auto_interval, p.default_duration, p.auto_start = False, 10.0, 3.0, 2.0
from core.timing import set_pause_video_min
set_pause_video_min(0)          # тут перевіряємо інше: потрібні щільні Pause (мінімум відео після Pause — у test_timing)
w.open_single_video(V); wait()
w.fill_profile_full(p); wait()
pls = sorted(w.project.placements, key=lambda x: x.start)
starts0 = [x.start for x in pls]
assert len(pls) >= 4, starts0
tl = w.timeline
tl.fit(1200); wait()


def center(pl):
    lane = {q.id: ln for q, ln in tl.layout_lanes()}[pl.id]
    r = tl.rect_of(pl, lane)
    return QPoint(int(r.center().x()), int(r.center().y()))


NO, CTRL, SHIFT = Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier
L = Qt.MouseButton.LeftButton

# Ctrl+A / «Вибрати всі» → Delete прибирає всі; один Ctrl+Z повертає
w.act_sel_all.trigger(); wait()
assert len(w.selected_ids) == len(pls) and w.act_sel_all.text().startswith("Вибрати всі")
assert "Вибрано" in w.lbl_param_info.text()
w.delete_selected(); wait()
assert w.project.placements == []
w.undo(); wait()
pls = sorted(w.project.placements, key=lambda x: x.start)
assert [x.start for x in pls] == starts0

# клік → одна; Ctrl+клік → дві; Ctrl+клік ще раз → знову одна
QTest.mouseClick(tl, L, NO, center(pls[0])); wait()
assert w.selected_ids == [pls[0].id]
QTest.mouseClick(tl, L, CTRL, center(pls[1])); wait()
assert set(w.selected_ids) == {pls[0].id, pls[1].id}
QTest.mouseClick(tl, L, CTRL, center(pls[1])); wait()
assert w.selected_ids == [pls[0].id]
# Shift+клік — діапазон
QTest.mouseClick(tl, L, SHIFT, center(pls[2])); wait()
assert set(w.selected_ids) == {pls[0].id, pls[1].id, pls[2].id}

# перетягування однієї з вибраних — рухаються всі на однаковий час; один Ctrl+Z
a, b, c = pls[0], pls[1], pls[2]
s_a, s_b, s_c = a.start, b.start, c.start
st = center(b)
QTest.mousePress(tl, L, NO, st)
QTest.mouseMove(tl, QPoint(st.x() + int(2.0 * tl.pps), st.y()))
QTest.mouseRelease(tl, L, NO, QPoint(st.x() + int(2.0 * tl.pps), st.y())); wait()
d = b.start - s_b
assert d > 1.0, d
assert abs((a.start - s_a) - d) < 0.02 and abs((c.start - s_c) - d) < 0.02, "усі вибрані зсунуто однаково"
assert pls[3].start == starts0[3], "невибрана — на місці"
assert set(w.selected_ids) == {a.id, b.id, c.id}, "вибір лишився"
w.undo(); wait()
pls = sorted(w.project.placements, key=lambda x: x.start)
assert [x.start for x in pls] == starts0, "один Ctrl+Z повертає всі"

# групу не можна затягнути в захисний хвіст Pause
w.select_all_placements(); wait()
last = max(w.project.placements, key=lambda x: x.start)
st = center(last)
QTest.mousePress(tl, L, NO, st)
QTest.mouseMove(tl, QPoint(st.x() + int(40 * tl.pps), st.y()))
QTest.mouseRelease(tl, L, NO, QPoint(st.x() + int(40 * tl.pps), st.y())); wait()
vd = w.info.duration
assert all(x.start < vd - tail_guard() for x in w.project.placements if x.mode == PAUSE), \
    [x.start for x in w.project.placements]
w.undo(); wait()

# клік без перетягування по одній із вибраних — лишається лише вона
pls = sorted(w.project.placements, key=lambda x: x.start)
w.select_all_placements(); wait()
QTest.mouseClick(tl, L, NO, center(pls[1])); wait()
assert w.selected_ids == [pls[1].id]

# рамка по порожньому місцю доріжки
r0 = tl.rect_of(pls[0], 0); r1 = tl.rect_of(pls[1], 0)
y = int(r0.center().y())
x0, x1 = int(r0.left()) - 4, int(r1.right()) + 2
QTest.mouseClick(tl, L, NO, QPoint(x0 - 2, y)); wait()           # клік у порожнє — зняти вибір
assert w.selected_ids == []
QTest.mousePress(tl, L, NO, QPoint(x0, y))
QTest.mouseMove(tl, QPoint((x0 + x1) // 2, y + 2)); QTest.mouseMove(tl, QPoint(x1, y + 3))
QTest.mouseRelease(tl, L, NO, QPoint(x1, y + 3)); wait()
assert set(w.selected_ids) == {pls[0].id, pls[1].id}, w.selected_ids

# Ctrl+C / Ctrl+V — два з тим самим проміжком від позначки часу
gap = pls[1].start - pls[0].start
from core.timing import output_time
spans = [(x.start, x.duration) for x in w.playable_pauses()]
w.copy_selected(); w.seek(output_time(20.0, spans), throttle=False); wait()   # плейхед — у часі готового ролика
assert abs(w.cur_time() - 20.0) < 0.05, w.cur_time()
n0 = len(w.project.placements)
w.paste_placement(); wait()
assert len(w.project.placements) == n0 + 2
new = sorted((x for x in w.project.placements if x.id in w.selected_ids), key=lambda x: x.start)
assert len(new) == 2 and abs((new[1].start - new[0].start) - gap) < 0.02 and abs(new[0].start - 20.0) < 0.05
w.undo(); wait()

# інспектор: тривалість і режим — для всіх вибраних
pls = sorted(w.project.placements, key=lambda x: x.start)
w.select_many([pls[0].id, pls[1].id], pls[0].id); wait()
w.s_dur.setValue(2.0); wait()
assert pls[0].duration == 2.0 and pls[1].duration == 2.0 and pls[2].duration != 2.0
w.c_mode.setCurrentIndex(1); wait()
assert pls[0].mode == OVERLAY and pls[1].mode == OVERLAY and pls[2].mode == PAUSE

# кадр: тягнемо одну — зсуваються всі вибрані; масштаб — пропорційно
prof = w.profile_of(pls[0].profile_id)
r0, r1 = pls[0].resolved(prof), pls[1].resolved(prof)
w.on_item_moved(pls[0].id, r0["cx"] - 0.1, r0["cy"] + 0.05)
assert abs(pls[1].cx - (r1["cx"] - 0.1)) < 1e-6 and abs(pls[1].cy - (r1["cy"] + 0.05)) < 1e-6
w.on_item_scaled(pls[0].id, r0["scale"] * 1.5)
assert abs(pls[1].scale - r1["scale"] * 1.5) < 1e-6
assert pls[2].cx is None or abs(pls[2].resolved(prof)["cx"] - r0["cx"]) < 1e-6, "невибрана не рухається"
# Pause не накладаються: перетягування на сусідню Pause повертається, старт в інспекторі — відмова, додавання — зсув
pz = sorted((x for x in w.project.placements if x.mode == PAUSE), key=lambda x: x.start)
a2, b2 = pz[-2], pz[-1]
s_a2 = a2.start
w.select_placement(a2.id); wait()
st = center(a2); dx = int((b2.start - a2.start - 1.0) * tl.pps)
QTest.mousePress(tl, L, NO, st); QTest.mouseMove(tl, QPoint(st.x() + dx, st.y()))
QTest.mouseRelease(tl, L, NO, QPoint(st.x() + dx, st.y())); wait()
assert a2.start == s_a2 and "накладатися" in w.statusBar().currentMessage(), (a2.start, s_a2)
w.s_start.setValue(b2.start + 0.5); wait()
assert w.placement_by_id(a2.id).start == s_a2, "старт на іншій Pause — не змінено"
placed = w._place_manual(round(a2.start + 1.0, 2), 1.0, PAUSE)
assert placed is not None and not any(x.mode == PAUSE and placed[0] < x.start + x.duration - 1e-6
                                      and x.start < placed[0] + 1.0 - 1e-6 for x in w.project.placements), placed
print("[OK] multi-select: Ctrl/Shift+click, band, Ctrl+A, group drag (tail-safe, one undo), delete, copy/paste, "
      "inspector and on-frame drag apply to all selected")
os._exit(0)
