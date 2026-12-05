@echo off
setlocal
cd /d "%~dp0"
title BANNER LAB - Installer
echo ============================================
echo   BANNER LAB - automatic installation
echo ============================================
echo.

REM ---------- 1. Python ----------
set "PYEXE="
set "OWNPY=%LOCALAPPDATA%\Programs\BannerStudioPython\python.exe"
if exist "%OWNPY%" set "PYEXE=%OWNPY%" & goto havepy

python -c "import sys;sys.exit(0 if (3,10)<=sys.version_info[:2]<=(3,13) else 1)" >nul 2>&1
if not errorlevel 1 (
  for /f "delims=" %%i in ('python -c "import sys;print(sys.executable)"') do set "PYEXE=%%i"
  goto havepy
)

echo [1/4] Downloading Python 3.12 ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol='Tls12'; Invoke-WebRequest 'https://www.python.org/ftp/python/3.12.8/python-3.12.8-amd64.exe' -OutFile '%TEMP%\py_setup.exe'"
if not exist "%TEMP%\py_setup.exe" goto fail
echo Installing Python (this takes about a minute) ...
"%TEMP%\py_setup.exe" /quiet InstallAllUsers=0 PrependPath=0 Include_launcher=0 Include_test=0 Include_doc=0 TargetDir="%LOCALAPPDATA%\Programs\BannerStudioPython"
del "%TEMP%\py_setup.exe" >nul 2>&1
set "PYEXE=%OWNPY%"
if not exist "%PYEXE%" goto fail

:havepy
echo [1/4] Python OK: %PYEXE%

REM ---------- 2. Virtual env + packages ----------
echo [2/4] Installing program libraries (PySide6, numpy) ...
if not exist ".venv\Scripts\pythonw.exe" "%PYEXE%" -m venv .venv
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul 2>&1
".venv\Scripts\python.exe" -m pip install PySide6 numpy
if errorlevel 1 goto fail

REM ---------- 3. FFmpeg ----------
if exist "bin\ffmpeg.exe" if exist "bin\ffprobe.exe" goto haveff
echo [3/4] Downloading FFmpeg (about 100 MB) ...
if not exist bin mkdir bin
powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol='Tls12'; try { Invoke-WebRequest 'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip' -OutFile '%TEMP%\ffmpeg.zip' } catch { Invoke-WebRequest 'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip' -OutFile '%TEMP%\ffmpeg.zip' }; if (Test-Path '%TEMP%\ffx') { Remove-Item '%TEMP%\ffx' -Recurse -Force }; Expand-Archive '%TEMP%\ffmpeg.zip' -DestinationPath '%TEMP%\ffx' -Force; Get-ChildItem '%TEMP%\ffx' -Recurse -Include ffmpeg.exe,ffprobe.exe | Copy-Item -Destination 'bin' -Force; Remove-Item '%TEMP%\ffmpeg.zip','%TEMP%\ffx' -Recurse -Force"
if not exist "bin\ffmpeg.exe" goto fail
if not exist "bin\ffprobe.exe" goto fail
:haveff
echo [3/4] FFmpeg OK

REM ---------- 4. Desktop & Start Menu shortcuts with BANNER LAB icon ----------
echo [4/4] Creating BANNER LAB shortcuts ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws=New-Object -ComObject WScript.Shell; $desk=[Environment]::GetFolderPath('Desktop'); $start=[Environment]::GetFolderPath('Programs'); foreach($old in @('Banner Studio.lnk','EASY BANNER.lnk')){ $op=Join-Path $desk $old; if(Test-Path $op){Remove-Item $op -Force} }; $ico='%~dp0assets\banner_lab.ico'; foreach($dir in @($desk,$start)){ $s=$ws.CreateShortcut((Join-Path $dir 'BANNER LAB.lnk')); $s.TargetPath='%~dp0.venv\Scripts\pythonw.exe'; $s.Arguments='main.py'; $s.WorkingDirectory='%~dp0'; $s.Description='BANNER LAB'; if(Test-Path $ico){$s.IconLocation=($ico + ',0')}; $s.Save() }; Start-Process -FilePath 'ie4uinit.exe' -ArgumentList '-show' -WindowStyle Hidden -ErrorAction SilentlyContinue"

echo.
echo ============================================
echo   DONE! Launch "BANNER LAB" from Desktop
echo   or Start Menu (or double-click START.bat)
echo ============================================
pause
exit /b 0

:fail
echo.
echo *** INSTALLATION FAILED. Check your internet connection and run INSTALL.bat again.
echo *** If it keeps failing, send a screenshot of this window.
pause
exit /b 1
