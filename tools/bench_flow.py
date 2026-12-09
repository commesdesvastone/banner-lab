"""Замір основного сценарію «перетягнув відео → плашка → експорт» (без вікна на екрані).

    python tools/bench_flow.py                 # усе: старт, додавання 10 відео, експорт пачки
    python tools/bench_flow.py --only startup  # лише час до вікна

Що міряє:
  startup  — від запуску процесу Python до показаного головного вікна (5 запусків, медіана);
  add10    — set_video_queue(10 відео 1080x1920): скільки блокується інтерфейс, і коли всі мініатюри
             (а з автоплашкою — і плашки) готові;
  export   — експорт пачки з 10 відео з плашкою (паралельність — як у програмі за замовчуванням).
Тестові відео генеруються FFmpeg у тимчасову папку; %APPDATA% — тимчасовий (налаштування користувача не чіпаються).
Результат — у консоль і в logs/bench_flow.txt.
"""
from __future__ import annotations

import argparse
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_CHILD = r"""
import sys, time, os
sys.path.insert(0, {root!r})
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer
app = QApplication(sys.argv)
from ui.theme import QSS
app.setStyleSheet(QSS)
from ui.main_window import MainWindow
w = MainWindow(); w.show(); app.processEvents()
print("SHOWN", flush=True)
QTimer.singleShot(0, app.quit); app.exec()
"""


def _ff() -> str:
    from core.probe import find_tool
    return find_tool("ffmpeg")


def bench_startup(runs: int = 5) -> float:
    code = _CHILD.format(root=str(ROOT))
    times = []
    for _ in range(runs):
        env = dict(os.environ, APPDATA=tempfile.mkdtemp(prefix="bl_bench_"))
        t0 = time.perf_counter()
        p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, env=env)
        for line in p.stdout:                       # type: ignore[union-attr]
            if line.startswith("SHOWN"):
                times.append(time.perf_counter() - t0)
                break
        p.wait()
    return statistics.median(times) if times else float("nan")


def make_videos(d: Path, n: int = 10, dur: float = 20.0) -> list[str]:
    out = []
    for i in range(n):
        p = d / f"clip_{i:02d}.mp4"
        if not p.exists():
            subprocess.run([_ff(), "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s=1080x1920:r=30:d={dur}",
                            "-f", "lavfi", "-i", f"sine=f={300 + 40 * i}:d={dur}", "-c:v", "libx264", "-preset",
                            "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(p)], check=True)
        out.append(str(p))
    return out


def make_banner(d: Path) -> str:
    p = d / "banner.mp4"
    if not p.exists():
        subprocess.run([_ff(), "-y", "-v", "error", "-f", "lavfi", "-i",
                        "color=c=0x00FF00:s=640x360:r=30:d=4,drawbox=x=160:y=90:w=320:h=180:c=red:t=fill",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(p)], check=True)
    return str(p)


def bench_add10(vids: list[str], banner: str) -> tuple[float, float]:
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication(sys.argv)
    from ui.main_window import MainWindow
    w = MainWindow(); w.show(); app.processEvents()
    prof = w.library.add_profile(banner, "Bench")
    w.current_profile_id = prof.id
    w._ui_state["last_profile_id"] = prof.id
    t0 = time.perf_counter()
    w.set_video_queue(vids)
    t_block = time.perf_counter() - t0
    t_end = time.time() + 120
    while time.time() < t_end:
        app.processEvents()
        busy = bool(w._thumb_pending) or bool(getattr(w, "_auto_banner_busy", False))
        if not busy:
            break
        time.sleep(0.01)
    t_ready = time.perf_counter() - t0
    w.dirty = False; w.close()
    return t_block, t_ready


def bench_export(vids: list[str], banner: str, out: Path) -> tuple[float, int]:
    import threading
    from core.batch import plan_jobs, run_batch, default_workers
    from core.store import Library
    lib = Library()
    prof = lib.add_profile(banner, "Bench")
    profs = dict(lib.profiles)
    workers = default_workers()
    t0 = time.perf_counter()
    jobs = plan_jobs(vids, {}, [prof], profs, str(out))
    run_batch(jobs, profs, lambda v, m: None, threading.Event(), workers=workers)
    return time.perf_counter() - t0, workers


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["startup", "add10", "export"])
    ap.add_argument("--workdir", default=str(Path(tempfile.gettempdir()) / "bl_bench_media"))
    a = ap.parse_args()
    os.environ["APPDATA"] = tempfile.mkdtemp(prefix="bl_bench_app_")
    lines = []
    if a.only in (None, "startup"):
        lines.append(f"startup (до вікна, медіана 5): {bench_startup():.2f} s")
        print(lines[-1], flush=True)
    if a.only in (None, "add10", "export"):
        wd = Path(a.workdir); wd.mkdir(parents=True, exist_ok=True)
        vids, ban = make_videos(wd), make_banner(wd)
        if a.only in (None, "add10"):
            blk, rdy = bench_add10(vids, ban)
            lines.append(f"add10: інтерфейс зайнятий {blk:.2f} s, усе готово за {rdy:.2f} s")
            print(lines[-1], flush=True)
        if a.only in (None, "export"):
            out = Path(tempfile.mkdtemp(prefix="bl_bench_out_"))
            sec, wk = bench_export(vids, ban, out)
            lines.append(f"export 10 відео 1080x1920 20 с: {sec:.1f} s (паралельно {wk})")
            print(lines[-1], flush=True)
    logs = ROOT / "logs"; logs.mkdir(exist_ok=True)
    with open(logs / "bench_flow.txt", "a", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M ") + " | ".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
