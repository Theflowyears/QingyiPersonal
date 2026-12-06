@echo off
chcp 65001 >nul 2>&1
setlocal enabledelayedexpansion
cd /d "%~dp0"

if not exist "config.env" (
    echo [首次运行] 尚未检测到 config.env，正在为你打开可视化安装向导...
    call "%~dp0install-windows.cmd"
    exit /b %ERRORLEVEL%
)

set "PYEXE="
if exist "runtime\python.exe" (
    set "PYEXE=%CD%\runtime\python.exe"
) else if exist "venv\Scripts\python.exe" (
    set "PYEXE=%CD%\venv\Scripts\python.exe"
)
if "%PYEXE%"=="" (
    echo [首次运行] 运行环境尚未就绪，正在打开安装向导准备依赖...
    call "%~dp0install-windows.cmd"
    exit /b %ERRORLEVEL%
)

set "WEBPORT=5000"
for /f "usebackq tokens=1,* delims==" %%A in ("config.env") do (
    set "K=%%A"
    if /i "!K!"=="WEB_PORT" (
        set "V=%%B"
        if not "!V!"=="" set "WEBPORT=!V!"
    )
)

echo [启动] 正在检查或拉起 QingyiPersonal 后台（端口 %WEBPORT%）...
"%PYEXE%" -X utf8 setup.py --start
if errorlevel 1 (
    echo.
    echo [错误] 后台启动失败，请查看 logs\setup_start.log、logs\Web.log 或 logs\Bot.log。
    pause
    exit /b 1
)

echo.
echo [就绪] 控制台地址: http://127.0.0.1:%WEBPORT%/admin/dashboard
echo        PWA 私聊  : http://127.0.0.1:%WEBPORT%/admin/chat
echo        日志目录  : logs\
start "" "http://127.0.0.1:%WEBPORT%/admin/dashboard" >nul 2>&1
timeout /t 3 /nobreak >nul
exit /b 0
