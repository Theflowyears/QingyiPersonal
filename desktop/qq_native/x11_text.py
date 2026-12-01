"""Paste UTF-8 into the focused editor on an authenticated private X display."""

from contextlib import contextmanager
import ctypes as c
import os
from pathlib import Path
import re
import select
import stat
import time

from .driver import DesktopError
from .x11_capture import _bind, _display


P, I, U, L = c.c_void_p, c.c_int, c.c_uint, c.c_ulong
SEL_CLEAR, SEL_REQUEST, SEL_NOTIFY = 29, 30, 31
XA_ATOM, XA_CARDINAL = 4, 6


class _Request(c.Structure):
    _fields_ = [("type", I), ("serial", L), ("send_event", I), ("display", P),
                ("owner", L), ("requestor", L), ("selection", L), ("target", L),
                ("property", L), ("time", L)]


class _Notify(c.Structure):
    _fields_ = [("type", I), ("serial", L), ("send_event", I), ("display", P),
                ("requestor", L), ("selection", L), ("target", L), ("property", L), ("time", L)]


class _Event(c.Union):
    _fields_ = [("type", I), ("request", _Request), ("notify", _Notify), ("padding", c.c_long * 24)]


@contextmanager
def _guard_x_errors(lib, session):
    errors = []
    handler = c.CFUNCTYPE(I, P, P)(lambda _display, _event: errors.append(True) or 0)
    install = _bind(lib, "XSetErrorHandler", P, P)
    previous = install(c.cast(handler, P))
    try:
        yield
        _bind(lib, "XSync", I, P, I)(session, 0)
        if errors:
            raise DesktopError("An X window changed during scoped text input.")
    finally:
        _bind(lib, "XSync", I, P, I)(session, 0)
        install(previous)


def _require_private_display():
    try:
        display = os.environ["DISPLAY"]
        runtime = Path(os.environ["XDG_RUNTIME_DIR"]).resolve(strict=True)
        authority = Path(os.environ["XAUTHORITY"])
        info = authority.lstat()
        home = runtime.stat()
    except (KeyError, OSError, RuntimeError) as exc:
        raise DesktopError("QQ paste requires an authenticated private X display.") from exc
    if (not re.fullmatch(r":[0-9]+(?:\.[0-9]+)?", display) or not authority.is_absolute()
            or authority.resolve().parent != runtime or not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.geteuid() or info.st_mode & 0o077
            or home.st_uid != os.geteuid() or home.st_mode & 0o077):
        raise DesktopError("QQ paste requires a private X authority file owned by the session user.")


def _focus_owner(lib, session, pid_atom):
    focus, reverted = L(), I()
    _bind(lib, "XGetInputFocus", I, P, c.POINTER(L), c.POINTER(I))(
        session, c.byref(focus), c.byref(reverted))
    window = focus.value
    get_property = _bind(lib, "XGetWindowProperty", I, P, L, L, c.c_long, c.c_long, I, L,
                         c.POINTER(L), c.POINTER(I), c.POINTER(L), c.POINTER(L), c.POINTER(P))
    query = _bind(lib, "XQueryTree", I, P, L, c.POINTER(L), c.POINTER(L), c.POINTER(P), c.POINTER(U))
    free = _bind(lib, "XFree", I, P)
    for _ in range(10):
        if window <= 1:
            break
        actual, length, more, bits, data = L(), L(), L(), I(), P()
        code = get_property(session, window, pid_atom, 0, 1, 0, XA_CARDINAL,
                            c.byref(actual), c.byref(bits), c.byref(length), c.byref(more), c.byref(data))
        try:
            if code == 0 and actual.value == XA_CARDINAL and bits.value == 32 and length.value == 1 and not more.value and data:
                return c.cast(data, c.POINTER(L))[0]
        finally:
            if data:
                free(data)
        root, parent, children, count = L(), L(), P(), U()
        ok = query(session, window, c.byref(root), c.byref(parent), c.byref(children), c.byref(count))
        if children:
            free(children)
        if not ok or parent.value == root.value:
            break
        window = parent.value
    return None


