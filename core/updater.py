"""Автооновлення BANNER LAB через GitHub Releases або локальний .zip (зі збереженням профілів)."""
from __future__ import annotations
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

_BASE_VERSION = "1.5.0"  # версія, зашита в коді
_APP_ROOT = Path(__file__).resolve().parent.parent
_INSTALLED_FILE = _APP_ROOT / "installed_version.txt"
DEFAULT_REPO = "commesdesvastone/banner-lab"


def parse_version(tag: str) -> tuple[int, ...]:
    s = (tag or "").strip().lstrip("vV")
    nums = [int(x) for x in re.findall(r"\d+", s)]
    return tuple(nums) if nums else (0,)


def is_newer(remote_tag: str, local_tag: str) -> bool:
    rv, lv = parse_version(remote_tag), parse_version(local_tag)
    n = max(len(rv), len(lv))
    rv += (0,) * (n - len(rv))
    lv += (0,) * (n - len(lv))
    return rv > lv


def _effective_version() -> str:
    """Береться більша з: версії в коді та версії, яку записав апдейтер після успішного оновлення.
    Це рве нескінченний цикл «бачу оновлення -> оновився -> знову бачу», якщо в релізі забули підняти _BASE_VERSION."""
    try:
        txt = _INSTALLED_FILE.read_text(encoding="utf-8").strip()
        if txt and is_newer(txt, _BASE_VERSION):
            return txt.lstrip("vV")
    except Exception:
        pass
    return _BASE_VERSION


APP_VERSION = _effective_version()


def clean_repo_slug(repo: str) -> str:
    s = (repo or "").strip()
    s = re.sub(r"^https?://github\.com/", "", s, flags=re.I)
    s = s.strip("/").removesuffix(".git")
    return s or DEFAULT_REPO


def parse_release_payload(data: dict, current_version: str = APP_VERSION) -> dict:
    tag = str(data.get("tag_name") or data.get("name") or "").strip()
    if not tag:
        return {"ok": False, "error": "У релізі не вказано тег версії."}
    assets = data.get("assets") or []
    zip_assets = [a for a in assets if str(a.get("name", "")).lower().endswith(".zip")]
    best = None
    for a in zip_assets:
        nm = str(a.get("name", "")).lower()
        if "banner" in nm or "lab" in nm or "studio" in nm:
            best = a
            break
    if not best and zip_assets:
        best = zip_assets[0]

    sha256 = ""
    if best and best.get("browser_download_url"):
        dl_url = str(best["browser_download_url"])
        asset_name = str(best.get("name", "update.zip"))
        sha256 = _parse_sha256_digest(best.get("digest"))
    else:
        dl_url = str(data.get("zipball_url") or "")
        asset_name = f"{tag}.zip"

    setup = next((a for a in assets if str(a.get("name", "")).lower().endswith(".exe")
                  and "setup" in str(a.get("name", "")).lower() and a.get("browser_download_url")), None)

    return {
        "ok": True,
        "setup_url": str(setup["browser_download_url"]) if setup else "",
        "setup_sha256": _parse_sha256_digest(setup.get("digest")) if setup else "",
        "has_update": is_newer(tag, current_version),
        "latest_version": tag,
        "current_version": current_version,
        "download_url": dl_url,
        "asset_name": asset_name,
        "notes": str(data.get("body") or "").strip(),
        "html_url": str(data.get("html_url") or ""),
        "sha256": sha256,
    }


def _parse_sha256_digest(digest) -> str:
    """Витягує hex SHA-256 з поля GitHub `digest` ("sha256:<64 hex>"); інакше повертає ""."""
    s = str(digest or "").strip().lower()
    if not s.startswith("sha256:"):
        return ""
    hex_part = s[len("sha256:"):]
    if re.fullmatch(r"[0-9a-f]{64}", hex_part):
        return hex_part
    return ""


def _https_request(url: str, headers: dict) -> urllib.request.Request:
    """Оновлення завантажуються лише по HTTPS (не file:// і не http://)."""
    if not str(url).lower().startswith("https://"):
        raise RuntimeError(f"Небезпечне посилання для оновлення (потрібен https): {url[:80]}")
    return urllib.request.Request(url, headers=headers)  # noqa: S310 — лише https, див. _https_request


