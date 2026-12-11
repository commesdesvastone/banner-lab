"""Прев'ю = експорт для ключа: кадр плашки з core/keycache.py збігається з кадром готового MP4.

Альфу експорту відновлюємо з двох експортів — на чорному і на білому фоні:
  чорний: C·a,  білий: C·a + 255·(1−a)  →  a = 1 − (білий − чорний)/255.
Запуск: python tests/test_key_preview.py
"""
import os
import subprocess
import sys
import tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
from core.models import BannerProfile, Placement, Project, OVERLAY
from core.probe import probe, find_tool
from core.exporter import build_plan, export_one
from core.chroma import banner_key_chain, banner_width, banner_height
from core.keycache import build_keyed_clip, key_still

FF = find_tool("ffmpeg")
tmp = tempfile.mkdtemp(prefix="bl_keyprev_")
sh = lambda *a: subprocess.run([FF, "-v", "error", "-y", *a], check=True)
W, H = 360, 640

# Плашка 720x1280: зелений фон, червоний прямокутник, біла смуга і розмитий (м'який) край — найважче для ключа
ban = os.path.join(tmp, "ban.mp4")
sh("-f", "lavfi", "-i", "color=c=0x00FF00:s=720x1280:r=30:d=2", "-vf",
   "drawbox=x=150:y=420:w=420:h=300:color=0xD02020:t=fill,drawbox=x=250:y=520:w=220:h=60:color=white:t=fill,"
   "gblur=sigma=6", "-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p", ban)
bgs = {}
for name, col in (("black", "black"), ("white", "white")):
    bgs[name] = os.path.join(tmp, f"{name}.mp4")
    sh("-f", "lavfi", "-i", f"color=c={col}:s={W}x{H}:r=30:d=2", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
       "-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", bgs[name])

prof = BannerProfile(name="K", path=ban, scale=0.8, cx=0.5, cy=0.5, key_color="#00FF00", intensity=34, shadows=20)
bw = banner_width(W, prof.scale)
bh = banner_height(bw, 720, 1280)
assert bw <= 360, "тест порівнює без зменшення кадрів прев'ю"