def _paste_chord(lib, session):
    test = c.CDLL("libXtst.so.6")
    key = _bind(test, "XTestFakeKeyEvent", I, P, U, I, L)
    keysym = _bind(lib, "XStringToKeysym", L, c.c_char_p)
    keycode = _bind(lib, "XKeysymToKeycode", c.c_ubyte, P, L)
    control = keycode(session, keysym(b"Control_L"))
    vee = keycode(session, keysym(b"v"))
    if not control or not vee:
        raise DesktopError("The private X display has no usable paste shortcut.")
    pressed = (c.c_ubyte * 32)()
    _bind(lib, "XQueryKeymap", I, P, P)(session, pressed)
    for name in (b"Control_L", b"Control_R", b"Alt_L", b"Alt_R", b"Shift_L", b"Shift_R", b"Super_L", b"Super_R"):
        code = keycode(session, keysym(name))
        if code and pressed[code // 8] & (1 << (code % 8)):
            raise DesktopError("A modifier is already pressed in the private X display.")
    if not key(session, control, 1, 0):
        raise DesktopError("The X display refused the paste modifier.")
    try:
        if not key(session, vee, 1, 0):
            raise DesktopError("The X display refused the paste key.")
        key(session, vee, 0, 0)
    finally:
        key(session, control, 0, 0)


def _serve_paste(lib, session, owner, clipboard, targets, text_atoms, data):
    pending = _bind(lib, "XPending", I, P)
    next_event = _bind(lib, "XNextEvent", I, P, c.POINTER(_Event))
    descriptor = _bind(lib, "XConnectionNumber", I, P)(session)
    flush = _bind(lib, "XFlush", I, P)
    send = _bind(lib, "XSendEvent", I, P, L, I, c.c_long, c.POINTER(_Event))
    change = _bind(lib, "XChangeProperty", I, P, L, L, L, I, I, P, I)
    advertised = (L * (len(text_atoms) + 1))(targets, *text_atoms)
    event = _Event()
    deadline = time.monotonic() + 1.8
    served = False
    while time.monotonic() < deadline:
        if not pending(session):
            if served:
                return
            select.select([descriptor], [], [], max(0.0, deadline - time.monotonic()))
            continue
        next_event(session, c.byref(event))
        if event.type == SEL_CLEAR:
            break
        if event.type != SEL_REQUEST or event.request.owner != owner or event.request.selection != clipboard:
            continue
        req = event.request
        prop = req.property or req.target
        if req.target == targets:
            change(session, req.requestor, prop, XA_ATOM, 32, 0, advertised, len(advertised))
        elif req.target in text_atoms:
            change(session, req.requestor, prop, req.target, 8, 0, data, len(data))
            served = True
        else:
            prop = 0
        reply = _Event()
        reply.notify = _Notify(SEL_NOTIFY, 0, 1, session, req.requestor, clipboard, req.target, prop, req.time)
        send(session, req.requestor, 0, 0, c.byref(reply))
        flush(session)
    if not served:
        raise DesktopError("The QQ editor did not request the UTF-8 selection.")


def paste_text(pid, value, verify_editor_focus):
    _require_private_display()
    data = value.encode("utf-8")
    if not 0 < len(data) <= 16384 or any(ch in value for ch in ("\x00", "\n", "\r")):
        raise DesktopError("QQ paste requires bounded single-line text.")
    try:
        with _display() as (lib, session), _guard_x_errors(lib, session):
            atom = _bind(lib, "XInternAtom", L, P, c.c_char_p, I)
            clipboard = atom(session, b"CLIPBOARD", 0)
            pid_atom = atom(session, b"_NET_WM_PID", 0)
            root = _bind(lib, "XDefaultRootWindow", L, P)(session)
            create = _bind(lib, "XCreateSimpleWindow", L, P, L, I, I, U, U, U, L, L)
            owner = create(session, root, 0, 0, 1, 1, 0, 0, 0)
            if not owner:
                raise DesktopError("Could not create a transient X selection owner.")
            destroy = _bind(lib, "XDestroyWindow", I, P, L)
            get_owner = _bind(lib, "XGetSelectionOwner", L, P, L)
            set_owner = _bind(lib, "XSetSelectionOwner", I, P, L, L, L)
            try:
                _bind(lib, "XGrabServer", I, P)(session)
                try:
                    if get_owner(session, clipboard):
                        raise DesktopError("The private display clipboard already has an owner.")
                    set_owner(session, clipboard, owner, 0)
                    if get_owner(session, clipboard) != owner:
                        raise DesktopError("Could not claim the private X selection.")
                finally:
                    _bind(lib, "XUngrabServer", I, P)(session)
                    _bind(lib, "XFlush", I, P)(session)
                if not verify_editor_focus() or _focus_owner(lib, session, pid_atom) != pid:
                    raise DesktopError("QQ editor focus changed before paste.")
                _paste_chord(lib, session)
                text_atoms = tuple(atom(session, name, 0) for name in (b"UTF8_STRING", b"text/plain;charset=utf-8"))
                _serve_paste(lib, session, owner, clipboard, atom(session, b"TARGETS", 0), text_atoms, data)
            finally:
                destroy(session, owner)
    except (OSError, RuntimeError) as exc:
        if isinstance(exc, DesktopError):
            raise
        raise DesktopError("The private X display text input is unavailable.") from exc
