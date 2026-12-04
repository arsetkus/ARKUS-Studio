@echo off
setlocal
cd /d "%~dp0"
python "%~dp0arkus_video.py" serve %*
