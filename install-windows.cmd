@echo off
cd /d "%~dp0"
py -3 -c "import sys; raise SystemExit(sys.version_info < (3,10))" >nul 2>nul
if not errorlevel 1 (
  py -3 -X utf8 setup.py --gui --wizard-port 0 %*
  goto :end
)
python -c "import sys; raise SystemExit(sys.version_info < (3,10))" >nul 2>nul
if not errorlevel 1 (
  python -X utf8 setup.py --gui --wizard-port 0 %*
  goto :end
)
echo Install Python 3.10 or newer, or download the Windows QuickStart EXE from the release page.
pause
exit /b 1
:end
if errorlevel 1 pause
