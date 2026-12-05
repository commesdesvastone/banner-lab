"""PreToolUse (Edit|Write|MultiEdit): не пускає в службові папки і не дає імпортувати PySide6 у core/."""
import re
from _common import read_input, rel, block, PROTECTED_DIRS

QT_IMPORT = re.compile(r"^\s*(from|import)\s+PySide6\b", re.M)

data = read_input()
ti = data.get("tool_input", {}) or {}
r = rel(ti.get("file_path"))
if r is None:
    raise SystemExit(0)

if any(r.startswith(d) for d in PROTECTED_DIRS):
    block(f"Заборонено змінювати {r}: папки bin/, .venv/, dist/, build/, logs/ — службові (ставить INSTALL.bat або збірка).")

if r.startswith("core/") and r.endswith(".py"):
    new_text = ti.get("content") or ti.get("new_string") or ""
    for e in ti.get("edits") or []:
        new_text += "\n" + (e.get("new_string") or "")
    if QT_IMPORT.search(new_text):
        block(f"Правило №3 з CLAUDE.md: core/ не імпортує PySide6 ({r}). "
              "Винеси Qt-частину в ui/ або передавай дані через сигнали.")
