"""Стійкість core: кеш медіа, паузи мовлення, атомарний експорт, пошкоджений файл у пачці, відкат на процесор.
Запуск: python tests/test_core_robust.py
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="bl_robust_")
from core import exporter as X
from core import mediacache as MC
from core.batch import is_analyzed, plan_jobs, prefetch, run_batch
from core.models import OVERLAY, PAUSE, BannerProfile, Placement, Project
from core.probe import find_speech_pauses, find_tool, parse_silences, probe
from core.store import Library

T = tempfile.mkdtemp(prefix="bl_robust_media_")
FF = find_tool("ffmpeg")
sh = lambda *a: subprocess.run([FF, "-v", "error", "-y", *a], check=True)
p = lambda n: os.path.join(T, n)

# 1. Паузи мовлення: від'ємний початок і тиша без кінця не зсувають пари
log = ("[silencedetect] silence_start: -0.0213\n[silencedetect] silence_end: 1.0 | silence_duration: 1.02\n"
       "silence_start: 4.0\nsilence_end: 5.0 | silence_duration: 1\nsilence_start: 9.0\n")
assert parse_silences(log) == [0.5, 4.5], parse_silences(log)
print("[OK] parse_silences")

# 2. Кеш: один запуск на одночасні запити, помилки не кешуються, змінений файл — заново, переживає перезапуск
f = p("x.bin"); Path(f).write_bytes(b"1")
calls = []
def slow():
    calls.append(1); time.sleep(0.2); return [1, 2]
res = []
ths = [threading.Thread(target=lambda: res.append(MC.cached("t", f, slow))) for _ in range(6)]
[t.start() for t in ths]; [t.join() for t in ths]
assert len(calls) == 1 and res == [[1, 2]] * 6, (len(calls), res)
for _ in range(2):
    try:
        MC.cached("bad", f, lambda: 1 / 0); raise SystemExit("помилка мала вийти назовні")
    except ZeroDivisionError:
        pass
assert not MC.is_cached("bad", f)
MC.flush()
MC._data, MC._loaded_from = {}, None                 # «перезапуск програми»
assert MC.cached("t", f, slow) == [1, 2] and len(calls) == 1
Path(f).write_bytes(b"22"); MC.cached("t", f, slow); assert len(calls) == 2
MC._file().write_text("{зіпсовано", encoding="utf-8"); MC._data, MC._loaded_from = {}, None
MC.cached("t", f, slow); assert len(calls) == 3
print("[OK] mediacache")

# 3. Сховище: другий пошкоджений library.json не валить запуск (на Windows rename() поверх .broken падав)
lib = Path(T) / "library.json"
for _ in range(2):
    lib.write_text("{", encoding="utf-8"); assert Library(lib).profiles == {}
# проєкт зберігається атомарно: збій запису лишає попередню версію
prj = p("a.bsproj"); Project("v1").save(prj)
class Boom(Project):
    def to_json(self): raise OSError("диск заповнено")
try: Boom("v2").save(prj)
except OSError: pass
assert Project.load(prj).video_path == "v1" and not os.path.exists(prj + ".tmp")
print("[OK] сховище й проєкт")

main, ban = p("main.mp4"), p("ban.mp4")
sh("-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=20", "-f", "lavfi", "-i",
   "sine=f=440:d=20,volume='if(lt(mod(t,4),1),0,1)':eval=frame", "-c:v", "libx264", "-preset", "ultrafast",
   "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", main)
sh("-f", "lavfi", "-i", "color=c=0x00FF00:s=360x640:r=30:d=2", "-f", "lavfi", "-i", "sine=f=900:d=2", "-vf",
   "drawbox=x=80:y=220:w=200:h=120:color=red:t=fill", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", ban)
prof = BannerProfile(name="B", path=ban, scale=0.7)
info = probe(main)

prefetch([main], [main]); assert is_analyzed(main, True)
pts = find_speech_pauses(main); assert len(pts) == 5 and all(abs(t % 4 - 0.5) < 0.1 for t in pts), pts
print("[OK] prefetch", pts)

# 4. Скасування: старий файл цілий, обірваних .part немає
out = p("out.mp4"); Path(out).write_bytes(b"OLD")
pr = Project(main, [Placement(prof.id, PAUSE, 3, 2), Placement(prof.id, OVERLAY, 8, 2)])
for same in (main, ban):                    # результат поверх вхідних файлів — відмова, файли цілі
    size = os.path.getsize(same)
    try: X.export_one(pr, {prof.id: prof}, info, same); raise SystemExit("мала бути відмова")
    except ValueError: assert os.path.getsize(same) == size
ev = threading.Event(); ev.set()
try: X.export_one(pr, {prof.id: prof}, info, out, cancel_event=ev); raise SystemExit("мало скасуватись")
except RuntimeError as e: assert "скасовано" in str(e)
assert Path(out).read_bytes() == b"OLD" and not list(Path(T).glob("*.part.mp4"))
print("[OK] скасування не псує файл")

# 5. GPU-кодер відмовив — експорт завершується на процесорі
real = X.active_encoder
X.active_encoder = lambda: ("h264_nvenc", "GPU · зламаний", ["-c:v", "h264_nvenc", "-preset", "нема"])
try: label = X.export_one(pr, {prof.id: prof}, info, out)
finally: X.active_encoder = real
assert "libx264" in label and abs(probe(out).duration - 22) < 0.3, (label, probe(out).duration)
assert not list(Path(T).glob("*.part.mp4"))
print("[OK] відкат на процесор:", label)

# 6. Відео й звук — два графи; у графі відео немає звукових фільтрів
plan = X.build_plan(pr, {prof.id: prof}, info, p("z.mp4"), loudness=True)
v, a = Path(plan.script_path).read_text("utf-8"), Path(plan.audio_script).read_text("utf-8")
assert "loudnorm" in a and "amix" in a and "overlay=" in v and "loudnorm" not in v and ":a]" not in v and ":v]" not in a
os.remove(plan.script_path); os.remove(plan.audio_script)
# звук, який не можна просто скопіювати в MP4 (PCM), перекодовується; AAC — копіюється
pcm = p("pcm.mov"); sh("-i", main, "-t", "3", "-c:v", "copy", "-c:a", "pcm_s16le", pcm)
o1, o2 = p("pcm_out.mp4"), p("aac_out.mp4")
X.export_one(Project(pcm), {}, probe(pcm), o1); X.export_one(Project(main), {}, info, o2)
assert probe(pcm).audio_codec == "pcm_s16le" and probe(o1).audio_codec == "aac" and probe(o2).audio_codec == "aac"
print("[OK] графи й кодек звуку")
# NVENC — декодер NVIDIA лише для форматів, які він точно вміє; решта й інші кодери — auto
nv = ["-c:v", "h264_nvenc"]
assert info.video_codec == "h264"
assert [X._hwaccel_for(nv, c) for c in ("h264", "hevc", "av1", "vp9", "")] == ["cuda", "cuda", "auto", "auto", "auto"]
assert X._hwaccel_for(["-c:v", "libx264"], "h264") == "auto"
print("[OK] вибір декодера")

# 7. Один пошкоджений файл не зриває пачку
bad = p("bad.mp4"); Path(bad).write_bytes(b"not a video")
jobs = plan_jobs([bad, main], {}, [prof], {prof.id: prof}, T, name_template="{video}_{n}", numbers=[4, 6])
assert [os.path.basename(j[1]) for j in jobs] == ["bad_5.mp4", "main_7.mp4"], jobs
st = {}
try: run_batch(jobs, {prof.id: prof}, lambda v, m: None, threading.Event(), item_cb=lambda i, v, s: st.__setitem__(i, s))
except RuntimeError as e: assert "1 з 2" in str(e), e
assert st[0].startswith("error") and st[1].startswith("done"), st
print("[OK] пошкоджений файл — лише його рядок")
MC.flush(); assert json.loads(MC._file().read_text("utf-8"))["items"]
print("\nALL CORE ROBUSTNESS TESTS PASSED")
