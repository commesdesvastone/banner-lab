"""Пачка й перемикання відео: плашки не переходять з відео на відео, «На всю довжину відео» в пачці рахує
кожне відео за його власною довжиною, смуга кадрів таймлайну на всю довжину.
Запуск: python tests/test_batch_fixes.py"""
import os
import subprocess
import sys
import tempfile
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="bl_batchfix_")


def _fail(*exc):           # помилка → одразу код 1 (інакше Qt-вікно не дає процесу завершитись і CI висить)
    import traceback
    traceback.print_exception(*exc); sys.stdout.flush(); sys.stderr.flush(); os._exit(1)


sys.excepthook = _fail

from core.probe import find_tool, probe
from core.models import PAUSE, BannerProfile
from core.timing import tail_guard

FF = find_tool("ffmpeg")
TMP = tempfile.mkdtemp(prefix="bl_batchfix_media_")


def mk(name: str, dur: float) -> str:
    p = os.path.join(TMP, name)
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=180x320:d={dur}:r=25",
                    "-f", "lavfi", "-i", f"sine=d={dur}", "-shortest", "-c:v", "libx264", "-preset", "ultrafast",
                    "-g", "250", p], check=True)
    return p


A, B, C, S = mk("a.mp4", 28.75), mk("b.mp4", 45.84), mk("c.mp4", 50.09), mk("single.mp4", 17.0)
BAN = os.path.join(TMP, "ban.mp4")
subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x00FF00:s=160x90:d=4", BAN], check=True)
DUR = {p: probe(p).duration for p in (A, B, C, S)}

