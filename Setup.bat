@echo off
rem Studio Background - first-time setup on Windows (and a fallback launcher).
chcp 65001 >nul
cd /d "%~dp0"
title Studio Background
echo Studio Background
echo =================

set "VENV=%LOCALAPPDATA%\Studio Background\venv"
set "PY=%VENV%\Scripts\python.exe"

"%PY%" -c "import rembg, scipy, cv2, win32com" >nul 2>nul
if not errorlevel 1 goto run

echo Setting up the app (one time only, needs internet, takes a few minutes)...
echo.
set "UV="
where uv >nul 2>nul && set "UV=uv"
if not defined UV if exist "%USERPROFILE%\.local\bin\uv.exe" set "UV=%USERPROFILE%\.local\bin\uv.exe"
if not defined UV (
  echo 1/2  Downloading the setup tool ^(uv^)...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "$env:UV_NO_MODIFY_PATH=1; irm https://astral.sh/uv/install.ps1 | iex" >nul
  set "UV=%USERPROFILE%\.local\bin\uv.exe"
)
if not exist "%UV%" if not "%UV%"=="uv" (
  echo Could not download the setup tool. Check the internet connection and run Setup.bat again.
  pause
  exit /b 1
)

echo 2/2  Downloading Python and the libraries...
if exist "%VENV%" rmdir /s /q "%VENV%"
"%UV%" venv -q --python 3.12 "%VENV%" || goto fail
"%UV%" pip install -q --python "%PY%" -r requirements.txt || goto fail
"%UV%" pip install -q --python "%PY%" -e . || goto fail

rem Desktop and Start menu shortcuts to the app
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$w=New-Object -ComObject WScript.Shell; foreach($d in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))){ $s=$w.CreateShortcut((Join-Path $d 'Studio Background.lnk')); $s.TargetPath='%VENV%\Scripts\studio-background.exe'; $s.WorkingDirectory='%~dp0'; $s.Save() }"

echo.
echo Setup finished. From now on open "Studio Background" from the Desktop or the Start menu.
echo The first time photos are cut, the app downloads the cutout model (about 1 GB).
echo.

:run
start "" "%VENV%\Scripts\studio-background.exe"
exit /b 0

:fail
echo Setup failed. Check the internet connection and run Setup.bat again.
pause
exit /b 1
