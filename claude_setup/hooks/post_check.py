"""PostToolUse (Edit|Write|MultiEdit): швидка перевірка зміненого .py і позначки для тестів на Stop."""
import shutil, subprocess
from _common import read_input, rel, mark, block, ROOT, PY, EXPORT_FILES

data = read_input()
r = rel((data.get("tool_input") or {}).get("file_path"))
if not r or not r.endswith(".py"):
    raise SystemExit(0)

mark("py_dirty")
if r in EXPORT_FILES:
    mark("export_dirty")

path = str(ROOT / r)
ruff = shutil.which("ruff") or (str(ROOT / ".venv/Scripts/ruff.exe") if (ROOT / ".venv/Scripts/ruff.exe").exists() else None)
if ruff:
    # Лише справжні помилки (невизначені імена, синтаксис, перевизначення) — без переформатування файлу.
    cmd = [ruff, "check", "--no-cache", "--select", "F,E9", "--ignore", "F401,F403,F405,F841", "--output-format", "concise", path]
else:
    cmd = [str(PY), "-m", "py_compile", path]
p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
if p.returncode != 0:
    out = (p.stdout + p.stderr).strip().splitlines()[-25:]
    block(f"Перевірка {r} знайшла помилки — виправ їх:\n" + "\n".join(out))