# --- смуга кадрів: на всю довжину, навіть коли ключовий кадр лише раз на 10 с
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from tests.qtwait import qwait
app = QApplication([])
from PySide6.QtGui import QImage
from core.thumbs import make_strip
im = QImage(make_strip(S))
last = im.pixelColor(im.width() - 4, im.height() // 2)
assert last.value() > 40, f"остання плитка смуги порожня ({last.name()}): смуга обривалась на останньому ключовому кадрі"
print("[OK] timeline strip covers the whole clip (sparse keyframes)")

# --- автозаповнення під час експорту поважає налаштування профілю (як кнопка в редакторі)
from core.batch import fill_profile_on_video, plan_jobs
prof = BannerProfile(name="ban", path=BAN, default_duration=4.0, auto_start=5.0, auto_interval=19.0,
                     auto_smart_pause=False, auto_mode=PAUSE)
for v in (A, B, C):
    pls = fill_profile_on_video(prof, v)
    assert pls and all(p.start < DUR[v] - tail_guard() for p in pls), (v, [p.start for p in pls])
jobs = plan_jobs([A, B], {}, [prof], {prof.id: prof}, TMP)
assert [(p.start, p.duration) for p in jobs[1][2].placements] == [(p.start, p.duration)
                                                                   for p in fill_profile_on_video(prof, B)]
print("[OK] fill_profile_on_video: own duration per video, export autofill = editor fill")

# --- UI
from ui.main_window import MainWindow


def wait(n=10):
    for _ in range(n):
        app.processEvents(); qwait(10)


w = MainWindow(); w.show(); wait()
w._settings["auto_banner"] = False          # автоплашку перевіряє tests/test_auto_banner.py
w.add_profiles_from_paths([BAN]); wait()
p = w.cur_profile()
p.auto_smart_pause, p.auto_interval, p.default_duration = False, 19.0, 4.0

# баг 2: пачка з 3 відео різної довжини — кожне за власною довжиною
w.set_video_queue([A, B, C]); wait()
assert w.project.placements == []
n = w.fill_profile_full(p); wait()


def pls_of(path):
    return w.project.placements if path == w.orig_video else w._queue_placements.get(path, [])


starts = {v: [x.start for x in pls_of(v)] for v in (A, B, C)}
print("fill per video:", {os.path.basename(k): v for k, v in starts.items()})
assert n == sum(len(v) for v in starts.values())
for v in (A, B, C):
    assert starts[v], f"{v}: плашки не розставлено"
    assert max(starts[v]) < DUR[v] - tail_guard(), f"{v}: Pause у захисному хвості"
assert len(starts[A]) < len(starts[B]) <= len(starts[C]), "коротше відео — менше появ"
assert starts[B] == [x.start for x in fill_profile_on_video(p, B, DUR[B])]
assert w._refresh_queue_ui() is None and "плашок" in w.queue_list.item(2).text()

# один Ctrl+Z прибирає розстановку з усіх відео
w.undo(); wait()
assert all(not pls_of(v) for v in (A, B, C)), {v: pls_of(v) for v in (A, B, C)}
w.redo(); wait()
assert [x.start for x in pls_of(C)] == starts[C]

# баг 1: перехід на інше відео пачки — лише його плашки
w.step_queue(1); wait()
assert w.orig_video == B and [x.start for x in w.project.placements] == starts[B]
w.step_queue(1); wait()
assert w.orig_video == C and [x.start for x in w.project.placements] == starts[C]
w.step_queue(-2); wait()
assert w.orig_video == A and [x.start for x in w.project.placements] == starts[A]

# ще не відкрите відео пачки без плашок — порожній таймлайн, а не плашки попереднього
w.set_video_queue([A, B]); wait()
w.fill_profile_full(p); w._queue_placements.pop(B, None)
w.step_queue(1); wait()
assert w.orig_video == B and w.project.placements == [], "плашки попереднього відео не мають переходити"

# баг 1: одне відео після пачки / під час відтворення — чистий таймлайн тієї ж довжини
w.set_video_queue([A, B, C]); wait(); w.fill_profile_full(p); wait()
w.main_player.play(); wait(5)
w.open_single_video(S); wait()
assert w.orig_video == S and w.project.placements == [] and w._video_queue == []
assert abs(w.timeline.duration - DUR[S]) < 0.05
assert w.queue_list.count() == 1 and "без плашок" in w.queue_list.item(0).text()
w.fill_profile_full(p); k = len(w.project.placements)
w.open_single_video(S); wait()
assert len(w.project.placements) == k, "те саме відео ще раз — плашки лишаються"
print("[OK] batch fill per video duration (one undo); switching videos never carries placements over")

# --- прибрати відео з черги: ×, меню, Delete; Ctrl+Z повертає на те саме місце з плашками
w.set_video_queue([A, B, C]); wait(); w.fill_profile_full(p); wait()
saved = {v: [x.start for x in pls_of(v)] for v in (A, B, C)}
assert "3 відео" in w.lbl_head.text()          # «Тихий режим»: кількість — у шапці
w.remove_from_queue(1); wait()                                  # не поточне
assert w._video_queue == [A, C] and w.orig_video == A and w._queue_idx == 0 and B not in w._queue_placements
assert "2 відео" in w.lbl_head.text() and w.queue_list.count() == 2
w.undo(); wait()
assert w._video_queue == [A, B, C] and w.orig_video == A and [x.start for x in pls_of(B)] == saved[B]
w.step_queue(1); wait(); assert w.orig_video == B
w.remove_from_queue(1); wait()                                  # поточне → відкривається наступне
assert w._video_queue == [A, C] and w.orig_video == C and [x.start for x in w.project.placements] == saved[C]
w.undo(); wait()
assert w._video_queue == [A, B, C] and w.orig_video == B and [x.start for x in w.project.placements] == saved[B]
w.redo(); wait()
assert w._video_queue == [A, C] and w.orig_video == C
w.undo(); wait()
# Delete у списку черги
w.queue_list.setFocus(); w.queue_list.setCurrentRow(2); w.delete_selected(); wait()
assert w._video_queue == [A, B] and w.orig_video == B
# × на рядку (клік по хрестику), а не по самому рядку
from PySide6.QtCore import QPoint, Qt as _Qt
r = w.queue_list.x_rect(0)
QTest.mouseClick(w.queue_list.viewport(), _Qt.MouseButton.LeftButton, pos=QPoint(int(r.center().x()), int(r.center().y())))
wait()
assert w._video_queue in ([B], []) and w.orig_video == B, (w._video_queue, w.orig_video)
# останнє відео → порожній стан; Ctrl+Z повертає
w.remove_from_queue(0); wait()
assert w.orig_video == "" and w.info is None and w.project.placements == [] and w.queue_list.count() == 0
assert "BANNER LAB" in w.lbl_head.text()
w.undo(); wait()
assert w.orig_video == B and [x.start for x in w.project.placements] == saved[B]
# кнопка «Закрити відео» в одиночному режимі — те саме, з Ctrl+Z
w.open_single_video(S); wait(); w.fill_profile_full(p); k = len(w.project.placements)
w.clear_video(); wait(); assert w.orig_video == "" and w.queue_list.count() == 0
w.undo(); wait(); assert w.orig_video == S and len(w.project.placements) == k
print("[OK] remove video from queue: ×, Delete, current/last video, export count, undo/redo")

# --- перетягування іншої плашки: замінює попередню на ВСІХ відео пачки, без вікон, один Ctrl+Z
from PySide6.QtCore import QMimeData, QPointF
from PySide6.QtGui import QDropEvent
from core.models import OVERLAY
import ui.mw_project as mp
BAN2 = os.path.join(TMP, "ban2.mp4")
subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x00FF00:s=160x90:d=4", BAN2], check=True)
w.add_profiles_from_paths([BAN2]); wait()
p2 = w.cur_profile(); assert p2.id != p.id
p2.auto_mode, p2.auto_smart_pause, p2.auto_interval, p2.default_duration = OVERLAY, False, 12.0, 4.0
p2.auto_replace = False                                          # налаштування діалогу на перетягування не впливає


def forbidden(*a, **k):
    raise AssertionError("перетягування не має відкривати вікон")


mp.ask_confirm = mp.show_notice = mp.AutoFillDialog = forbidden
_mds = []                                                        # QMimeData живе, поки живе подія


def drop(pid):
    md = QMimeData(); md.setData("application/x-bannerlab-profile", pid.encode()); _mds.append(md)
    w.on_view_drop(QDropEvent(QPointF(20, 20), _Qt.DropAction.CopyAction, md, _Qt.MouseButton.LeftButton,
                              _Qt.KeyboardModifier.NoModifier)); wait()


def kinds(path):
    return {(x.profile_id, x.mode) for x in pls_of(path)}


w.set_video_queue([A, B, C]); wait()
drop(p.id)
assert all(kinds(v) == {(p.id, PAUSE)} for v in (A, B, C)), [kinds(v) for v in (A, B, C)]
first = {v: [x.start for x in pls_of(v)] for v in (A, B, C)}
w.start_pause(w.project.placements[0]); assert w.pause_ctx         # прев'ю саме стоїть на паузі старої плашки
u0 = len(w._undo_stack)
msgs = []; w.statusBar().messageChanged.connect(msgs.append)      # фонові повідомлення (проксі) можуть перебити
drop(p2.id)
assert all(kinds(v) == {(p2.id, OVERLAY)} for v in (A, B, C)), [kinds(v) for v in (A, B, C)]
assert w.pause_ctx is None and not w.pause_timer.isActive(), "пауза видаленої плашки не має висіти"
assert len(w._undo_stack) == u0 + 1, "один крок Ctrl+Z"
assert any("замінено" in m for m in msgs), msgs
w.main_player.pause()
w.undo(); wait()
assert all(kinds(v) == {(p.id, PAUSE)} and [x.start for x in pls_of(v)] == first[v] for v in (A, B, C))
w.redo(); wait(); assert all(kinds(v) == {(p2.id, OVERLAY)} for v in (A, B, C))
# діалог «Додати на відео» без заміни — як і раніше, додає до наявних
p.auto_replace = True; w.fill_profile_full(p); wait()
assert kinds(C) == {(p.id, PAUSE), (p2.id, OVERLAY)}
# одне відео — так само замінює
w.open_single_video(S); wait(); drop(p.id); drop(p2.id)
assert kinds(S) == {(p2.id, OVERLAY)}
# пауза в прев'ю стоїть (не грає) — після заміни відео не запускається саме
w.start_pause(w.project.placements[0], 1.0, run=False); drop(p.id)
assert w.pause_ctx is None and w.main_player.playbackState() != w.main_player.PlaybackState.PlayingState
# автоплашка ще рахується у фоні, а користувач уже перетягнув іншу — запізнілий результат відкидається
w._settings["auto_banner"] = True; w._ui_state["last_applied_profile_id"] = p.id
w.set_video_queue([A, B, C]); assert w._auto_banner_busy
drop(p2.id); assert not w._auto_banner_busy; w._queue_placements[C] = []
wait(150); assert pls_of(C) == [] and kinds(A) == kinds(B) == {(p2.id, OVERLAY)}
w._settings["auto_banner"] = False; w.open_single_video(S); wait()
print("[OK] drop replaces every banner on all batch videos, no dialogs, one undo")

# --- прибрати всі відео з черги однією дією
assert w.btn_q_clear.isHidden(), "одне відео — кнопка не потрібна"
w.set_video_queue([A, B, C]); wait(); drop(p.id); w.step_queue(1); wait()
w.show_left_page(0); assert w.btn_q_clear.isHidden(), "на вкладці «Плашки» кошика черги немає"
w.show_left_page(1); assert not w.btn_q_clear.isHidden()
for _ in range(2):                                               # undo → redo → undo теж працює
    if _ == 0:
        w.btn_q_clear.click()
    else:
        w.redo()
    wait()
    assert w._video_queue == [] and w.orig_video == "" and w.info is None and w.project.placements == []
    assert w.queue_list.count() == 0 and w.btn_q_clear.isHidden() and not w._queue_placements
    assert not w.act_clear_all.isVisible()
    w.undo(); wait()
    assert w._video_queue == [A, B, C] and w.orig_video == B and w._queue_idx == 1
    assert all([x.start for x in pls_of(v)] == first[v] for v in (A, B, C))
w.remove_all_from_queue(); wait(); w.set_video_queue([C, A]); wait()
assert w._video_queue == [C, A] and w.orig_video == C and w.project.placements == [], "нова пачка — з чистого аркуша"
w.open_single_video(S); wait()
print("[OK] remove all videos from queue, undo/redo, fresh batch afterwards")
assert w.btn_clear_v.accessibleName() == "Закрити відео" and "черги" in w.btn_clear_v.toolTip()
assert w.act_clear_cur.text() == "Видалити на цьому відео"
print("[OK] clear labels: «Закрити відео», «Видалити всі плашки на відео»")
os._exit(0)