def check_github_release(repo: str = DEFAULT_REPO, current_version: str = APP_VERSION, timeout: float = 8.0) -> dict:
    slug = clean_repo_slug(repo)
    url = f"https://api.github.com/repos/{slug}/releases/latest"
    req = _https_request(url, headers={
        "User-Agent": "BannerLab-Updater/1.0",
        "Accept": "application/vnd.github+json",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 — лише https, див. _https_request
            data = json.loads(resp.read().decode("utf-8"))
        res = parse_release_payload(data, current_version=current_version)
        res["repo"] = slug
        return res
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {"ok": False, "repo": slug, "error": f"Репозиторій {slug} або реліз не знайдено (404). Перевір, чи опубліковано Release."}
        return {"ok": False, "repo": slug, "error": f"Помилка GitHub API ({e.code})."}
    except Exception as e:
        return {"ok": False, "repo": slug, "error": f"Не вдалося з'єднатися з GitHub: {e}"}


def _find_app_root(extracted_dir: Path) -> Path:
    if (extracted_dir / "main.py").exists():
        return extracted_dir
    for sub in extracted_dir.rglob("main.py"):
        return sub.parent
    raise RuntimeError("В архіві оновлення не знайдено main.py")


def prepare_update_from_zip(zip_path: str | Path, app_dir: str | Path, tag: str | None = None) -> Path:
    zp = Path(zip_path)
    dst = Path(app_dir).resolve()
    if not zp.exists():
        raise FileNotFoundError(f"Архів не знайдено: {zp}")

    work = Path(tempfile.gettempdir()) / "bannerlab_update"
    ext = work / "extracted"
    if ext.exists():
        shutil.rmtree(ext, ignore_errors=True)
    ext.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(zp, "r") as zf:
        zf.extractall(ext)

    src = _find_app_root(ext)
    log = work / "update.log"
    bat = work / "apply_update.bat"
    pid = os.getpid()
    lines = [
        "@echo off",
        "chcp 65001 >nul",            # щоб кирилиця в шляхах (ім'я користувача) не ламала xcopy
        "setlocal",
        f'set "SRC={src}"',
        f'set "DST={dst}"',
        f'set "LOG={log}"',
        'echo [%date% %time%] update start > "%LOG%"',
        # чекаємо, поки програма реально закриється (до ~30 с)
        "set /a N=0",
        ":wait",
        f'tasklist /FI "PID eq {pid}" 2>nul | find "{pid}" >nul',
        "if not errorlevel 1 (",
        "  set /a N+=1",
        "  if %N% GEQ 30 goto copy",
        "  ping -n 2 127.0.0.1 >nul",
        "  goto wait",
        ")",
        ":copy",
        'xcopy /E /Y /I /Q "%SRC%\\*" "%DST%\\" >> "%LOG%" 2>&1',
        "if errorlevel 1 (",
        '  echo [ERROR] xcopy failed, errorlevel %errorlevel% >> "%LOG%"',
        "  goto launch",
        ")",
    ]
    if tag:
        lines.append(f'> "%DST%\\installed_version.txt" echo {tag.strip().lstrip("vV")}')
    lines += [
        'if exist "%DST%\\requirements.txt" if exist "%DST%\\.venv\\Scripts\\python.exe" (',
        '  "%DST%\\.venv\\Scripts\\python.exe" -m pip install -q -r "%DST%\\requirements.txt" >> "%LOG%" 2>&1',
        ")",
        ":launch",
        'echo [%date% %time%] launching >> "%LOG%"',
        'if exist "%DST%\\.venv\\Scripts\\pythonw.exe" (',
        '  start "" /D "%DST%" "%DST%\\.venv\\Scripts\\pythonw.exe" main.py',
        ") else (",
        '  if exist "%DST%\\START.bat" start "" /D "%DST%" "%DST%\\START.bat"',
        ")",
        "exit /b 0",
    ]
    bat.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
    return bat


def download_and_prepare_update(download_url: str, app_dir: str | Path, progress_cb=None, tag: str | None = None,
                                sha256: str = "") -> Path:
    if not download_url:
        raise RuntimeError("Немає посилання для завантаження оновлення.")
    work = Path(tempfile.gettempdir()) / "bannerlab_update"
    work.mkdir(parents=True, exist_ok=True)
    zp = work / "update.zip"

    digest = hashlib.sha256()
    req = _https_request(download_url, headers={"User-Agent": "BannerLab-Updater/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 — лише https, див. _https_request
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        with open(zp, "wb") as f:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                f.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if progress_cb and total > 0:
                    progress_cb(min(99, int(done * 100 / total)))
    expected = (sha256 or "").strip().lower()
    if expected and digest.hexdigest() != expected:
        try:
            zp.unlink()
        except OSError:
            pass
        raise RuntimeError("Контрольна сума оновлення не збігається — архів пошкоджений або підмінений. Оновлення скасовано.")
    if progress_cb:
        progress_cb(100)
    return prepare_update_from_zip(zp, app_dir, tag=tag)


def launch_updater_script(bat_path: str | Path):
    flags = 0
    if sys.platform == "win32":
        flags = (getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                 | getattr(subprocess, "CREATE_NO_WINDOW", 0))
    subprocess.Popen(["cmd", "/c", str(bat_path)], creationflags=flags, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def download_installer(url: str, sha256: str = "", progress_cb=None) -> Path:
    """Для встановленої (.exe) версії: завантажує BannerLab_Setup.exe з релізу і перевіряє SHA-256."""
    import hashlib
    work = Path(tempfile.gettempdir()) / "bannerlab_update"; work.mkdir(parents=True, exist_ok=True)
    dst = work / "BannerLab_Setup.exe"
    h = hashlib.sha256()
    req = _https_request(url, headers={"User-Agent": "BannerLab-Updater/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 — лише https, див. _https_request
        total = int(resp.headers.get("Content-Length") or 0); done = 0
        with open(dst, "wb") as f:
            while True:
                chunk = resp.read(65536)
                if not chunk: break
                f.write(chunk); h.update(chunk); done += len(chunk)
                if progress_cb and total > 0: progress_cb(min(99, int(done * 100 / total)))
    if sha256 and h.hexdigest().lower() != sha256.lower():
        dst.unlink(missing_ok=True)
        raise RuntimeError("Контрольна сума інсталятора не збігається — файл пошкоджений або підмінений. Оновлення скасовано.")
    if progress_cb: progress_cb(100)
    return dst


def launch_installer(path: str | Path):
    """Тихе оновлення поверх встановленої версії (Inno Setup сам закриє програму і запустить нову)."""
    flags = 0
    if sys.platform == "win32":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen([str(path), "/SP-", "/SILENT", "/NOCANCEL", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"],
                     creationflags=flags, close_fds=True)
