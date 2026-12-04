@echo off
setlocal
cd /d "%~dp0"
python "%~dp0audio_studio.py" serve %*
