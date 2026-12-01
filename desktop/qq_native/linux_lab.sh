#!/bin/sh
# Run the native acceptance in an isolated Ubuntu desktop.
set -eu

prepare_session() {
    lab=$1
    interpreter=$2
    repository=$3
    registry="$lab/root/usr/libexec/at-spi2-registryd"
    [ -x "$registry" ] || registry=/usr/libexec/at-spi2-registryd
    export AT_SPI_BUS_ADDRESS="$DBUS_SESSION_BUS_ADDRESS"
    export NO_AT_BRIDGE=0 GTK_A11Y=1 GDK_BACKEND=x11
    "$registry" >"$lab/registry.log" 2>&1 &
    registry_pid=$!
    trap 'kill "$registry_pid" 2>/dev/null || true' EXIT
    for attempt in $(seq 1 30); do
        if gdbus call --session --dest org.a11y.atspi.Registry \
            --object-path /org/a11y/atspi/registry \
            --method org.freedesktop.DBus.Peer.Ping >/dev/null 2>&1; then
            cd "$repository"
            "$interpreter" -B verify_qq_native.py --space-rounds "${QQ_NATIVE_SPACE_ROUNDS:-12}"
            return
        fi
        sleep 0.15
    done
    cat "$lab/registry.log" >&2
    return 1
}

prepare_display() {
    lab=$1
    interpreter=$2
    repository=$3
    official=$4
    root=$lab/root
    if [ -d "$root/usr/bin" ]; then
        mount -t overlay overlay -o "lowerdir=$root/usr/bin:/usr/bin" "$lab/bin"
        mount --bind "$lab/bin" /usr/bin
    fi
    if [ "$official" = official ]; then
        for directory in libexec share; do
            if [ -d "$root/usr/$directory" ]; then
                mount -t overlay overlay -o "lowerdir=$root/usr/$directory:/usr/$directory" "$lab/$directory"
                mount --bind "$lab/$directory" "/usr/$directory"
            fi
        done
    fi
    export LD_LIBRARY_PATH="$root/usr/lib/$(uname -m)-linux-gnu"
    export XDG_DATA_DIRS="$root/usr/share:/usr/share"
    export HOME="$lab/home" XDG_RUNTIME_DIR="$lab/runtime"
    export XAUTHORITY="$XDG_RUNTIME_DIR/Xauthority" QQ_NATIVE_VERIFY_PASTE=1
    "$interpreter" -B -c '
import secrets, struct, sys
with open(sys.argv[1], "xb") as stream:
    stream.write(struct.pack("!H", 65535))
    for field in (b"", b"", b"MIT-MAGIC-COOKIE-1", secrets.token_bytes(16)):
        stream.write(struct.pack("!H", len(field)) + field)
' "$XAUTHORITY"
    export LC_ALL=C.UTF-8 GSETTINGS_BACKEND=memory
    if [ -d "$root/usr/share/glib-2.0/schemas" ]; then
        export GSETTINGS_SCHEMA_DIR="$root/usr/share/glib-2.0/schemas"
        glib-compile-schemas "$GSETTINGS_SCHEMA_DIR"
        chmod 644 "$GSETTINGS_SCHEMA_DIR/gschemas.compiled"
    fi
    keymaps=/usr/share/X11/xkb
    [ ! -d "$root/usr/share/X11/xkb" ] || keymaps=$root/usr/share/X11/xkb
    Xvfb -displayfd 3 -screen 0 1024x768x24 -nolisten tcp -auth "$XAUTHORITY" -xkbdir "$keymaps" \
        3>"$lab/display" >"$lab/display.log" 2>&1 &
    display_pid=$!
    trap 'kill "$display_pid" 2>/dev/null || true' EXIT
    for attempt in $(seq 1 30); do
        if [ -s "$lab/display" ]; then
            export DISPLAY=":$(cat "$lab/display")"
            dbus-run-session -- /bin/sh "$0" session "$lab" "$interpreter" "$repository"
            if [ "$official" = official ]; then
                sandbox="$lab/vendor/opt/QQ/chrome-sandbox"
                test "$(stat -c %u "$sandbox")" = 0
                chgrp nogroup "$lab"
                chmod 710 "$lab"
                chmod 755 "$lab/root" "$lab/vendor"
                install -d -m 700 -o nobody -g nogroup "$lab/vendor-home" "$lab/vendor-runtime"
                install -m 600 -o nobody -g nogroup "$XAUTHORITY" "$lab/vendor-runtime/Xauthority"
                chmod 4755 "$sandbox"
                trap 'chmod 755 "$sandbox"; kill "$display_pid" 2>/dev/null || true' EXIT
                setpriv --reuid=nobody --regid=nogroup --clear-groups \
                    env HOME="$lab/vendor-home" XDG_RUNTIME_DIR="$lab/vendor-runtime" \
                    XAUTHORITY="$lab/vendor-runtime/Xauthority" \
                    dbus-run-session -- /bin/sh "$0" vendor "$lab" "$interpreter" "$repository"
            fi
            return
        fi
        sleep 0.15
    done
    cat "$lab/display.log" >&2
    return 1
}

