@echo off
cd /d "%~dp0"
py -3 -c "import sys; raise SystemExit(sys.version_info < (3,10))" >nul 2>nul
if not errorlevel 1 (
  py -3 setup.py --gui %*
  goto :end
)
python -c "import sys; raise SystemExit(sys.version_info < (3,10))" >nul 2>nul
if not errorlevel 1 (
  python setup.py --gui %*
  goto :end
)
echo Install Python 3.10 or newer, then run this file again.
:end
if errorlevel 1 pause
