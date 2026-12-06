@echo off
chcp 65001 >nul 2>&1
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo ========================================================
echo   QingyiPersonal · Windows 快速启动与配置向导
echo ========================================================
echo.

set "PYEXE="
if exist "runtime\python.exe" (
    set "PYEXE=%CD%\runtime\python.exe"
) else if exist "venv\Scripts\python.exe" (
    "venv\Scripts\python.exe" -c "import sys; raise SystemExit(sys.version_info < (3,10))" >nul 2>nul
    if not errorlevel 1 set "PYEXE=%CD%\venv\Scripts\python.exe"
)
if "%PYEXE%"=="" (
    py -3 -c "import sys; raise SystemExit(sys.version_info < (3,10))" >nul 2>nul
    if not errorlevel 1 set "PYEXE=py -3"
)
if "%PYEXE%"=="" (
    python -c "import sys; raise SystemExit(sys.version_info < (3,10))" >nul 2>nul
    if not errorlevel 1 set "PYEXE=python"
)

if "%PYEXE%"=="" (
    echo [提示] 未在本机检测到 Python 3.10 或更高版本。
    echo.
    where winget >nul 2>nul
    if not errorlevel 1 (
        choice /C YN /N /M "是否使用 winget 自动安装 Python 3.14？[Y 立即安装 / N 取消]: "
        if !errorlevel!==1 (
            echo [安装中] 正在通过 winget 安装 Python 3.14 ...
            winget install --id Python.Python.3.14 -e --accept-package-agreements --accept-source-agreements
            echo.
            echo [完成] 请关闭本窗口后重新双击 install-windows.cmd。
            pause
            exit /b 0
        )
    )
    echo 请选择以下任一方式继续：
    echo   1. 零依赖推荐：到 Releases 页面下载 Windows-QuickStart-x64.exe 双击运行
    echo   2. 手动安装：安装 Python 3.10+（安装时请勾选 Add python.exe to PATH）
    echo.
    pause
    exit /b 1
)

set "FIRST=%~1"
if /i "%FIRST%"=="--cli" (
    shift
    goto :run_cli
)
if /i "%FIRST%"=="--start" goto :run_direct
if /i "%FIRST%"=="--stop" goto :run_direct
if /i "%FIRST%"=="--status" goto :run_direct
if /i "%FIRST%"=="--napcat" goto :run_direct

echo [引导] 正在启动本地浏览器安装向导（约 3-5 分钟完成配置）...
echo        若浏览器未自动弹出，请复制下方打印的 http://127.0.0.1:... 链接到浏览器。
echo.
if "%PYEXE%"=="py -3" (
    py -3 -X utf8 setup.py --gui --wizard-port 0 %*
) else (
    "%PYEXE%" -X utf8 setup.py --gui --wizard-port 0 %*
)
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
    echo.
    echo [异常] 向导退出（代码 %RC%），请查看上方信息或 logs\ 目录。
    pause
)
exit /b %RC%

:run_direct
if "%PYEXE%"=="py -3" (
    py -3 -X utf8 setup.py %*
) else (
    "%PYEXE%" -X utf8 setup.py %*
)
exit /b %ERRORLEVEL%

:run_cli
if "%PYEXE%"=="py -3" (
    py -3 -X utf8 setup.py %1 %2 %3 %4 %5 %6 %7 %8 %9
) else (
    "%PYEXE%" -X utf8 setup.py %1 %2 %3 %4 %5 %6 %7 %8 %9
)
exit /b %ERRORLEVEL%