prepare_vendor() {
    lab=$1
    unset AT_SPI_BUS_ADDRESS
    export NO_AT_BRIDGE=0 GTK_A11Y=1 GDK_BACKEND=x11
    gdbus call --session --dest org.a11y.Bus --object-path /org/a11y/bus \
        --method org.a11y.Bus.GetAddress >"$HOME/accessibility-bus.log"
    gdbus call --session --dest org.a11y.Bus --object-path /org/a11y/bus \
        --method org.freedesktop.DBus.Properties.Set org.a11y.Status IsEnabled '<true>' >/dev/null
    gdbus call --session --dest org.a11y.Bus --object-path /org/a11y/bus \
        --method org.freedesktop.DBus.Properties.Set org.a11y.Status ScreenReaderEnabled '<true>' >/dev/null
    cd "$3"
    "$2" -B -m desktop.qq_native.linux_vendor probe "$lab/vendor/opt/QQ/qq"
}

case "$1" in
    session) shift; prepare_session "$@"; exit ;;
    display) shift; prepare_display "$@"; exit ;;
    vendor) shift; prepare_vendor "$@"; exit ;;
esac

interpreter=$1
repository=$2
official=$3
package=$4
digest=$5
if ! unshare --mount --propagation private true 2>/dev/null; then
    printf '%s\n' 'An Ubuntu test node with private mount namespaces is required for --linux-lab.' >&2
    exit 1
fi
umask 077
lab=$(mktemp -d /tmp/qq-native-verify.XXXXXXXX)
trap 'rm -rf -- "$lab"' EXIT
mkdir "$lab/debs" "$lab/root" "$lab/home" "$lab/runtime" "$lab/bin"
set -- xvfb at-spi2-core libgtk-3-0t64
if [ "$official" = official ]; then
    if [ "$(uname -m)" != x86_64 ]; then
        printf '%s\n' 'The official package probe currently supports Ubuntu x86_64.' >&2
        exit 1
    fi
    mkdir "$lab/vendor" "$lab/libexec" "$lab/share"
    cd "$repository"
    if [ -n "$package" ]; then
        "$interpreter" -B -m desktop.qq_native.linux_vendor reuse "$lab/vendor.deb" "$package" "$digest"
    else
        "$interpreter" -B -m desktop.qq_native.linux_vendor download "$lab/vendor.deb"
    fi
    test "$(dpkg-deb -f "$lab/vendor.deb" Package)" = linuxqq
    test "$(dpkg-deb -f "$lab/vendor.deb" Architecture)" = amd64
    dpkg-deb -x "$lab/vendor.deb" "$lab/vendor"
    set -- "$@" libasound2t64 libnotify4 libsecret-1-0 libxss1 xdg-utils
fi
plan=$(apt-get -s --no-install-recommends install "$@")
if printf '%s\n' "$plan" | grep -q '^Remv '; then
    printf '%s\n' 'The desktop packages do not have an isolated dependency plan.' >&2
    exit 1
fi
packages=$(printf '%s\n' "$plan" | awk '/^Inst / {print $2}')
if [ -n "$packages" ]; then
    cd "$lab/debs"
    # Intentionally split the list of package names emitted by the system resolver.
    if ! apt-get -o Acquire::Retries=1 download $packages >"$lab/packages.log" 2>&1; then
        tail -n 12 "$lab/packages.log" >&2
        exit 1
    fi
    for package in ./*.deb; do dpkg-deb -x "$package" "$lab/root"; done
fi
unshare --mount --propagation private /bin/sh "$0" display "$lab" "$interpreter" "$repository" "$official"
