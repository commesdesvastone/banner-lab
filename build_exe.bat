@echo off
REM 1) python -m venv .venv && .venv\Scripts\activate && pip install -r requirements.txt
REM 2) Покладіть ffmpeg.exe та ffprobe.exe (FFmpeg "full" build, напр. gyan.dev) у папку bin\
pyinstaller --noconfirm --windowed --name BannerLab --icon "assets\banner_lab.ico" --add-data "assets;assets" --add-binary "bin\ffmpeg.exe;bin" --add-binary "bin\ffprobe.exe;bin" main.py
echo Готово: dist\BannerLab\BannerLab.exe
