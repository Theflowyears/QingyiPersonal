#!/bin/sh
set -eu
cd "$(dirname "$0")"

printf '%s\n' '========================================================'
printf '%s\n' '  QingyiPersonal · Linux 五分钟快速安装与启动脚本'
printf '%s\n' '========================================================'

PY=""
for cand in python3 python3.14 python3.13 python3.12 python3.11 python3.10; do
    if command -v "$cand" >/dev/null 2>&1; then
        if "$cand" -c 'import sys; raise SystemExit(sys.version_info < (3, 10))' 2>/dev/null; then
            PY="$cand"
            break
        fi
    fi
done

if [ -z "$PY" ]; then
    printf '%s\n' '[错误] 需要 Python 3.10 或更新版本。' >&2
    if command -v apt-get >/dev/null 2>&1; then
        printf '%s\n' 'Debian/Ubuntu 可执行: sudo apt-get update && sudo apt-get install -y python3 python3-venv python3-pip' >&2
    elif command -v dnf >/dev/null 2>&1; then
        printf '%s\n' 'RHEL/Fedora 可执行: sudo dnf install -y python3 python3-pip' >&2
    fi
    exit 1
fi

NEED_VENV_CHECK=1
USE_GUI=1
PASSTHROUGH=0
FORCE_BROWSER=0
HAS_NO_BROWSER=0

for arg in "$@"; do
    case "$arg" in
        --no-venv) NEED_VENV_CHECK=0 ;;
        --start|--stop|--status|--napcat) PASSTHROUGH=1; USE_GUI=0 ;;
        --cli) USE_GUI=0 ;;
        --browser) FORCE_BROWSER=1 ;;
        --no-browser) HAS_NO_BROWSER=1 ;;
    esac
done

if [ "$NEED_VENV_CHECK" -eq 1 ] && [ ! -x "./venv/bin/python" ]; then
    if ! "$PY" -c 'import venv, ensurepip' 2>/dev/null; then
        printf '%s\n' '[错误] 当前 Python 缺少 venv 或 ensurepip 模块，无法创建隔离环境。' >&2
        if command -v apt-get >/dev/null 2>&1; then
            VER="$("$PY" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
            printf '%s\n' "请先执行: sudo apt-get update && sudo apt-get install -y python${VER}-venv python3-pip" >&2
        elif command -v yum >/dev/null 2>&1; then
            printf '%s\n' '请先安装 python3-virtualenv 或更新的 python3 包。' >&2
        fi
        exit 1
    fi
fi

if [ "$PASSTHROUGH" -eq 1 ]; then
    exec "$PY" -X utf8 setup.py "$@"
fi

if [ "$USE_GUI" -eq 0 ]; then
    ARGS=""
    for arg in "$@"; do
        [ "$arg" = "--cli" ] && continue
        ARGS="$ARGS $arg"
    done
    # shellcheck disable=SC2086
    exec "$PY" -X utf8 setup.py $ARGS
fi

EXTRA=""
IS_HEADLESS=0
if [ "$FORCE_BROWSER" -eq 0 ] && [ "$HAS_NO_BROWSER" -eq 0 ]; then
    if [ -z "${DISPLAY:-}" ] && [ -z "${WAYLAND_DISPLAY:-}" ]; then
        IS_HEADLESS=1
    elif [ -n "${SSH_CONNECTION:-}" ]; then
        IS_HEADLESS=1
    fi
fi

if [ "$IS_HEADLESS" -eq 1 ]; then
    EXTRA="--no-browser"
    printf '%s\n' '[提示] 检测到无图形界面 / SSH 会话，已自动启用 --no-browser。'
    printf '%s\n' '       在自己电脑另开终端执行下方命令建立隧道，然后打开终端打印的链接：'
    printf '%s\n' "       ssh -L 8765:127.0.0.1:8765 -L 5000:127.0.0.1:5000 ${USER:-root}@<服务器公网IP>"
    printf '\n'
fi

if [ "$FORCE_BROWSER" -eq 1 ]; then
    ARGS=""
    for arg in "$@"; do
        [ "$arg" = "--browser" ] && continue
        ARGS="$ARGS $arg"
    done
    # shellcheck disable=SC2086
    exec "$PY" -X utf8 setup.py --gui $ARGS
fi

# shellcheck disable=SC2086
exec "$PY" -X utf8 setup.py --gui $EXTRA "$@"
