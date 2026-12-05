"""Спільні утиліти для хуків Claude Code у BANNER LAB."""
import json, os, pathlib, sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:
        pass

ROOT = pathlib.Path(os.environ.get("CLAUDE_PROJECT_DIR") or pathlib.Path(__file__).resolve().parents[2])
STATE = ROOT / ".claude" / ".state"
PY = ROOT / ".venv" / "Scripts" / "python.exe"
if not PY.exists():
    PY = pathlib.Path(sys.executable)

# Зміни в цих файлах можуть зачепити якість експорту → test_pipeline.py
EXPORT_FILES = {"core/exporter.py", "core/keycache.py", "core/chroma.py", "core/bbox.py", "core/batch.py"}
# Сюди Claude не пише ніколи
PROTECTED_DIRS = ("bin/", ".venv/", "dist/", "build/", "logs/")


def read_input():
    raw = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    return json.loads(raw) if raw.strip() else {}


def rel(path_str):
    """Шлях відносно кореня проєкту у вигляді 'core/x.py' (або None, якщо поза проєктом)."""
    if not path_str:
        return None
    p = pathlib.Path(path_str)
    if not p.is_absolute():
        p = ROOT / p
    try:
        return p.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return None


def mark(flag):
    STATE.mkdir(parents=True, exist_ok=True)
    (STATE / flag).touch()


def block(msg):
    print(msg, file=sys.stderr)
    sys.exit(2)
