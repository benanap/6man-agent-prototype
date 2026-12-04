@echo off
setlocal
cd /d "%~dp0"
python -c "import sys; raise SystemExit(0 if sys.version_info >= (3,11) else 1)" >nul 2>nul
if not errorlevel 1 (
  python server.py --provider ollama --auto-port
  goto finished
)
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,11) else 1)" >nul 2>nul
if not errorlevel 1 (
  py -3 server.py --provider ollama --auto-port
  goto finished
)
echo Python 3.11 or newer was not found. Install Python and enable its PATH option.
echo No dashboard or model review was started.
:finished
pause
