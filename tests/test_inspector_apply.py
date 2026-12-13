"""Інспектор «Поява»: панель редагує лише вибір на таймлайні; «Центрувати», «Скинути позицію»,
«Застосувати до всіх M появ», «Лише на цьому відео (K)», «Скасувати зміни» — кожна дія одним Ctrl+Z.
Запуск: python tests/test_inspector_apply.py"""
import os
import subprocess
import sys
import tempfile
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="bl_insp_apply_")

from core.probe import find_tool
from core.models import OVERLAY, PAUSE

FF = find_tool("ffmpeg")
TMP = tempfile.mkdtemp(prefix="bl_insp_apply_media_")


def mk(name: str, dur: float) -> str:
    p = os.path.join(TMP, name)
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=180x320:d={dur}:r=25", "-f", "lavfi",
                    "-i", f"sine=d={dur}", "-shortest", "-c:v", "libx264", "-preset", "ultrafast", p], check=True)
    return p


A, B = mk("a.mp4", 40), mk("b.mp4", 34)
BAN = os.path.join(TMP, "ban.mp4")
subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x00FF00:s=160x90:d=4", BAN], check=True)

from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
app = QApplication([])
from ui.main_window import MainWindow


def wait(n=8):
    for _ in range(n):
        app.processEvents(); QTest.qWait(10)


w = MainWindow(); w.resize(1400, 900); w.show(); wait()
w._settings["auto_banner"] = False      # автоплашка — tests/test_auto_banner.py
w.add_profiles_from_paths([BAN]); wait()
p = w.cur_profile()
p.auto_smart_pause, p.auto_interval, p.default_duration, p.auto_start = False, 8.0, 3.0, 2.0
from core.timing import set_pause_video_min
set_pause_video_min(0)          # тут перевіряємо інше: потрібні щільні Pause (мінімум відео після Pause — у test_timing)
w.set_video_queue([A, B]); wait()
w.fill_profile_full(p); wait()
pls = sorted(w.project.placements, key=lambda x: x.start)
k = len(pls); m = k + len(w._queue_placements[B])
assert k >= 4 and m > k

# прибрані елементи старої панелі
for name in ("c_scope", "s_x", "s_y", "s_scale", "_pos_cells"):
    assert not hasattr(w, name), name

# нічого не вибрано — інспектор схований; ПКМ по картці → «Налаштування нових появ…» показує налаштування профілю
w.select_placement(None); wait()
assert not w.right_card.isVisible(), "без вибору інспектор схований"
w.open_new_defaults(); wait()
assert w.right_card.isVisible() and w.insp_stack.currentIndex() == 1
assert w.lbl_param_info.text() == f"Налаштування для нових плашок · {w.cur_profile().name}", w.lbl_param_info.text()
assert not w.apply_card.isVisibleTo(w.insp_simple) and not w.b_center.isVisibleTo(w.insp_full), (w.apply_card.isVisibleTo(w.insp_simple), w.b_center.isVisibleTo(w.insp_full))
assert w.g_newdef.isVisible() and not w.lbl_insp_empty.isVisible()
_cp = w.cur_profile()
assert abs(w.s_nd_start.value() - _cp.auto_start) < 1e-6 and abs(w.s_nd_interval.value() - _cp.auto_interval) < 1e-6
_before = [q.to_dict() for q in w.project.placements]
_old = (_cp.auto_start, _cp.auto_interval)
w.s_nd_start.setValue(_cp.auto_start + 1); w.s_nd_interval.setValue(12.5); wait()
assert abs(_cp.auto_start - (_old[0] + 1)) < 1e-6
assert _cp.auto_interval == 12.5 and w.lbl_nd_times.text().startswith("Появи: 3, 15.5")
assert [q.to_dict() for q in w.project.placements] == _before                # наявні появи не змінились
_cp.auto_start, _cp.auto_interval = _old; w.refresh_inspector()

# одна поява: заголовок, підзаголовок, кнопки з кількостями
w.select_placement(pls[1].id); wait()
assert w.lbl_param_info.text() == f"{p.name} · поява 2 з {k}", w.lbl_param_info.text()
assert "a.mp4" in w.lbl_sel_sub.text() and "–" in w.lbl_sel_sub.text()
assert not w.apply_card.isVisibleTo(w.insp_simple) and w.b_center.isVisibleTo(w.insp_full) and w.b_reset_pos.isVisibleTo(w.insp_full), "без змін картки немає"
assert w.b_apply_all.text() == f"Застосувати до всіх {m} появ «{p.name}»", w.b_apply_all.text()
assert w.b_apply_video.text() == f"Лише на цьому відео ({k})"
assert not w.b_revert.isEnabled()

