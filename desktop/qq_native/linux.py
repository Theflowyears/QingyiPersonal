"""AT-SPI driver using the desktop's native shared library."""

from collections import Counter, deque
from contextlib import ExitStack
import ctypes as c
import os

from .driver import DesktopError, DesktopNotInvoked, MAX_NODES, MAX_VALUE


P = c.c_void_p
I = c.c_int
U = c.c_uint
E = c.POINTER(P)
ATSPI_STATE_EDITABLE = 7
ATSPI_STATE_ENABLED = 8


class _InvokeUncertain(DesktopError):
    pass


def bind(library, name, result, *args):
    method = getattr(library, name)
    method.restype = result
    method.argtypes = args
    return method


class LinuxDriver:
    name = "linux-at-spi"

    def __init__(self):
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
        self.process = bind(self.api, "atspi_accessible_get_process_id", U, P, E)
        self.control_name = bind(self.api, "atspi_accessible_get_name", P, P, E)
        self.control_id = bind(self.api, "atspi_accessible_get_accessible_id", P, P, E)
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

    def _request(self, process_id, operation, name, value, guards):
        inspecting = operation in {"probe", "catalog"}
        needs_id = operation == "catalog" or any(
            selector.startswith("id:") for selector in [name, *guards])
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
            guard_matches = {selector: [] for selector in guards}
            visited = 0
            truncated = False
            while pending and visited < MAX_NODES:
                node = pending.popleft()
                if self._call(self.process, node) != process_id:
                    continue
                visited += 1
                role = self._string(self.role, node)
                roles[role] += 1
                label = self._string(self.control_name, node) if operation != "probe" else ""
                try:
                    access_id = self._string(self.control_id, node) if needs_id else ""
                except DesktopError:
                    if not inspecting:
                        raise
                    access_id = ""
                if inspecting:
                    abilities = {
                        "value": bool(self._own(refs, self.edit(node))),
                        "text": bool(self._own(refs, self.text(node))),
                        "invoke": bool(self._own(refs, self.action(node))),
                    }
                    for key, available in abilities.items():
                        patterns[key] += available
                    if operation == "catalog" and (label or access_id):
                        catalog.append(dict(role=role, name=label, id=access_id, **abilities))
                elif self._matches(name, label, access_id):
                    supported = {"invoke": self.action, "write": self.edit}.get(operation)
                    if supported is None or self._own(refs, supported(node)):
                        matches.append(node)
                for selector, nodes in guard_matches.items():
                    if self._matches(selector, label, access_id):
                        nodes.append(node)
                for child in self._children(refs, node):
                    if visited + len(pending) >= MAX_NODES:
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
            if len(matches) != 1:
                raise DesktopError("The named control is missing or ambiguous.")
            resolved = {}
            for selector, expected in guards.items():
                nodes = guard_matches[selector]
                if len(nodes) != 1:
                    raise DesktopError("The account or target could not be verified.")
                if operation != "read" and nodes[0] == matches[0]:
                    raise DesktopError("Cannot act on a guard control.")
                if nodes[0] in resolved:
                    raise DesktopError("Guard selectors resolve to the same control.")
                resolved[nodes[0]] = expected
            self._verify_guards(refs, resolved)
            observed = self._operate(refs, matches[0], operation, value)
            if operation == "read":
                self._verify_guards(refs, resolved)
            return observed

    def _verify_guards(self, refs, resolved):
        for node, expected in resolved.items():
            if self._read_node(refs, node) != expected:
                raise DesktopError("The account or target could not be verified.")

    @staticmethod
    def _matches(selector, label, access_id):
        if selector.startswith("id:"):
            return bool(access_id) and access_id == selector[3:]
        if selector.startswith("name:"):
            selector = selector[5:]
        return label == selector

    def _read_node(self, refs, node):
        interface = self._own(refs, self.text(node))
        if interface:
            count = self._call(self.text_count, interface)
            if not 0 <= count <= MAX_VALUE:
                raise DesktopError("The accessible value exceeds the read limit.")
            value = self._string(self.read, interface, 0, count)
            if len(value) != count:
                raise DesktopError("The accessible text changed during the read.")
        else:
            value = self._string(self.control_name, node)
        if len(value) > MAX_VALUE:
            raise DesktopError("The accessible value exceeds the read limit.")
        return value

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
