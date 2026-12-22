"""Замір швидкості прев'ю на довгому відео (без вікна).

    python tools/bench_preview.py --minutes 30          # згенерує тестове відео 1080x1920
    python tools/bench_preview.py --video D:\\clip.mp4 --banner D:\\banner.mp4

Що міряє (кожен крок — те, що програма робить при відкритті відео / плашки):
  probe, смуга кадрів таймлайна (make_strip), проксі для прев'ю (make_proxy main),
  пошук пауз мовлення, кадри плашки: холодний FFmpeg vs дисковий кеш vs пам'ять,
  час видачі одного кадру плашки (index_at + копія) — бюджет 33 мс на кадр при 30 fps.
Результат — таблиця в консоль і в logs/bench_preview.txt.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
if sys.stdout is not None and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")      # консоль cp1251 не має деяких символів


def _ff() -> str:
    from core.probe import find_tool
    return find_tool("ffmpeg")


def make_long_video(path: Path, minutes: float) -> None:
    """Важке для декодера, але швидке для кодування тестове відео 1080x1920 30 fps з AAC-звуком."""
    dur = max(1.0, minutes * 60)
    subprocess.run([_ff(), "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s=1080x1920:r=30:d={dur}",
                    "-f", "lavfi", "-i", f"sine=f=440:d={dur}", "-c:v", "libx264", "-preset", "ultrafast",
                    "-g", "60", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)], check=True)


def make_banner(path: Path, seconds: float = 6.0) -> None:
    subprocess.run([_ff(), "-y", "-v", "error", "-f", "lavfi",
                    "-i", f"color=c=0x00FF00:s=1080x1920:r=30:d={seconds}",
                    "-vf", "drawbox=x=140:y=600:w=800:h=500:color=red@1:t=fill,"
                           "drawbox=x='140+mod(t*120,300)':y=1200:w=200:h=200:color=white@1:t=fill",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(path)], check=True)


def timed(fn, *a, **k):
    t0 = time.perf_counter()
    r = fn(*a, **k)
    return time.perf_counter() - t0, r


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--video", help="основне відео (інакше згенерувати)")
    ap.add_argument("--banner", help="плашка з зеленим фоном (інакше згенерувати)")
    ap.add_argument("--minutes", type=float, default=10.0, help="тривалість згенерованого відео")
    ap.add_argument("--skip-proxy", action="store_true", help="не міряти створення проксі (довго)")
    args = ap.parse_args()

    work = Path(tempfile.mkdtemp(prefix="bl_bench_"))
    os.environ["APPDATA"] = str(work / "appdata")      # окремі кеші: заміри «з нуля»
    from core import keycache, thumbs, proxy
    from core.probe import probe, find_speech_pauses

    rows: list[tuple[str, str]] = []
    try:
        video = Path(args.video) if args.video else work / "long.mp4"
        if not args.video:
            dt, _ = timed(make_long_video, video, args.minutes)
            rows.append((f"генерація тестового відео {args.minutes:g} хв", f"{dt:.1f} с"))
        banner = Path(args.banner) if args.banner else work / "banner.mp4"
        if not args.banner:
            make_banner(banner)

        dt, info = timed(probe, str(video))
        rows.append(("відео", f"{info.width}x{info.height} {info.fps:.2f} fps, {info.duration / 60:.1f} хв, "
                              f"{video.stat().st_size / 1e6:.0f} МБ"))
        rows.append(("probe", f"{dt * 1000:.0f} мс"))
        dt, strip = timed(thumbs.make_strip, str(video))
        rows.append(("смуга кадрів таймлайна (make_strip)", f"{dt:.2f} с" + ("" if strip else " — НЕ ВДАЛОСЯ")))
        dt, _ = timed(thumbs.make_strip, str(video))
        rows.append(("  повторно (кеш PNG)", f"{dt * 1000:.0f} мс"))
        dt, pauses = timed(find_speech_pauses, str(video))
        rows.append(("пошук пауз мовлення", f"{dt:.2f} с ({len(pauses)} пауз)"))
        if not args.skip_proxy:
            dt, _ = timed(proxy.make_proxy, str(video), "main", True)
            rows.append(("проксі прев'ю 720p (make_proxy)", f"{dt:.1f} с ({dt / max(1, info.duration) * 60:.1f} с на хв відео)"))

        kargs = (str(banner), True, "#00FF00", 40, 30)
        keycache_dir = Path(os.environ["APPDATA"]) / "BannerStudio" / "keycache"
        dt_cold, clip = timed(keycache.get_keyed_clip, *kargs)
        if clip is None:
            rows.append(("кадри плашки", "НЕ ВДАЛОСЯ"))
        else:
            rows.append(("кадри плашки: FFmpeg (холодний старт)",
                         f"{dt_cold * 1000:.0f} мс · {len(clip.frames)} кадрів · {clip.nbytes() / 1e6:.0f} МБ"))
            dt_warm, clip2 = timed(keycache.get_keyed_clip, *kargs)
            rows.append(("кадри плашки: дисковий кеш (mmap)",
                         f"{dt_warm * 1000:.1f} мс (у {dt_cold / max(dt_warm, 1e-6):.0f}× швидше)"))
            import numpy as np
            assert clip2 is not None and np.array_equal(np.asarray(clip.frames), np.asarray(clip2.frames)), \
                "кеш має віддавати ті самі кадри"
            n = len(clip2.frames)
            t0 = time.perf_counter()
            for i in range(n * 3):
                fr = clip2.frames[clip2.index_at(i / 30.0)]
                np.ascontiguousarray(fr).copy()
            per = (time.perf_counter() - t0) / (n * 3) * 1000
            rows.append(("видача одного кадру плашки", f"{per:.2f} мс (бюджет 33 мс при 30 fps)"))
            size = sum(f.stat().st_size for f in keycache_dir.glob("*.npy"))
            rows.append(("розмір дискового кешу", f"{size / 1e6:.0f} МБ (стеля {keycache.DISK_CACHE_BYTES / 1e9:.0f} ГБ)"))
    finally:
        shutil.rmtree(work, ignore_errors=True)

    w = max(len(a) for a, _ in rows)
    text = "\n".join(f"{a.ljust(w)}  {b}" for a, b in rows)
    print(text)
    out = ROOT / "logs" / "bench_preview.txt"
    try:
        out.parent.mkdir(exist_ok=True)
        out.write_text(time.strftime("%Y-%m-%d %H:%M:%S\n") + text + "\n", encoding="utf-8")
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
