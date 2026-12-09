import hashlib
import io
import os
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core.updater as up

# ізолюємо тимчасову теку, куди пишуть download_and_prepare_update / prepare_update_from_zip
_tmp = tempfile.mkdtemp()
os.environ["TMPDIR"] = _tmp
os.environ["TEMP"] = _tmp
tempfile.tempdir = _tmp

SHA_A = "a" * 64
SHA_B = "0123456789abcdef" * 4


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)
    print(f"[OK] {msg}")


# ---- parse_release_payload ----
def _release(assets=None, zipball="https://api.github.com/zipball/v1"):
    return {"tag_name": "v9.9.9", "body": "notes", "html_url": "https://github.com/x/y/releases/tag/v9.9.9",
            "assets": assets or [], "zipball_url": zipball}


def test_parse_with_digest():
    asset = {"name": "BannerLab.zip", "browser_download_url": "https://dl/BannerLab.zip",
             "digest": "sha256:" + SHA_B.upper()}
    r = up.parse_release_payload(_release([asset]), current_version="1.0.0")
    check(r["ok"] and r["download_url"] == "https://dl/BannerLab.zip", "parse: asset URL chosen")
    check(r["sha256"] == SHA_B, "parse: digest returned as lowercase hex")


def test_parse_without_digest():
    asset = {"name": "BannerLab.zip", "browser_download_url": "https://dl/BannerLab.zip"}
    r = up.parse_release_payload(_release([asset]), current_version="1.0.0")
    check(r["sha256"] == "", "parse: no digest field gives sha256 == \"\"")


def test_parse_malformed_digest():
    for bad in ["md5:" + SHA_A, "sha256:abc", "sha256:" + "z" * 64, "", None]:
        asset = {"name": "BannerLab.zip", "browser_download_url": "https://dl/a.zip", "digest": bad}
        r = up.parse_release_payload(_release([asset]), current_version="1.0.0")
        check(r["sha256"] == "", f"parse: malformed digest {bad!r} ignored")


def test_parse_zipball_fallback():
    asset = {"name": "source.tar.gz", "browser_download_url": "https://dl/x.tar.gz", "digest": "sha256:" + SHA_A}
    r = up.parse_release_payload(_release([asset]), current_version="1.0.0")
    check(r["download_url"] == "https://api.github.com/zipball/v1" and r["sha256"] == "",
          "parse: zipball fallback has sha256 == \"\"")


# ---- download hash check, no network ----
def _make_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("main.py", "print('hello')\n")
    return buf.getvalue()


class _FakeResp:
    def __init__(self, data: bytes):
        self._buf = io.BytesIO(data)
        self.headers = {"Content-Length": str(len(data))}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, n=-1):
        return self._buf.read(n)


class _Headers(dict):
    def get(self, k, default=None):
        return super().get(k, default)


def _fake_urlopen_factory(data: bytes):
    def fake_urlopen(req, timeout=None):
        resp = _FakeResp(data)
        resp.headers = _Headers({"Content-Length": str(len(data))})
        return resp
    return fake_urlopen


def test_download_hash_check():
    data = _make_zip()
    real = hashlib.sha256(data).hexdigest()
    app_dir = tempfile.mkdtemp()
    zip_path = Path(_tmp) / "bannerlab_update" / "update.zip"
    import urllib.request  # updater імпортує urllib ліниво — підміняємо сам модуль
    orig = urllib.request.urlopen
    try:
        urllib.request.urlopen = _fake_urlopen_factory(data)

        # неправильна контрольна сума -> RuntimeError, архів видалено
        try:
            up.download_and_prepare_update("https://dl/x.zip", app_dir, tag="9.9.9", sha256="f" * 64)
        except RuntimeError as e:
            check("не збігається" in str(e), "download: wrong sha raises RuntimeError")
        else:
            raise AssertionError("download: wrong sha did not raise")
        check(not zip_path.exists(), "download: corrupt zip deleted after mismatch")

        # правильна (у верхньому регістрі) -> шлях до .bat
        bat = up.download_and_prepare_update("https://dl/x.zip", app_dir, tag="9.9.9", sha256=real.upper())
        check(isinstance(bat, Path) and bat.suffix == ".bat" and bat.exists(),
              "download: correct sha returns Path to .bat")

        # без sha256 (зворотна сумісність) -> теж працює
        bat2 = up.download_and_prepare_update("https://dl/x.zip", app_dir)
        check(bat2.suffix == ".bat", "download: omitted sha256 keeps old behaviour")
    finally:
        urllib.request.urlopen = orig


if __name__ == "__main__":
    test_parse_with_digest()
    test_parse_without_digest()
    test_parse_malformed_digest()
    test_parse_zipball_fallback()
    test_download_hash_check()
    print("ALL OK")
