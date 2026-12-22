"""Запустити всі тести (як у CLAUDE.md і в CI). Код повернення 1, якщо хоч один впав.

    python tests/run_all.py            # усі, кілька файлів одночасно (на CI — по черзі)
    python tests/run_all.py --quick    # без довгих (pipeline, export_regress)
    python tests/run_all.py --jobs 1   # по черзі

Кожен файл — окремий процес зі своєю тимчасовою папкою APPDATA: тести не заважають один одному
й не чіпають бібліотеку та налаштування користувача.
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ORDER = ["test_static", "test_imports", "test_architecture", "test_ui_construct", "test_editor_wiring",
         "test_applog", "test_keycache_disk", "test_export", "test_timing", "test_all", "test_updater_digest",
         "test_key_preview", "test_pipeline", "test_export_regress"]
SLOW = {"test_key_preview", "test_pipeline", "test_export_regress"}
LONG = SLOW | {"test_auto_banner", "test_batch_fixes", "test_all", "test_core_robust"}
TEST_TIMEOUT_S = 300


def main() -> int:
    # консоль CI може бути cp1252: український підсумок не має валити прогін (було на збірці релізу 1.6.0)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")  # type: ignore[union-attr]
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    on_ci = bool(os.environ.get("GITHUB_ACTIONS"))
    ap.add_argument("--jobs", type=int, default=1 if on_ci else max(1, min(4, (os.cpu_count() or 2) // 2)))
    args = ap.parse_args()
    names = [n for n in ORDER if (ROOT / "tests" / f"{n}.py").exists() and not (args.quick and n in SLOW)]
    extra = sorted(p.stem for p in (ROOT / "tests").glob("test_*.py") if p.stem not in ORDER)
    # паралельно — довгі першими, щоб наприкінці не чекати на один файл
    todo = names + extra if args.jobs <= 1 else sorted(names + extra, key=lambda n: n not in LONG)
    failed = []
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as ex:
        for fu in as_completed([ex.submit(_run_isolated, n) for n in todo]):
            n, r, dt = fu.result()
            ok = r.returncode == 0
            print(f"{'OK  ' if ok else 'FAIL'} {n:<24} {dt:6.1f} s", flush=True)
            if not ok:
                failed.append(n)
                print("\n".join((r.stdout + r.stderr).strip().splitlines()[-30:]), flush=True)
                _annotate(n, r)
    print(f"\n{len(todo) - len(failed)} пройшло, {len(failed)} впало" + (f": {', '.join(failed)}" if failed else ""))
    return 1 if failed else 0


def _run_isolated(n: str) -> tuple[str, subprocess.CompletedProcess, float]:
    appdata = tempfile.mkdtemp(prefix="bl_test_appdata_")
    env = dict(os.environ, PYTHONIOENCODING="utf-8", APPDATA=appdata)
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    t0 = time.perf_counter()
    try:
        r = _run(n, env)
        if r.returncode == HUNG and os.environ.get("GITHUB_ACTIONS"):
            # Qt Multimedia на безекранних машинах CI зрідка зависає (так було й до 1.9) — ще одна спроба;
            # стек зависання вже надруковано в анотації першої спроби
            _annotate(n + " (завис, повтор)", r)
            r = _run(n, env)
        return n, r, time.perf_counter() - t0
    finally:
        shutil.rmtree(appdata, ignore_errors=True)


HUNG = 99


def _run(n: str, env: dict) -> subprocess.CompletedProcess:
    """Тест у окремому процесі. Завис — faulthandler друкує стеки всіх потоків і завершує процес (код HUNG)."""
    path = str(ROOT / "tests" / f"{n}.py")
    boot = ("import faulthandler, runpy, sys, os; "
            f"faulthandler.dump_traceback_later({TEST_TIMEOUT_S - 30}, exit=True); "
            f"sys.argv = [{path!r}]; sys.path[0] = os.path.dirname({path!r}); "
            f"runpy.run_path({path!r}, run_name='__main__')")
    try:      # тест, що завис (напр. Qt не закривається після помилки), — FAIL з виводом, а не 30 хв CI
        r = subprocess.run([sys.executable, "-c", boot], cwd=ROOT, env=env,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=TEST_TIMEOUT_S)
        if r.returncode != 0 and "Timeout (0:" in r.stderr:
            r = subprocess.CompletedProcess(r.args, HUNG, r.stdout, r.stderr)
        return r
    except subprocess.TimeoutExpired as ex:
        # на Windows тут бувають і str, і bytes (залежно від версії Python) — склеюємо як текст
        text = "".join(x.decode("utf-8", "replace") if isinstance(x, bytes) else x
                       for x in (ex.stdout, ex.stderr) if x)
        return subprocess.CompletedProcess(ex.cmd, HUNG, text + f" TIMEOUT {TEST_TIMEOUT_S} с", "")


def _annotate(n: str, r: subprocess.CompletedProcess) -> None:
    if not os.environ.get("GITHUB_ACTIONS"):      # анотація видна на сторінці запуску навіть без входу
        return
    # шум FFmpeg/Qt Multimedia («[h264 @ …]», «Input #0…», метадані з відступом) ховає причину — без нього;
    # рядки стеку («  File …») лишаються
    lines = [ln for ln in (r.stderr + "\n" + r.stdout).strip().splitlines()
             if ln.strip() and not ln.startswith(("[", "Input #"))
             and (not ln.startswith(" ") or ln.lstrip().startswith(("File ", "Traceback", "assert", "raise")))]
    tail = lines[-29:] + [f"код виходу {r.returncode}"]
    msg = "%0A".join(x.replace("%", "%25").replace("\r", "") for x in tail[-25:])
    print(f"::error title={n}::{msg}", flush=True)


if __name__ == "__main__":
    sys.exit(main())
