@echo off
setlocal
set "PYTHONPATH=%~dp0src;%PYTHONPATH%"
python -P -m ddforge %*
