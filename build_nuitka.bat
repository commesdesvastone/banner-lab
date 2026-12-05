@echo off
REM Альтернативна збірка через Nuitka: швидший запуск .exe і менший розмір (збирається довше, 5-15 хв).
REM 1) .venv\Scripts\activate && pip install nuitka ordered-set zstandard
REM 2) ffmpeg.exe та ffprobe.exe мають лежати в bin\
python -m nuitka --standalone --enable-plugin=pyside6 --windows-console-mode=disable ^
  --windows-icon-from-ico=assets\banner_lab.ico --output-filename=BannerLab.exe ^
  --include-data-dir=assets=assets --include-data-files=bin\ffmpeg.exe=bin\ffmpeg.exe ^
  --include-data-files=bin\ffprobe.exe=bin\ffprobe.exe --output-dir=dist_nuitka main.py
echo Готово: dist_nuitka\main.dist\BannerLab.exe
