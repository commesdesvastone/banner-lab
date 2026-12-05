"""Регресія якості експорту проти записаних еталонів (tests/baselines/).

    python tests/test_export_regress.py            # порівняти з еталонами
    python tests/test_export_regress.py --update   # перезаписати еталони (лише свідомо, після перевірки очима!)

Вхідні ролики генеруються FFmpeg (lavfi) детерміновано, тому в репозиторії лежать лише «відбитки»
результату (~100 КБ), а не самі відео. Відбиток сценарію:
  * тривалість, розмір, кількість кадрів (точно);
  * мініатюри 54x96 у ключових моментах (до/під час/після паузи й оверлею, анімація, затемнення);
  * обвідна гучності 10 мс (біп щосекунди) → зсув звуку відносно еталона;
  * інтегральна гучність LUFS (ebur128).
Допуски покривають різницю кодерів (libx264 / NVENC / QSV) і версій FFmpeg, але ловлять
зміщену/зниклу плашку, зайві/втрачені кадри, розсинхрон > 20 мс і зміну гучності > 1 LU.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("APPDATA", tempfile.mkdtemp(prefix="bl_regress_app_"))

from core.exporter import export_one
from core.models import OVERLAY, PAUSE, BannerProfile, Placement, Project
from core.probe import find_tool, probe

BASE_DIR = ROOT / "tests" / "baselines"
META = BASE_DIR / "export_regress.json"
THUMBS = BASE_DIR / "export_regress.npz"
FF, FP = find_tool("ffmpeg"), find_tool("ffprobe")
TW, TH = 54, 96
ENV_SR, ENV_WIN = 8000, 80          # 10 мс

# Допуски
TOL_THUMB_MEAN = 3.0     # середня різниця пікселя (0..255) на мініатюрі (шум кодерів ≈ 0.5)
TOL_THUMB_CELL = 9.0     # найгірша клітинка 6x6 (шум кодерів ≤ 4) — ловить зсув/зникнення плашки
GRID = 6
TOL_DURATION = 0.05      # с
TOL_LAG_MS = 20.0
TOL_LUFS = 1.0
MIN_ENV_CORR = 0.90
MIN_SEG_CORR = 0.80     # у коротких відрізках AAC різних версій FFmpeg дає ~0.9


def _sh(*a: str) -> None:
    subprocess.run([FF, "-v", "error", "-y", *a], check=True)


def make_sources(d: Path) -> tuple[str, str]:
    main = d / "main.mp4"
    ban = d / "ban.mp4"
    # 22 с: Smart Copy застосовний (> 20 с, H.264, GOP 1 с); біп щосекунди — для перевірки синхрону
    _sh("-f", "lavfi", "-i", "testsrc2=size=540x960:rate=30:duration=22",
        "-f", "lavfi", "-i", "sine=f=660:beep_factor=6:duration=22:sample_rate=48000",
        "-c:v", "libx264", "-preset", "ultrafast", "-g", "30", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "160k", "-shortest", str(main))
    # плашка 4 с: зелений фон, червоний блок і білий квадрат, що рухається (анімація всередині плашки)
    _sh("-f", "lavfi", "-i", "color=c=0x00FF00:s=540x960:r=30:d=4",
        "-f", "lavfi", "-i", "sine=f=1200:duration=4:sample_rate=48000",
        "-vf", "drawbox=x=90:y=330:w=360:h=220:color=red:t=fill,"
               "drawbox=x='100+mod(t*80,250)':y=380:w=60:h=60:color=white:t=fill",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(ban))
    return str(main), str(ban)


def make_project(main: str, ban: str) -> tuple[Project, dict]:
    prof = BannerProfile(name="Regress", path=ban, scale=0.6, cx=0.5, cy=0.42, anim_type="slide_up",
                         anim_dur=0.3, fade_out=0.2)
    pls = [
        Placement(profile_id=prof.id, mode=PAUSE, start=4.0, duration=2.5, bg_dim=40, bg_zoom=True),
        Placement(profile_id=prof.id, mode=OVERLAY, start=12.0, duration=3.0, cx=0.35, cy=0.7, scale=0.45,
                  anim_type="pop", bg_dim=50, bg_dim_fade=0.25, audio=True),
    ]
    return Project(video_path=main, placements=pls), {prof.id: prof}


# Моменти ВИХІДНОГО відео (пауза 2.5 с зсуває все після 4 с)
SAMPLE_T = [1.0, 4.1, 5.2, 6.4, 8.0, 14.6, 15.5, 16.8, 23.5]
SCENARIOS = {
    "full_x264": dict(smart=False, encoder="libx264"),
    "smart_copy": dict(smart=True),
    "draft_720": dict(smart=False, encoder="libx264", draft=True),
    "loudness": dict(smart=False, encoder="libx264", loudness=True),
}


def thumb(path: str, t: float) -> np.ndarray:
    raw = subprocess.run([FF, "-v", "error", "-ss", f"{t:.3f}", "-i", path, "-frames:v", "1",
                          "-vf", f"scale={TW}:{TH}:flags=area", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(TH, TW, 3)


def envelope(path: str) -> np.ndarray:
    raw = subprocess.run([FF, "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(ENV_SR),
                          "-f", "s16le", "-"], capture_output=True, check=True).stdout
    x = np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0
    n = len(x) // ENV_WIN
    return np.sqrt((x[: n * ENV_WIN].reshape(n, ENV_WIN) ** 2).mean(axis=1)).astype(np.float32)


def lufs(path: str) -> float:
    err = subprocess.run([FF, "-hide_banner", "-nostats", "-i", path, "-vn", "-af", "ebur128", "-f", "null", "-"],
                         capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
    m = re.findall(r"I:\s*(-?[\d.]+) LUFS", err)
    return float(m[-1]) if m else float("nan")


def frame_count(path: str) -> int:
    out = subprocess.run([FP, "-v", "error", "-count_frames", "-select_streams", "v", "-show_entries",
                          "stream=nb_read_frames", "-of", "csv=p=0", path], capture_output=True, text=True).stdout
    return int(out.strip() or 0)


def fingerprint(path: str) -> tuple[dict, dict]:
    info = probe(path)
    meta = {"duration": round(info.duration, 3), "width": info.width, "height": info.height,
            "fps": round(info.fps, 3), "frames": frame_count(path), "lufs": round(lufs(path), 2),
            "size_kb": os.path.getsize(path) // 1024}
    arrays = {f"t{t}": thumb(path, t) for t in SAMPLE_T if t < info.duration - 0.05}
    arrays["env"] = envelope(path)
    return meta, arrays


def best_lag_ms(a: np.ndarray, b: np.ndarray, max_ms: float = 300.0) -> tuple[float, float]:
    n = min(len(a), len(b))
    a, b = a[:n] - a[:n].mean(), b[:n] - b[:n].mean()
    k = int(max_ms / (1000 * ENV_WIN / ENV_SR))
    best, lag = -2.0, 0
    for s in range(-k, k + 1):
        x, y = (a[s:], b[: n - s]) if s >= 0 else (a[: n + s], b[-s:])
        den = float(np.linalg.norm(x) * np.linalg.norm(y)) or 1.0
        c = float(np.dot(x, y)) / den
        if c > best:
            best, lag = c, s
    return lag * 1000 * ENV_WIN / ENV_SR, best


def cell_max(diff: np.ndarray) -> float:
    h, w = diff.shape[:2]
    return max(float(diff[i * h // GRID:(i + 1) * h // GRID, j * w // GRID:(j + 1) * w // GRID].mean())
               for i in range(GRID) for j in range(GRID))


def compare(name: str, meta: dict, arrs: dict, ref: dict, ref_arrs: dict) -> list[str]:
    errs = []
    for k in ("width", "height", "frames"):
        if meta[k] != ref[k]:
            errs.append(f"{k}: {meta[k]} ≠ еталон {ref[k]}")
    if abs(meta["duration"] - ref["duration"]) > TOL_DURATION:
        errs.append(f"тривалість {meta['duration']} ≠ еталон {ref['duration']}")
    if abs(meta["lufs"] - ref["lufs"]) > TOL_LUFS:
        errs.append(f"гучність {meta['lufs']} LUFS ≠ еталон {ref['lufs']}")
    for key, ra in ref_arrs.items():
        if key == "env":
            continue
        if key not in arrs:
            errs.append(f"немає кадру {key}")
            continue
        d = np.abs(arrs[key].astype(np.int16) - ra.astype(np.int16)).astype(np.float32)
        mean, cell = float(d.mean()), cell_max(d)
        if os.environ.get("BL_REGRESS_DEBUG"):
            print(f"      {key}: mean {mean:.2f} cell {cell:.2f}")
        if mean > TOL_THUMB_MEAN or cell > TOL_THUMB_CELL:
            errs.append(f"кадр {key[1:]} с: різниця {mean:.1f} (клітинка {cell:.1f})")
    lag, corr = best_lag_ms(arrs["env"], ref_arrs["env"])
    if abs(lag) > TOL_LAG_MS or corr < MIN_ENV_CORR:
        errs.append(f"звук: зсув {lag:+.0f} мс, кореляція {corr:.3f}")
    # локальний розсинхрон (напр. пауза почалась пізніше): зсув у кожному 3-секундному відрізку
    seg = int(3.0 * ENV_SR / ENV_WIN)
    env, ref_env = arrs["env"], ref_arrs["env"]
    for i in range(0, min(len(env), len(ref_env)) - seg + 1, seg):
        a, b = env[i:i + seg], ref_env[i:i + seg]
        if float(b.std()) < 1e-3:
            continue                                  # тиша — нема з чим порівнювати
        sl, sc = best_lag_ms(a, b, max_ms=250.0)
        if abs(sl) > TOL_LAG_MS or sc < MIN_SEG_CORR:
            errs.append(f"звук {i * ENV_WIN / ENV_SR:.0f}–{(i + seg) * ENV_WIN / ENV_SR:.0f} с: "
                        f"зсув {sl:+.0f} мс, кореляція {sc:.3f}")
    ds = (meta["size_kb"] - ref["size_kb"]) / max(1, ref["size_kb"]) * 100
    print(f"   {name}: розмір {meta['size_kb']} КБ ({ds:+.0f}%), LUFS {meta['lufs']}, звук {lag:+.0f} мс / {corr:.3f}")
    return errs


def run(update: bool = False) -> int:
    work = Path(tempfile.mkdtemp(prefix="bl_regress_"))
    main, ban = make_sources(work)
    project, profiles = make_project(main, ban)
    src = probe(main)
    results: dict[str, tuple[dict, dict]] = {}
    for name, kw in SCENARIOS.items():
        out = str(work / f"{name}.mp4")
        t0 = time.perf_counter()
        label = export_one(project, profiles, src, out, **kw)
        dt = time.perf_counter() - t0
        meta, arrs = fingerprint(out)
        meta["label"] = label
        print(f"[..] {name}: {label}, {dt:.1f} с")
        results[name] = (meta, arrs)

    if update:
        BASE_DIR.mkdir(parents=True, exist_ok=True)
        META.write_text(json.dumps({n: m for n, (m, _) in results.items()}, ensure_ascii=False, indent=1),
                        encoding="utf-8")
        np.savez_compressed(THUMBS, **{f"{n}|{k}": v for n, (_, a) in results.items() for k, v in a.items()})
        print(f"[OK] Еталони записано: {META.relative_to(ROOT)}, {THUMBS.relative_to(ROOT)}")
        return 0

    if not META.exists() or not THUMBS.exists():
        print("[FAIL] Немає еталонів. Запиши їх: python tests/test_export_regress.py --update")
        return 1
    ref = json.loads(META.read_text(encoding="utf-8"))
    with np.load(THUMBS) as z:
        ref_arrs: dict[str, dict] = {}
        for key in z.files:
            n, k = key.split("|", 1)
            ref_arrs.setdefault(n, {})[k] = z[key]
    failed = 0
    for name, (meta, arrs) in results.items():
        if name not in ref:
            print(f"[FAIL] {name}: немає в еталоні (--update?)")
            failed += 1
            continue
        errs = compare(name, meta, arrs, ref[name], ref_arrs[name])
        if errs:
            failed += 1
            print(f"[FAIL] {name}:\n     " + "\n     ".join(errs))
        else:
            print(f"[OK] {name} відповідає еталону")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(run(update="--update" in sys.argv))
