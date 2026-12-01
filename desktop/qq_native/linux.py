"""AT-SPI driver using the desktop's native shared library."""

from collections import Counter, deque
from contextlib import ExitStack
import ctypes as c
import os
import time

from .driver import DesktopError, DesktopNotInvoked, MAX_VALUE


P = c.c_void_p
I = c.c_int
U = c.c_uint
E = c.POINTER(P)
ATSPI_STATE_EDITABLE = 7
ATSPI_STATE_ENABLED = 8
ATSPI_STATE_FOCUSED = 12
LINUX_SCAN_LIMIT = 1536


class _InvokeUncertain(DesktopError):
    pass


def bind(library, name, result, *args):
    method = getattr(library, name)
    method.restype = result
    method.argtypes = args
    return method


class LinuxDriver:
    name = "linux-at-spi"

    def __init__(self, *, scan_limit=LINUX_SCAN_LIMIT):
        if type(scan_limit) is not int or not 32 <= scan_limit <= 4096:
            raise ValueError("The Linux accessibility limit must be between 32 and 4096 controls.")
        self.scan_limit = scan_limit
        if not (os.getenv("DBUS_SESSION_BUS_ADDRESS") or os.getenv("AT_SPI_BUS_ADDRESS")):
            raise DesktopError("No Linux desktop accessibility session is configured.")
        try:
            self.api = c.CDLL("libatspi.so.0")
            self.release = bind(c.CDLL("libgobject-2.0.so.0"), "g_object_unref", None, P)
            glib = c.CDLL("libglib-2.0.so.0")
            self.free = bind(glib, "g_free", None, P)
            self.free_error = bind(glib, "g_error_free", None, P)
        except OSError as exc:
            raise DesktopError("The system AT-SPI library is unavailable.") from exc
        bind(self.api, "atspi_set_timeout", None, I, I)(2000, 2000)
        if bind(self.api, "atspi_init", I)() not in (0, 1):
            raise DesktopError("Could not connect to the Linux accessibility bus.")
        self.desktop = bind(self.api, "atspi_get_desktop", P, I)
        self.child_count = bind(self.api, "atspi_accessible_get_child_count", I, P, E)
        self.child_at = bind(self.api, "atspi_accessible_get_child_at_index", P, P, I, E)
        self.parent = bind(self.api, "atspi_accessible_get_parent", P, P, E)
        self.process = bind(self.api, "atspi_accessible_get_process_id", U, P, E)
        self.control_name = bind(self.api, "atspi_accessible_get_name", P, P, E)
        self.control_id = bind(self.api, "atspi_accessible_get_accessible_id", P, P, E)
        self.attributes = bind(self.api, "atspi_accessible_get_attributes", P, P, E)
        self.attribute = bind(glib, "g_hash_table_lookup", c.c_char_p, P, c.c_char_p)
        self.release_attributes = bind(glib, "g_hash_table_unref", None, P)
        self.role = bind(self.api, "atspi_accessible_get_role_name", P, P, E)
        self.states = bind(self.api, "atspi_accessible_get_state_set", P, P)
        self.has_state = bind(self.api, "atspi_state_set_contains", I, P, I)
        self.text = bind(self.api, "atspi_accessible_get_text_iface", P, P)
        self.text_count = bind(self.api, "atspi_text_get_character_count", I, P, E)
        self.read = bind(self.api, "atspi_text_get_text", P, P, I, I, E)
        self.edit = bind(self.api, "atspi_accessible_get_editable_text_iface", P, P)
        self.write = bind(self.api, "atspi_editable_text_set_text_contents", I, P, c.c_char_p, E)
        self.action = bind(self.api, "atspi_accessible_get_action_iface", P, P)
        self.action_count = bind(self.api, "atspi_action_get_n_actions", I, P, E)
        self.action_name = bind(self.api, "atspi_action_get_action_name", P, P, I, E)
        self.invoke = bind(self.api, "atspi_action_do_action", I, P, I, E)

    def _call(self, method, *args):
        error = P()
        result = method(*args, c.byref(error))
        if error:
            self.free_error(error)
            raise DesktopError("The AT-SPI provider did not complete " + method.__name__ + ".")
        return result

    def _string(self, method, *args):
        address = self._call(method, *args)
        if not address:
            return ""
        try:
            return c.string_at(address).decode("utf-8", errors="replace")
        finally:
            self.free(address)

    def _own(self, refs, pointer):
        if pointer:
            refs.callback(self.release, pointer)
        return pointer

    def _public_attribute(self, node, key):
        attrs = self._call(self.attributes, node)
        if not attrs:
            return ""
        try:
            return (self.attribute(attrs, key) or b"").decode("utf-8", errors="replace")
        finally:
            self.release_attributes(attrs)

    def _children(self, refs, element):
        for index in range(self._call(self.child_count, element)):
            child = self._own(refs, self._call(self.child_at, element, index))
            if child:
                yield child

    def request(self, process_id, operation, name="", value="", *, guards=None):
        try:
            return self._request(process_id, operation, name, value, guards or {})
        except _InvokeUncertain:
            raise
        except DesktopError as exc:
            if operation == "invoke":
                raise DesktopNotInvoked(str(exc)) from exc
            raise

    def read_many(self, process_id, selectors, *, guards=None):
        """Read several controls after one guarded scan of the cloud desktop."""
        if not selectors or len(selectors) > 8 or not all(isinstance(item, str) and item for item in selectors):
            raise DesktopError("Expected one to eight exact read selectors.")
        return self._request(process_id, "read_many", "", "", guards or {}, tuple(selectors))

    def status_controls(self, process_id, names):
        """Read only the named controls needed for a login observation."""
        catalog = []
        with ExitStack() as refs:
            desktop = self._own(refs, self.desktop(0))
            if not desktop:
                raise DesktopError("The AT-SPI desktop is unavailable.")
            pending = deque(node for node in self._children(refs, desktop)
                            if self._call(self.process, node) == process_id)
            visited = 0
            while pending:
                node = pending.popleft()
                visited += 1
                name = self._string(self.control_name, node)
                if name in names:
                    catalog.append({"name": name, "role": self._string(self.role, node)})
                for child in self._children(refs, node):
                    if self._call(self.process, child) != process_id:
                        continue
                    if visited + len(pending) >= self.scan_limit:
                        return {"complete": False, "catalog": catalog}
                    pending.append(child)
        return {"complete": True, "catalog": catalog}

    def _request(self, process_id, operation, name, value, guards, reads=()):
        inspecting = operation in {"probe", "catalog"}
        selectors = (*reads, *guards) if reads else (name, *guards)
        needs_id = operation == "catalog" or any(selector.startswith("id:") for selector in selectors)
        needs_class = any(selector.startswith("class:") for selector in selectors)
        needs_name = operation == "catalog" or any(
            selector and not selector.startswith(("id:", "class:")) for selector in selectors)
        with ExitStack() as refs:
            desktop = self._own(refs, self.desktop(0))
            if not desktop:
                raise DesktopError("The AT-SPI desktop is unavailable.")
            roots = [node for node in self._children(refs, desktop)
                     if self._call(self.process, node) == process_id]
            pending = deque(roots)
            roles = Counter()
            patterns = dict(value=0, text=0, invoke=0)
            catalog = []
            matches = []
            read_matches = {selector: [] for selector in reads}
            guard_matches = {selector: [] for selector in guards}
            visited = 0
            truncated = False
            while pending and visited < self.scan_limit:
                node = pending.popleft()
                if self._call(self.process, node) != process_id:
                    continue
                visited += 1
                label = self._string(self.control_name, node) if needs_name else ""
                try:
                    access_id = (self._string(self.control_id, node) or self._public_attribute(node, b"id")) if needs_id else ""
                    classes = self._public_attribute(node, b"class").split() if needs_class else ()
                except DesktopError:
                    if not inspecting:
                        raise
                    access_id = ""
                    classes = ()
                if inspecting:
                    role = self._string(self.role, node)
                    roles[role] += 1
                    abilities = {
                        "value": bool(self._own(refs, self.edit(node))),
                        "text": bool(self._own(refs, self.text(node))),
                        "invoke": bool(self._own(refs, self.action(node))),
                    }
                    for key, available in abilities.items():
                        patterns[key] += available
                    if operation == "catalog" and (label or access_id):
                        catalog.append(dict(role=role, name=label, id=access_id, **abilities))
                elif reads:
                    for selector, nodes in read_matches.items():
                        if self._matches(selector, label, access_id, classes):
                            nodes.append(node)
                elif self._matches(name, label, access_id, classes):
                    supported = {"invoke": self.action, "write": self.edit}.get(operation)
                    if supported is None or self._own(refs, supported(node)):
                        matches.append(node)
                for selector, nodes in guard_matches.items():
                    if self._matches(selector, label, access_id, classes):
                        nodes.append(node)
                for child in self._children(refs, node):
                    if visited + len(pending) >= self.scan_limit:
                        truncated = True
                        break
                    pending.append(child)
            complete = not pending and not truncated
            if inspecting:
                return {"roots": len(roots), "controls": visited, "roles": dict(roles),
                        "complete": complete, "patterns": patterns,
                        "catalog": catalog if operation == "catalog" else None}
            if not complete:
                raise DesktopError("The accessible tree exceeded the scan limit.")
            if (reads and any(len(nodes) != 1 for nodes in read_matches.values())) or (not reads and len(matches) != 1):
                raise DesktopError("The named control is missing or ambiguous.")
            targets = [nodes[0] for nodes in read_matches.values()] if reads else matches
            window = self._window(refs, targets[0]) if guards else None
            if guards and (not window or any(self._window(refs, target) != window for target in targets[1:])):
                raise DesktopError("The requested controls do not belong to one verified window.")
            resolved = {}
            for selector, expected in guards.items():
                nodes = guard_matches[selector]
                if len(nodes) != 1:
                    raise DesktopError("The account or target could not be verified.")
                if self._window(refs, nodes[0]) != window:
                    raise DesktopError("A guard belongs to a different window.")
                if (operation in {"write", "invoke"} and nodes[0] == matches[0]
                        and not (operation == "write" and selector == name)):
                    raise DesktopError("Cannot act on a guard control.")
                if nodes[0] in resolved:
                    raise DesktopError("Guard selectors resolve to the same control.")
                resolved[nodes[0]] = expected
            self._verify_guards(refs, resolved)
            if reads:
                values = tuple(self._read_node(refs, read_matches[selector][0]) for selector in reads)
                self._verify_guards(refs, resolved)
                return values
            observed = self._operate(refs, matches[0], operation, value)
            if operation == "read":
                self._verify_guards(refs, resolved)
            return observed

    def _window(self, refs, node):
        for _ in range(80):
            if not node:
                break
            if self._string(self.role, node) in {"frame", "dialog", "window"}:
                return node
            node = self._own(refs, self._call(self.parent, node))
        return None

    def _verify_guards(self, refs, resolved):
        for node, expected in resolved.items():
            if self._read_node(refs, node) != expected:
                raise DesktopError("The account or target could not be verified.")

    @staticmethod
    def _matches(selector, label, access_id, classes=()):
        if selector.startswith("id:"):
            return bool(access_id) and access_id == selector[3:]
        if selector.startswith("class:"):
            return selector[6:] in classes
        if selector.startswith("name:"):
            selector = selector[5:]
        return label == selector

    def _read_node(self, refs, node):
        interface = self._own(refs, self.text(node))
        if interface:
            value = self._read_text(interface)
            if value == "\ufffc" and "ExEditor-qq-msg-editor" in self._public_attribute(node, b"class").split():
                # QQ exposes a single plain-text draft as an embedded paragraph.
                if self._call(self.child_count, node) == 1:
                    paragraph = self._own(refs, self._call(self.child_at, node, 0))
                    if paragraph and self._string(self.role, paragraph) == "paragraph":
                        plain_text = self._own(refs, self.text(paragraph))
                        if plain_text:
                            value = self._read_text(plain_text)
        else:
            value = self._string(self.control_name, node)
        if len(value) > MAX_VALUE:
            raise DesktopError("The accessible value exceeds the read limit.")
        return value

    def _read_text(self, interface):
        count = self._call(self.text_count, interface)
        if not 0 <= count <= MAX_VALUE:
            raise DesktopError("The accessible value exceeds the read limit.")
        value = self._string(self.read, interface, 0, count)
        if len(value) != count:
            raise DesktopError("The accessible text changed during the read.")
        return value

    def write_qq_editor(self, refs, node, pid, value, check_scope):
        if self._own(refs, self.edit(node)):
            check_scope()
            if self._read_node(refs, node).strip():
                raise DesktopError("The QQ editor contains an unsent draft.")
            self._operate(refs, node, "write", value)
            return

        from .x11_text import _require_private_display, paste_text
        _require_private_display()
        states = self._own(refs, self.states(node))
        if not states or not all(self.has_state(states, flag) for flag in (ATSPI_STATE_EDITABLE, ATSPI_STATE_ENABLED)):
            raise DesktopError("The QQ editor cannot accept text.")
        component = self._own(refs, bind(self.api, "atspi_accessible_get_component_iface", P, P)(node))
        if not component or not self._call(bind(self.api, "atspi_component_grab_focus", I, P, E), component):
            raise DesktopError("The scoped QQ editor could not take focus.")

        def verified_focus():
            check_scope()
            current = self._own(refs, self.states(node))
            return bool(current and self.has_state(current, ATSPI_STATE_FOCUSED)
                        and not self._read_node(refs, node).strip())

        paste_text(pid, value, verified_focus)
        deadline = time.monotonic() + 0.8
        while self._read_node(refs, node) != value:
            if time.monotonic() >= deadline:
                raise DesktopError("The QQ pasted draft did not match the intended text.")
            time.sleep(0.08)

    def _operate(self, refs, node, operation, value):
        if operation == "read":
            return self._read_node(refs, node)
        states = self._own(refs, self.states(node))
        if not states or not self.has_state(states, ATSPI_STATE_ENABLED):
            raise DesktopError("The control is disabled.")
        if operation == "write":
            interface = self._own(refs, self.edit(node))
            if not interface or not self.has_state(states, ATSPI_STATE_EDITABLE):
                raise DesktopError("The control is read-only.")
            if self._call(self.write, interface, value.encode("utf-8")):
                return None
        elif operation == "invoke":
            interface = self._own(refs, self.action(node))
            if interface:
                matches = [index for index in range(self._call(self.action_count, interface))
                           if self._string(self.action_name, interface, index) in {"click", "press", "activate"}]
                if len(matches) == 1:
                    try:
                        if self._call(self.invoke, interface, matches[0]):
                            return None
                    except DesktopError as exc:
                        raise _InvokeUncertain(str(exc)) from exc
                    raise _InvokeUncertain("The provider did not confirm the requested action.")
        raise DesktopError("The requested control action was unavailable or failed.")
