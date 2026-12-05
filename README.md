# BANNER LAB

Desktop-програма (Windows) для вставлення відеобанерів із зеленим фоном: Chroma Key, профілі, режими Pause/Overlay, Timeline, експорт MP4.

## Швидкий старт (Windows)
1. Розпакуйте архів у будь-яку папку (наприклад `C:\BannerLab`).
2. Двічі клацніть `INSTALL.bat` — він сам завантажить Python, FFmpeg і бібліотеки та створить ярлик на робочому столі.
3. Далі запускайте програму ярликом «BANNER LAB» (або `START.bat`).

## Запуск (розробка)
1. Python 3.10+ → `python -m venv .venv && .venv\Scripts\activate && pip install -r requirements.txt`
2. Завантажте FFmpeg (Windows build, напр. gyan.dev "full") і покладіть `ffmpeg.exe`, `ffprobe.exe` у `bin\`.
3. `python main.py`

## Збірка .exe
`build_exe.bat` → `dist\BannerLab\BannerLab.exe` (FFmpeg вшивається).

## Архітектура
- `core/` — без Qt: моделі, бібліотека профілів (`%APPDATA%\BannerStudio\library.json`), автошаблони, FFmpeg-експорт, ключ.
- `ui/` — PySide6: головне вікно, Timeline, прев'ю (QMediaPlayer + numpy chroma key), діалоги.
- Експорт: Pause = розрізання відео + заморожений кадр + тиша в основній доріжці + звук банера; Overlay = накладання у вихідному часі.
- Проєкти: `.bsproj` (JSON; профілі вбудовано, тож проєкт переноситься).
- Тести: `python tests/test_export.py`, `python tests/test_all.py`, `python tests/test_pipeline.py` (обрізка, затемнення, export_one, пачка, кадри прев'ю), `python tests/test_timing.py` (прев'ю = експорт за часом), `python tests/test_static.py`, `python tests/test_imports.py`, `python tests/test_ui_construct.py`, `python tests/test_updater_digest.py`.
- Альтернативна збірка: `build_nuitka.bat` (швидший старт .exe).
- Що нового: `CHANGELOG.md`.
