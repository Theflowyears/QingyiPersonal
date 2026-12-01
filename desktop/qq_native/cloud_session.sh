#!/bin/sh
# Run a persistent-profile Linux QQ desktop without a network-facing display.
set -eu

if [ "${1:-}" = user-session ]; then
    vendor=$2
    umask 077
    gdbus call --session --dest org.a11y.Bus --object-path /org/a11y/bus \
        --method org.a11y.Bus.GetAddress >/dev/null
    gdbus call --session --dest org.a11y.Bus --object-path /org/a11y/bus \
        --method org.freedesktop.DBus.Properties.Set org.a11y.Status IsEnabled '<true>' >/dev/null
    gdbus call --session --dest org.a11y.Bus --object-path /org/a11y/bus \
        --method org.freedesktop.DBus.Properties.Set org.a11y.Status ScreenReaderEnabled '<true>' >/dev/null
    ready=$(mktemp "$XDG_RUNTIME_DIR/.desktop-dbus.XXXXXX")
    printf '%s\n' "$DBUS_SESSION_BUS_ADDRESS" > "$ready"
    mv -f "$ready" "$XDG_RUNTIME_DIR/desktop-dbus"
    cd "$vendor"
    exec ./qq --force-renderer-accessibility --disable-gpu --ozone-platform=x11
fi

if [ "$#" -ge 1 ] && [ "$1" = display-session ]; then
    shift
    [ "$#" -eq 3 ] && [ "$(id -u)" -ne 0 ] || exit 2
    root=$1
    state=$2
    number=$3
    runtime="$root/runtime"
    script="$root/code/desktop/qq_native/cloud_session.sh"
    vendor="$root/vendor/opt/QQ"
    umask 077
    # The desktop user owns all profile writes and the X authority.
    for directory in "$state" "$state/home" "$state/run"; do
        if [ -L "$directory" ]; then
            echo 'Cloud session directories must not be symbolic links' >&2
            exit 2
        fi
        install -d -m 0700 "$directory"
    done
    exec 9>"$state/run/display.lock"
    if ! flock -n 9; then
        echo 'This QQ profile already has an active desktop session' >&2
        exit 3
    fi
    rm -f "$state/run/desktop-dbus"
    export DISPLAY=":$number" XAUTHORITY="$state/run/Xauthority"
    export LD_LIBRARY_PATH="$runtime/usr/lib/$(uname -m)-linux-gnu"
    export XDG_DATA_DIRS="$runtime/usr/share:/usr/share"
    export HOME="$state/home" XDG_RUNTIME_DIR="$state/run"
    export PYTHONPATH="$root/code"
    export NO_AT_BRIDGE=0 GTK_A11Y=1 GDK_BACKEND=x11 LC_ALL=C.UTF-8
    export GSETTINGS_BACKEND=memory
    if [ -d "$runtime/usr/share/glib-2.0/schemas" ]; then
        export GSETTINGS_SCHEMA_DIR="$runtime/usr/share/glib-2.0/schemas"
    fi
    cookie=$(python3 -c 'import secrets;print(secrets.token_hex(16))')
    printf 'add %s MIT-MAGIC-COOKIE-1 %s\n' "$DISPLAY" "$cookie" | xauth -q -f "$XAUTHORITY"
    unset cookie
    keymaps=/usr/share/X11/xkb
    [ ! -d "$runtime/usr/share/X11/xkb" ] || keymaps="$runtime/usr/share/X11/xkb"
    Xvfb "$DISPLAY" -screen 0 1024x768x24 -nolisten tcp -auth "$XAUTHORITY" \
        -noreset -xkbdir "$keymaps" &
    display_pid=$!
    trap 'kill "$display_pid" 2>/dev/null || true; rm -f "$state/run/desktop-dbus"' EXIT
    for attempt in $(seq 1 50); do
        kill -0 "$display_pid"
        if python3 -B -m desktop.qq_native.x11_capture --region 0 0 1 1 >/dev/null 2>&1; then
            dbus-run-session -- /bin/sh "$script" user-session "$vendor"
            exit $?
        fi
        sleep 0.2
    done
    echo 'Authenticated private X display failed to start' >&2
    exit 1
fi

[ "$#" -eq 4 ] || { echo 'Usage: cloud_session.sh <root> <state> <linux-user> <display-number>' >&2; exit 2; }
root=$1
state=$2
user=$3
number=$4
case "$number" in ''|*[!0-9]*) echo 'Invalid display number' >&2; exit 2;; esac
test "$(id -u)" = 0
test "$(id -u "$user")" != 0
if [ "$(readlink /proc/self/ns/mnt)" = "$(readlink /proc/1/ns/mnt)" ]; then
    echo 'The cloud session requires its own mount namespace' >&2
    exit 2
fi

runtime="$root/runtime"
vendor="$root/vendor/opt/QQ"
script="$root/code/desktop/qq_native/cloud_session.sh"
test -x "$vendor/qq"
test -x "$vendor/chrome-sandbox"
test "$(stat -c '%u' "$vendor/chrome-sandbox")" = 0
test -u "$vendor/chrome-sandbox"
test ! -L "$state"
test "$(stat -c '%u:%a' "$state")" = "$(id -u "$user"):700"
mount --make-rprivate /
for directory in bin libexec share; do
    if [ -d "$runtime/usr/$directory" ]; then
        mountpoint="$root/overlay-$directory"
        install -d -m 0755 "$mountpoint"
        mount -t overlay overlay -o "lowerdir=$runtime/usr/$directory:/usr/$directory" "$mountpoint"
        mount --bind "$mountpoint" "/usr/$directory"
    fi
done

exec runuser -u "$user" -- /bin/sh "$script" display-session "$root" "$state" "$number"
