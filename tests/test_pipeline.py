"""Перевірки оптимізацій експорту: обрізка полів плашки, eq-затемнення, Smart Copy, паралельна пачка.
Запуск: python tests/test_pipeline.py
"""
import os
import subprocess
import sys
import tempfile
import threading
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
from core.models import BannerProfile, Placement, Project, PAUSE, OVERLAY
from core.probe import probe, find_tool
import core.bbox as B
from core.exporter import build_plan, run_export, export_one
from core.batch import plan_jobs, run_batch

FF = find_tool("ffmpeg")
tmp = tempfile.mkdtemp(prefix="bl_pipe_")
sh = lambda *a: subprocess.run([FF, "-v", "error", "-y", *a], check=True)


def frame(path, t, w=180, h=320):
    raw = subprocess.run([FF, "-v", "error", "-ss", str(t), "-i", path, "-frames:v", "1", "-vf", f"scale={w}:{h}",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(h, w, 3).astype(int)


main = os.path.join(tmp, "main.mp4"); long_ = os.path.join(tmp, "long.mp4"); ban = os.path.join(tmp, "ban.mp4")
sh("-f", "lavfi", "-i", "testsrc2=size=360x640:rate=30:duration=12", "-f", "lavfi", "-i", "sine=f=440:duration=12",
   "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", main)
sh("-f", "lavfi", "-i", "testsrc2=size=360x640:rate=30:duration=40", "-f", "lavfi", "-i", "sine=f=440:duration=40",
   "-c:v", "libx264", "-preset", "ultrafast", "-g", "30", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", long_)
sh("-f", "lavfi", "-i", "color=c=0x00FF00:s=360x640:r=30:d=3", "-vf",
   "drawbox=x=80:y=220:w=200:h=120:color=red:t=fill,drawbox=x=150:y=260:w=40:h=40:color=white:t=fill",
   "-c:v", "libx264", "-pix_fmt", "yuv420p", ban)

# 1. Обрізка прозорих полів не змінює жодного пікселя
prof = BannerProfile(name="B", path=ban, scale=0.7, cx=0.45, cy=0.6, anim_type="slide_up")
pr = Project(video_path=main, placements=[Placement(profile_id=prof.id, mode=PAUSE, start=3, duration=2),
                                          Placement(profile_id=prof.id, mode=OVERLAY, start=7, duration=2)])
info = probe(main)
bb = B.content_bbox(ban, 360, 640, True, "#00FF00", 34, 0)
assert bb is not None, "bbox not detected"
outs = []
for crop in (True, False):
    saved = B.content_bbox
    if not crop:
        B.content_bbox = lambda *a, **k: None
    o = os.path.join(tmp, f"crop_{crop}.mp4")
    run_export(build_plan(pr, {prof.id: prof}, info, o, encoder="libx264", crf=8, preset="ultrafast"))
    B.content_bbox = saved
    outs.append(o)
for t in (3.1, 4.0, 7.5):
    d = np.abs(frame(outs[0], t) - frame(outs[1], t)).mean()
    assert d < 0.5, (t, d)
print("[OK] Crop of transparent margins is pixel-identical; bbox =", bb)

# 2. eq-затемнення ≈ накладанню чорного (±2 рівні)
prof_d = BannerProfile(name="D", path=ban, scale=0.3, cx=0.5, cy=0.15, bg_dim=50, bg_dim_fade=0.0)
pr_d = Project(video_path=main, placements=[Placement(profile_id=prof_d.id, mode=OVERLAY, start=2, duration=4)])
o_d = os.path.join(tmp, "dim.mp4")
run_export(build_plan(pr_d, {prof_d.id: prof_d}, info, o_d, encoder="libx264", crf=8, preset="ultrafast"))
src_f, dim_f = frame(main, 4.0), frame(o_d, 4.0)
region = (slice(160, 320), slice(0, 180))           # нижня частина кадру, без плашки
ratio = dim_f[region].mean() / max(1e-6, src_f[region].mean())
assert 0.42 < ratio < 0.62, ratio
assert np.abs(frame(main, 1.0) - frame(o_d, 1.0)).mean() < 2.0   # поза вікном — без змін
print(f"[OK] eq dimming 50% -> brightness ratio {ratio:.2f}")

# 3. Smart Copy: правильна тривалість, без помилок декодування
pr_l = Project(video_path=long_, placements=[Placement(profile_id=prof.id, mode=PAUSE, start=10, duration=2),
                                             Placement(profile_id=prof.id, mode=OVERLAY, start=30, duration=2)])
o_s = os.path.join(tmp, "smart.mp4")
label = export_one(pr_l, {prof.id: prof}, probe(long_), o_s)
oi = probe(o_s)
assert abs(oi.duration - 42.0) < 0.35, oi.duration
err = subprocess.run([FF, "-v", "error", "-i", o_s, "-f", "null", "-"], capture_output=True, text=True).stderr.strip()
assert not err, err[:300]
assert frame(o_s, 11.0)[:, :, 0].mean() > frame(long_, 10.0)[:, :, 0].mean() - 50   # плашка на місці під час паузи
nf = subprocess.run([find_tool("ffprobe"), "-v", "error", "-count_frames", "-select_streams", "v", "-show_entries",
                     "stream=nb_read_frames", "-of", "csv=p=0", o_s], capture_output=True, text=True).stdout.strip()
assert int(nf) == 42 * 30, nf          # жодного зайвого/втраченого кадру на стиках
o_f = os.path.join(tmp, "full.mp4")
export_one(pr_l, {prof.id: prof}, probe(long_), o_f, smart=False)
for t in (5.0, 11.0, 20.0, 31.0, 39.0):
    d = np.abs(frame(o_s, t) - frame(o_f, t)).mean()
    assert d < 2.0, ("smart vs full frame mismatch", t, d)
print("[OK] export_one:", label, f"duration {oi.duration:.2f}")

# 4. Пачка паралельно (2 потоки), унікальні імена, прогрес до 1.0
files = [main, long_, main]
jobs = plan_jobs(files, {}, [prof], {prof.id: prof}, tmp)
assert len({j[1] for j in jobs}) == 3
prog = []
states = {}
run_batch(jobs, {prof.id: prof}, lambda v, m: prog.append(v), threading.Event(), workers=2,
          item_cb=lambda i, v, st: states.__setitem__(i, st))
assert all(states[i].startswith("done") for i in range(3)), states
for _, out, pj, inf in jobs:
    exp = inf.duration + sum(p.duration for p in pj.placements if p.mode == PAUSE)
    assert abs(probe(out).duration - exp) < 0.35, (out, probe(out).duration, exp)
assert max(prog) > 0.99
print("[OK] Parallel batch:", [os.path.basename(j[1]) for j in jobs])
# 5. Кадри для прев'ю: той самий ключ FFmpeg, обрізані поля, правильна кількість
import time
from core.keycache import build_keyed_clip
t0 = time.perf_counter()
clip = build_keyed_clip(ban, True, "#00FF00", 34, 0)
dt = time.perf_counter() - t0
assert clip is not None and len(clip.frames) == 90, None if clip is None else len(clip.frames)
fr0 = clip.frames[0]
assert fr0.shape[1] < clip.full_w and fr0.shape[0] < clip.full_h          # поля обрізано
a = fr0[..., 3]
red = (fr0[..., 0] > 200) & (fr0[..., 1] < 60)
assert a[red].min() > 240, "червоний вміст має бути непрозорим"
green = (fr0[..., 1] > 200) & (fr0[..., 0] < 60)
assert (a[green] > 20).mean() < 0.005, "зелений фон має бути прозорим"
print(f"[OK] Keyed preview clip: {len(clip.frames)} frames {fr0.shape[1]}x{fr0.shape[0]} "
      f"(full {clip.full_w}x{clip.full_h}), {clip.nbytes() / 1e6:.1f} MB, {dt:.2f}s")
# 6. Шаблон назви та «Чернетка 720p»
from core.batch import render_name
assert render_name("{video}_{profile}", "/x/clip one.mp4", ["TT", "FB"], 0) == "clip one_TT+FB"
assert render_name("{profile}", "/x/a.mp4", [], 2) == "banners"
assert render_name("{video}-{n}", "/x/a.mp4", ["P"], 4) == "a-5"
o_dr = os.path.join(tmp, "draft.mp4")
lab = export_one(pr, {prof.id: prof}, info, o_dr, draft=True)
di = probe(o_dr)
assert (di.width, di.height) == (360, 640), (di.width, di.height)   # джерело вже менше 720 — без збільшення
pr_big = Project(video_path=long_, placements=pr_l.placements)
print("[OK] Name template & draft preset:", lab)
# 7. Приглушення під Overlay-плашкою зі звуком і гучність −14 LUFS
ban_a = os.path.join(tmp, "ban_audio.mp4")
sh("-f", "lavfi", "-i", "color=c=0x00FF00:s=360x640:r=30:d=3", "-f", "lavfi", "-i", "sine=f=1000:duration=3",
   "-vf", "drawbox=x=80:y=220:w=200:h=120:color=red:t=fill", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", ban_a)
pa = BannerProfile(name="A", path=ban_a, scale=0.5)
pr_a = Project(video_path=main, placements=[Placement(profile_id=pa.id, mode=OVERLAY, start=4, duration=3, audio=True)])
o_a = os.path.join(tmp, "duck.mp4")
export_one(pr_a, {pa.id: pa}, info, o_a, smart=False)
def band(path, ss, f0):
    raw = subprocess.run([FF, "-v", "error", "-ss", str(ss), "-t", "1", "-i", path, "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                         capture_output=True).stdout
    x = np.frombuffer(raw, np.int16).astype(float)
    sp = np.abs(np.fft.rfft(x)); fr = np.fft.rfftfreq(len(x), 1 / 8000)
    return sp[(fr > f0 - 15) & (fr < f0 + 15)].max()
ratio_db = 20 * np.log10(band(o_a, 5.0, 440) / band(o_a, 1.0, 440))
assert -15 < ratio_db < -9, ratio_db
print(f"[OK] Ducking under overlay banner audio: {ratio_db:.1f} dB")
o_l = os.path.join(tmp, "loud.mp4")
export_one(pr_a, {pa.id: pa}, info, o_l, smart=False, loudness=True)
r = subprocess.run([FF, "-nostats", "-i", o_l, "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True).stderr
import re as _re
lufs = float(_re.findall(r"I:\s+(-?[\d.]+) LUFS", r)[-1])
assert -15.5 < lufs < -12.5, lufs
print(f"[OK] Loudness normalised: {lufs:.1f} LUFS")
o_ls = os.path.join(tmp, "loud_smart.mp4")
lab_ls = export_one(Project(video_path=long_, placements=pr_l.placements), {prof.id: prof}, probe(long_), o_ls, loudness=True)
r = subprocess.run([FF, "-nostats", "-i", o_ls, "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True).stderr
lufs2 = float(_re.findall(r"I:\s+(-?[\d.]+) LUFS", r)[-1])
assert -15.5 < lufs2 < -12.5 and abs(probe(o_ls).duration - 42.0) < 0.35, (lufs2, lab_ls)
print(f"[OK] Loudness with Smart Copy: {lufs2:.1f} LUFS ({lab_ls})")
# 8. Перевірка перед експортом і склейки
from core.checks import check_project
from core.probe import find_scene_cuts
low = BannerProfile(name="Низ", path=ban, scale=0.9, cy=1.05)
w = check_project(Project(video_path=main, placements=[Placement(profile_id=low.id, mode=OVERLAY, start=2, duration=2)]),
                  {low.id: low}, info)
assert any("знизу" in x for x in w) and any("край" in x for x in w), w
assert not check_project(pr, {prof.id: prof}, info), check_project(pr, {prof.id: prof}, info)
cuts_v = os.path.join(tmp, "cuts.mp4")
sh("-f", "lavfi", "-i", "color=red:s=360x640:d=3:r=30", "-f", "lavfi", "-i", "color=blue:s=360x640:d=4:r=30",
   "-filter_complex", "[0][1]concat=n=2:v=1:a=0", "-pix_fmt", "yuv420p", cuts_v)
assert find_scene_cuts(cuts_v) == [3.0], find_scene_cuts(cuts_v)
print("[OK] Pre-export checks & scene cuts:", len(w), "warnings")
print("\nALL PIPELINE TESTS PASSED")
