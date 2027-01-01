@echo off
setlocal
set "SCRIPT=Solis.py"
cd /d "%~dp0"
set "PY=py -3"
py -3 -c "import tkinter" >nul 2>&1 || set "PY=python"
%PY% -c "import tkinter" >nul 2>&1 || goto missing
%PY% -c "import customtkinter, PIL" >nul 2>&1 && goto decoder
echo Installing CustomTkinter and Pillow for this Windows account...
%PY% -m pip install --user customtkinter==5.2.2 Pillow || goto failed
:decoder
if exist ffmpeg.exe goto launch
where ffmpeg.exe >nul 2>&1 && goto launch
%PY% -c "import imageio_ffmpeg" >nul 2>&1 && goto launch
echo Solis needs FFmpeg to open recordings. Installing the decoder for this user...
%PY% -m pip install --user imageio-ffmpeg==0.6.0 || goto failed
:launch
%PY% "%SCRIPT%"
if errorlevel 1 goto failed
exit /b
:missing
echo Install Python 3.10 or later with Tcl/Tk from python.org.
:failed
pause