def export_frame(bg: str) -> np.ndarray:
    pr = Project(video_path=bg, placements=[Placement(profile_id=prof.id, mode=OVERLAY, start=0.3, duration=1.4)])
    out = os.path.join(tmp, "out_" + os.path.basename(bg))
    export_one(pr, {prof.id: prof}, probe(bg), out, encoder="cpu")
    raw = subprocess.run([FF, "-v", "error", "-ss", "1.0", "-i", out, "-frames:v", "1",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(H, W, 3).astype(np.float64)


# 1. Експорт бере ланцюжок плашки зі спільної функції (рядок фільтра той самий)
pr0 = Project(video_path=bgs["black"], placements=[Placement(profile_id=prof.id, mode=OVERLAY, start=0.3, duration=1.4)])
plan = "\n".join(build_plan(pr0, {prof.id: prof}, probe(bgs["black"]), os.path.join(tmp, "x.mp4")).fc_lines)
tail = ",".join(banner_key_chain("1", bw, bh, None, True, prof.key_color, prof.intensity, prof.shadows)[1:2]
                + banner_key_chain("1", bw, bh, None, True, prof.key_color, prof.intensity, prof.shadows)[-2:])
assert f"scale={bw}:{bh}:flags=bicubic" in plan and tail.split(",", 1)[1] in plan, plan
print("[OK] Exporter uses chroma.banner_key_chain")

# 2. Кадр прев'ю (премультиплікований RGBA) проти кадру експорту на чорному і білому
clip = build_keyed_clip(ban, True, prof.key_color, prof.intensity, prof.shadows, key_w=bw)
assert clip is not None and (clip.full_w, clip.full_h) == (bw, bh), clip and (clip.full_w, clip.full_h)
fr = clip.frames[clip.index_at(0.7)].astype(np.float64)
h, w = fr.shape[:2]
x0 = int(round(prof.cx * W - clip.full_w / 2 + clip.off_x))
y0 = int(round(prof.cy * H - clip.full_h / 2 + clip.off_y))
eb, ew = export_frame(bgs["black"])[y0:y0 + h, x0:x0 + w], export_frame(bgs["white"])[y0:y0 + h, x0:x0 + w]
# Готовий MP4 — це yuv420p: колір (U/V) там у половинній роздільності, тож на різкому кольоровому переході
# RGB неминуче «пливе» на 1 піксель. Яскравість (Y) повна — по ній порівнюємо альфу й колір строго,
# а повний RGB — з запасом на підвибірку кольору.
Y = np.array([0.299, 0.587, 0.114])
a_prev = fr[..., 3] / 255.0
pb = fr[..., :3]                                   # над чорним: премультиплікований колір
pw = fr[..., :3] + 255.0 * (1.0 - a_prev)[..., None]
a_exp = np.clip(1.0 - ((ew - eb) @ Y) / 255.0, 0, 1)
d_alpha = np.abs(a_prev - a_exp).mean() * 255
d_black = np.abs(pb @ Y - eb @ Y).mean()
d_white = np.abs(pw @ Y - ew @ Y).mean()
d_rgb = max(np.abs(pb - eb).mean(), np.abs(pw - ew).mean())
print(f"    mean abs diff (з 255): alpha {d_alpha:.2f}, Y/black {d_black:.2f}, Y/white {d_white:.2f}, RGB {d_rgb:.2f}")
# Залишок різниці — від накладання в експорті у yuv420 (край на ~1 px жорсткіший) і стиснення H.264, не від ключа
assert d_alpha < 2.5 and d_black < 2.0 and d_white < 2.0, (d_alpha, d_black, d_white)
assert d_rgb < 3.5, d_rgb

# Строго: той самий граф експорту без кодування, накладання в yuv444 — ключ прев'ю = ключ експорту до рівня
fc = (";".join(plan.split("\n")).replace("eof_action=pass", "eof_action=pass:format=yuv444")
      .replace("format=yuv420p[vout]", "format=yuv444p[vout]"))
raw = subprocess.run([FF, "-v", "error", "-i", bgs["black"], "-i", ban, "-filter_complex", fc, "-map", "[vout]",
                      "-ss", "1.0", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                     capture_output=True, check=True).stdout
ideal = np.frombuffer(raw, np.uint8).reshape(H, W, 3).astype(np.float64)[y0:y0 + h, x0:x0 + w]
d_ideal = np.abs(pb @ Y - ideal @ Y).mean()
print(f"    same graph, yuv444 overlay, no encode: Y diff {d_ideal:.2f}")
assert d_ideal < 0.5, d_ideal
print("[OK] Preview keyed frame == exported frame (Y < 2/255, alpha < 2.5/255)")

# 3. Кадри прев'ю для великої плашки: ключ на ширині експорту, потім зменшення (геометрія та сама)
big = build_keyed_clip(ban, True, prof.key_color, prof.intensity, prof.shadows, key_w=720)
assert big is not None and big.full_w == 360 and big.full_h == 640, big and (big.full_w, big.full_h)
f0 = big.frames[0]
assert (f0[..., :3].max(axis=2) <= f0[..., 3]).all(), "кадри мають бути премультипліковані"
print("[OK] Large banner keyed at export width, then downscaled (premultiplied)")

# 4. Кадр «Перевірки ключа» = той самий ключ у 100% розміру експорту
st = key_still(ban, 0.7, True, prof.key_color, prof.intensity, prof.shadows, bw)
assert st is not None and st.shape == (bh, bw, 4)
sub = st[clip.off_y:clip.off_y + h, clip.off_x:clip.off_x + w].astype(np.float64)
assert np.abs(sub[..., 3] - fr[..., 3]).mean() < 1.0
print("[OK] Key check still matches preview frames")

# 5. Плашка довша за 10 с: готові кадри FFmpeg покривають її цілком (нижча частота), без numpy-ключа
lng = os.path.join(tmp, "long.mp4")
sh("-f", "lavfi", "-i", "color=c=0x00FF00:s=180x320:r=30:d=20", "-vf", "drawbox=x=40:y=100:w=100:h=80:color=red:t=fill",
   "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", lng)
lc = build_keyed_clip(lng, True, "#00FF00", 34, 0, key_w=180)
assert lc is not None and lc.duration >= 19.5 and lc.fps < 30, lc and (lc.duration, lc.fps)
print(f"[OK] 20 s banner fully covered by keyed frames ({lc.fps:.1f} fps)")