# зміни — лише ця поява; «Скасувати зміни» повертає стан на момент вибору
w.on_item_moved(pls[1].id, 0.2, 0.3); w.on_item_scaled(pls[1].id, 0.6); w.s_dur.setValue(2.0); wait()
assert pls[1].cx == 0.2 and pls[0].cx is None and pls[1].duration == 2.0
assert w.b_revert.isEnabled() and w.apply_card.isVisibleTo(w.insp_simple), "є зміни — картка «Застосувати до всіх» з'являється"
w.revert_selection_changes(); wait()
assert not w.apply_card.isVisibleTo(w.insp_simple), "після «Скасувати зміни» картка ховається"
q1 = w.placement_by_id(pls[1].id)
assert q1.cx is None and q1.scale is None and q1.duration == 3.0, (q1.cx, q1.scale, q1.duration)
w.undo(); wait()                                       # один Ctrl+Z — знову змінена
q1 = w.placement_by_id(pls[1].id)
assert q1.cx == 0.2 and q1.duration == 2.0

# «Центрувати» — центр, розмір не змінюється; один Ctrl+Z
w.select_placement(q1.id); wait()
sc = q1.resolved(p)["scale"]
w.center_selection(); wait()
q1 = w.placement_by_id(q1.id)
r = q1.resolved(p)
assert (r["cx"], r["cy"]) == (0.5, 0.5) and abs(r["scale"] - sc) < 1e-9
w.undo(); wait()
assert w.placement_by_id(q1.id).cx == 0.2

# «Скинути позицію» — до збереженого в профілі (last_used), інакше — типові профілю
p.last_used = {"cx": 0.4, "cy": 0.7, "scale": 0.5}
w.select_placement(q1.id); wait()
w.reset_selection_position(); wait()
r = w.placement_by_id(q1.id).resolved(p)
assert (r["cx"], r["cy"], r["scale"]) == (0.4, 0.7, 0.5), r
w.undo(); wait()
p.last_used = {}
w.reset_selection_position(); wait()
q1 = w.placement_by_id(q1.id)
assert q1.cx is None and q1.cy is None and q1.scale is None
w.undo(); wait()

# мультивибір: «Центрувати» для всіх вибраних, заголовок «Вибрано N появ»
pls = sorted(w.project.placements, key=lambda x: x.start)
w.select_many([pls[0].id, pls[2].id], pls[0].id); wait()
assert w.lbl_param_info.text() == "Вибрано 2 появи" and "вибрані 2 появи" in w.lbl_apply.text()
w.center_selection(); wait()
assert all(w.placement_by_id(x.id).resolved(p)["cx"] == 0.5 for x in (pls[0], pls[2]))
w.undo(); wait()

# «Лише на цьому відео»: усі появи профілю на поточному відео, інше відео не чіпаємо
pls = sorted(w.project.placements, key=lambda x: x.start)
w.select_placement(pls[1].id); wait()
w.on_item_moved(pls[1].id, 0.25, 0.35); w.c_mode.setCurrentIndex(1); wait()
assert pls[1].mode == OVERLAY
w.apply_selection_to_profile(all_videos=False); wait()
assert all(abs(x.resolved(p)["cx"] - 0.25) < 1e-9 for x in w.project.placements)
assert all(x.mode == OVERLAY or x.start + 3.0 > w.info.duration for x in w.project.placements)
assert all(x.cx is None and x.mode == PAUSE for x in w._queue_placements[B])
w.undo(); wait()
assert sum(1 for x in w.project.placements if x.cx == 0.25) == 1

# «Застосувати до всіх M появ»: обидва відео пачки + типові для нових; один Ctrl+Z на обох
w.select_placement(pls[1].id); wait()
w.apply_selection_to_profile(all_videos=True); wait()
assert all(abs(x.resolved(p)["cx"] - 0.25) < 1e-9 for x in w._queue_placements[B])
assert p.last_used.get("cx") == 0.25 and p.auto_mode == OVERLAY
assert "Застосовано до" in w.statusBar().currentMessage()
w.undo(); wait()
assert all(x.cx is None for x in w._queue_placements[B]), [x.cx for x in w._queue_placements[B]]
assert sum(1 for x in w.project.placements if x.cx == 0.25) == 1
print("[OK] inspector: selection-only panel, centre / reset position / apply to all / this video / revert, one undo each")
os._exit(0)
