"""GTK test application for exercising real AT-SPI calls with synthetic text."""

import ctypes as c
import os
import sys

from .linux import I, P, bind


def main(transport=False, space=False):
    gtk = c.CDLL("libgtk-3.so.0")
    atk = c.CDLL("libatk-1.0.so.0")
    gobject = c.CDLL("libgobject-2.0.so.0")
    S = c.c_char_p
    on_click = c.CFUNCTYPE(None, P, P)

    if not bind(gtk, "gtk_init_check", I, P, P)(None, None):
        raise RuntimeError("Could not open the Linux test display.")
    window = bind(gtk, "gtk_window_new", P, I)(0)
    bind(gtk, "gtk_window_set_title", None, P, S)(window, b"QQ native driver test fixture")
    bind(gtk, "gtk_window_set_default_size", None, P, I, I)(window, 420, 460)
    box = bind(gtk, "gtk_box_new", P, I, I)(1, 4)
    bind(gtk, "gtk_container_add", None, P, P)(window, box)
    pack = bind(gtk, "gtk_box_pack_start", None, P, P, I, I, c.c_uint)
    set_name = bind(atk, "atk_object_set_name", None, P, S)
    accessible = bind(gtk, "gtk_widget_get_accessible", P, P)
    new_entry = bind(gtk, "gtk_entry_new", P)
    set_text = bind(gtk, "gtk_entry_set_text", None, P, S)
    get_text = bind(gtk, "gtk_entry_get_text", S, P)
    set_editable = bind(gtk, "gtk_editable_set_editable", None, P, I)

    def field(name, text, editable):
        widget = new_entry()
        set_name(accessible(widget), name)
        set_text(widget, text)
        set_editable(widget, editable)
        pack(box, widget, 0, 0, 0)
        return widget

    entry = field(b"Input", b"", True)
    result = field(b"Result", b"initial", False)
    count = field(b"Apply count", b"0", False)
    field(b"Account", b"80001" if transport or space else b"test-account", False)
    target = field(b"Target", b"80001" if space else b"80002" if transport else b"test-target", False)
    if space:
        field(b"Owner", b"80001", False)
        audience = field(b"Audience", "仅自己可见".encode(), False)
    field(b"Ambiguous", b"first", True)
    field(b"Ambiguous", b"second", True)
    history = bind(gtk, "gtk_text_view_new", P)()
    set_name(accessible(history), b"History")
    bind(gtk, "gtk_text_view_set_editable", None, P, I)(history, False)
    buffer = bind(gtk, "gtk_text_view_get_buffer", P, P)(history)
    set_buffer = bind(gtk, "gtk_text_buffer_set_text", None, P, S, I)
    records = [b"Peer: baseline" if transport else b"previous event"]
    set_buffer(buffer, records[0], -1)
    pack(box, history, 1, 1, 0)
    if transport:
        author_box = bind(gtk, "gtk_text_view_new", P)()
        set_name(accessible(author_box), b"Authors")
        bind(gtk, "gtk_text_view_set_editable", None, P, I)(author_box, False)
        author_buffer = bind(gtk, "gtk_text_view_get_buffer", P, P)(author_box)
        authors = [b"80002"]
        set_buffer(author_buffer, authors[0], -1)
        pack(box, author_box, 1, 1, 0)
    new_button = bind(gtk, "gtk_button_new_with_label", P, S)
    button = new_button(b"Apply")
    send_button = new_button(b"Send")
    finish_button = new_button(b"Finish history line")
    pack(box, button, 0, 0, 0)
    pack(box, send_button, 0, 0, 0)
    pack(box, finish_button, 0, 0, 0)
    clicks = 0

    @on_click
    def apply(_button, _data):
        nonlocal clicks
        clicks += 1
        value = get_text(entry)
        if space:
            value = get_text(audience) + b"\t" + value
        set_text(result, value)
        set_text(count, str(clicks).encode("ascii"))

    @on_click
    def send(_button, _data):
        if space:
            records.insert(0, get_text(audience) + b"\t" + get_text(entry))
            set_text(entry, b"")
        else:
            records.append((b"Self: " if transport else b"") + get_text(entry))
        set_buffer(buffer, b"\n".join(records), -1)
        if transport:
            authors.append(b"80001")
            set_buffer(author_buffer, b"\n".join(authors), -1)

    @on_click
    def finish(_button, _data):
        records.append(b"")
        set_buffer(buffer, b"\n".join(records), -1)

    connect = bind(gobject, "g_signal_connect_data", c.c_ulong, P, S, on_click, P, P, I)
    connect(button, b"clicked", apply, None, None, 0)
    connect(send_button, b"clicked", send, None, None, 0)
    connect(finish_button, b"clicked", finish, None, None, 0)
    if space:
        public = new_button(b"Select fixture public audience")
        private = new_button(b"Select fixture self-only audience")
        edit = new_button(b"Open fixture owned post")
        picker = new_button("可见范围".encode())
        self_only = new_button("仅自己可见".encode())
        bind(gtk, "gtk_widget_set_no_show_all", None, P, I)(self_only, 1)
        for control in (public, private, edit, picker, self_only):
            pack(box, control, 0, 0, 0)

        @on_click
        def choose_public(_button, _data):
            set_text(audience, "好友可见".encode())

        @on_click
        def choose_private(_button, _data):
            set_text(audience, "仅自己可见".encode())

        @on_click
        def open_post(_button, _data):
            set_text(target, b"fixture-post-1")

        @on_click
        def open_audience(_button, _data):
            bind(gtk, "gtk_widget_show", None, P)(self_only)

        @on_click
        def select_self_only(_button, _data):
            set_text(audience, "仅自己可见".encode())
            bind(gtk, "gtk_widget_hide", None, P)(self_only)

        connect(public, b"clicked", choose_public, None, None, 0)
        connect(private, b"clicked", choose_private, None, None, 0)
        connect(edit, b"clicked", open_post, None, None, 0)
        connect(picker, b"clicked", open_audience, None, None, 0)
        connect(self_only, b"clicked", select_self_only, None, None, 0)
    if transport:
        incoming = new_button(b"Inject peer message")
        group = new_button(b"Switch to fixture group")
        pack(box, incoming, 0, 0, 0)
        pack(box, group, 0, 0, 0)

        @on_click
        def inject(_button, _data):
            records.append(b"Peer: inbound " + get_text(target))
            authors.append(b"80002")
            set_buffer(buffer, b"\n".join(records), -1)
            set_buffer(author_buffer, b"\n".join(authors), -1)

        @on_click
        def switch(_button, _data):
            set_text(target, b"80003")
            records[:] = [b"Peer: group baseline"]
            authors[:] = [b"80002"]
            set_buffer(buffer, records[0], -1)
            set_buffer(author_buffer, authors[0], -1)

        connect(incoming, b"clicked", inject, None, None, 0)
        connect(group, b"clicked", switch, None, None, 0)
    bind(gtk, "gtk_widget_show_all", None, P)(window)
    if space:
        decoy = bind(gtk, "gtk_window_new", P, I)(0)
        bind(gtk, "gtk_window_set_title", None, P, S)(decoy, b"Separate fixture surface")
        foreign = new_entry()
        set_name(accessible(foreign), b"Foreign account")
        set_text(foreign, b"80001")
        set_editable(foreign, False)
        bind(gtk, "gtk_container_add", None, P, P)(decoy, foreign)
        bind(gtk, "gtk_widget_show_all", None, P)(decoy)
    if os.getenv("QQ_NATIVE_VERIFY_PASTE") == "1":
        bind(gtk, "gtk_widget_grab_focus", None, P)(entry)
        bind(gtk, "gtk_window_present", None, P)(window)
    bind(gtk, "gtk_main", None)()


if __name__ == "__main__":
    main("--transport" in sys.argv[1:], "--space" in sys.argv[1:])
