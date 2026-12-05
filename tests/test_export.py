import os
import subprocess
import sys
import tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.models import OVERLAY, PAUSE, BannerProfile, Placement, Project
from core.probe import probe
from core.exporter import build_plan, run_export

tmp = tempfile.mkdtemp()
main = os.path.join(tmp, "main.mp4"); ban = os.path.join(tmp, "banner.mp4"); out = os.path.join(tmp, "out.mp4")
sh = lambda *a: subprocess.run(a, check=True, capture_output=True)
# основне відео 10с: testsrc з таймером + тон 440Гц
sh("ffmpeg","-y","-f","lavfi","-i","testsrc2=size=640x360:rate=30:duration=10","-f","lavfi","-i","sine=f=440:duration=10",
   "-c:v","libx264","-pix_fmt","yuv420p","-c:a","aac","-shortest",main)
# банер 3с: зелений фон (#00FF00), червоний прямокутник + біле коло, тон 1000Гц
sh("ffmpeg","-y","-f","lavfi","-i","color=c=0x00FF00:s=320x180:r=30:d=3","-f","lavfi","-i","sine=f=1000:duration=3",
   "-vf","drawbox=x=60:y=40:w=200:h=100:color=red:t=fill,drawbox=x=100:y=70:w=40:h=40:color=white:t=fill",
   "-c:v","libx264","-pix_fmt","yuv420p","-c:a","aac","-shortest",ban)

prof = BannerProfile(name="B1", path=ban, scale=0.4, cx=0.7, cy=0.3, intensity=34)
proj = Project(video_path=main, placements=[
    Placement(profile_id=prof.id, mode=PAUSE, start=4.0, duration=5.0),           # довше за банер: обріжеться до 3 с (без зациклення)
    Placement(profile_id=prof.id, mode=OVERLAY, start=1.0, duration=2.0, fade_in=0.3, fade_out=0.3),
    Placement(profile_id=prof.id, mode=OVERLAY, start=8.0, duration=1.5, rotation=15),
])
info = probe(main)
plan = build_plan(proj, {prof.id: prof}, info, out)
prog = []
run_export(plan, prog.append)
o = probe(out)
print("expected total", plan.total_duration, "actual", o.duration, "size", o.width, o.height, "fps", round(o.fps,2), "audio", o.has_audio)
assert abs(o.duration - 13.0) < 0.15, o.duration     # 10 с + пауза 3 с (довжина кліпу плашки)
assert "-stream_loop" not in plan.args
assert (o.width, o.height) == (640, 360) and abs(o.fps - 30) < .01 and o.has_audio and prog[-1] == 1.0

import numpy as np
def frame(t):
    r = subprocess.run(["ffmpeg","-v","error","-ss",str(t),"-i",out,"-frames:v","1","-f","rawvideo","-pix_fmt","rgb24","-"],capture_output=True)
    return np.frombuffer(r.stdout, np.uint8).reshape(360,640,3)

# область банера (scale .4 -> 256x144, центр (448,108)); червоний прямокутник усередині
rx0, rx1, ry0, ry1 = 368, 528, 68, 148
bx0, bx1, by0, by1 = 320, 576, 36, 180
def rect_is_red(f):
    c = f[ry0+5:ry1-5, rx0+5:rx1-5].reshape(-1,3).mean(0); return c[0] > 200 and c[1] < 60 and c[2] < 60
def bg_diff(f, ref):
    m = np.ones((360,640), bool); m[ry0-2:ry1+2, rx0-2:rx1+2] = False
    reg = np.zeros((360,640), bool); reg[by0+3:by1-3, bx0+3:bx1-3] = True
    sel = m & reg
    # прозорий фон банера => збігається з основним відео
    return np.abs(f.astype(int) - ref.astype(int))[sel].mean()
ref_before_pause = frame(3.9)           # основне відео без банера (out 3.9 = src 3.9)
f_pause = frame(4.5)                    # пауза: основне заморожене на src 4.0, банер зверху
ref_frozen = frame(3.97)                # останній кадр перед паузою
print("rect red @pause 4.5:", rect_is_red(f_pause), "@overlay 2.0:", rect_is_red(frame(2.0)), "@none 3.5:", rect_is_red(frame(3.5)), "@pause 6.5:", rect_is_red(frame(6.5)), "@after pause 7.5:", rect_is_red(frame(7.5)))
assert rect_is_red(f_pause) and rect_is_red(frame(2.0)) and rect_is_red(frame(6.5)) and not rect_is_red(frame(3.5))
assert not rect_is_red(frame(7.5))          # плашка закінчилась разом із кліпом, а не почалась знову
bd = bg_diff(f_pause, ref_frozen); print("bg diff (keyed area vs main video):", round(bd,2)); assert bd < 4
# краї: жодного яскраво-зеленого ореолу навколо прямокутника
ring = f_pause[ry0-6:ry1+6, rx0-6:rx1+6].astype(int)
greenish = ((ring[...,1] - np.maximum(ring[...,0], ring[...,2])) > 120).sum()
print("strong green halo px around banner content:", int(greenish)); assert greenish < 40
# основне відео заморожене у паузі: фон поза банером однаковий
mask = np.ones((360,640), bool); mask[:200,300:] = False   # поза банером (верх-право)
d = np.abs(frame(4.5).astype(int) - frame(6.5).astype(int))[mask].mean()
print("freeze diff between 4.5s and 6.5s outside banner:", round(d,3)); assert d < 3
d2 = np.abs(frame(3.0).astype(int) - frame(10.0).astype(int))[mask].mean(); print("control (moving) diff:", round(d2,2)); assert d2 > d
# звук: у паузі є тон 1000Гц (банер), не 440
def dom_freq(t0, dur=1.0):
    r = subprocess.run(["ffmpeg","-v","error","-ss",str(t0),"-t",str(dur),"-i",out,"-vn","-ac","1","-ar","16000","-f","s16le","-"],capture_output=True)
    a = np.frombuffer(r.stdout, np.int16).astype(float); sp = np.abs(np.fft.rfft(a*np.hanning(len(a))))
    return np.argmax(sp)*16000/len(a), np.sqrt((a**2).mean())
print("audio @4.5s (pause, banner 1000Hz):", dom_freq(4.5), " @2s (main 440):", dom_freq(2.0), " @8.5s:", dom_freq(8.0 ,0.3))
assert abs(dom_freq(4.5)[0]-1000)<30 and abs(dom_freq(2.0)[0]-440)<30
# після паузи основне відео продовжується з 4с: аудіо 440
assert abs(dom_freq(10.0)[0]-440)<30
print("ALL OK")
