"""GTK test application for exercising real AT-SPI calls with synthetic text."""

import ctypes as c

from .linux import I, P, bind


def main():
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
    field(b"Account", b"test-account", False)
    field(b"Target", b"test-target", False)
    field(b"Ambiguous", b"first", True)
    field(b"Ambiguous", b"second", True)
    history = bind(gtk, "gtk_text_view_new", P)()
    set_name(accessible(history), b"History")
    bind(gtk, "gtk_text_view_set_editable", None, P, I)(history, False)
    buffer = bind(gtk, "gtk_text_view_get_buffer", P, P)(history)
    set_buffer = bind(gtk, "gtk_text_buffer_set_text", None, P, S, I)
    records = [b"previous event"]
    set_buffer(buffer, records[0], -1)
    pack(box, history, 1, 1, 0)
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
        set_text(result, get_text(entry))
        set_text(count, str(clicks).encode("ascii"))

    @on_click
    def send(_button, _data):
        records.append(get_text(entry))
        set_buffer(buffer, b"\n".join(records), -1)

    @on_click
    def finish(_button, _data):
        records.append(b"")
        set_buffer(buffer, b"\n".join(records), -1)

    connect = bind(gobject, "g_signal_connect_data", c.c_ulong, P, S, on_click, P, P, I)
    connect(button, b"clicked", apply, None, None, 0)
    connect(send_button, b"clicked", send, None, None, 0)
    connect(finish_button, b"clicked", finish, None, None, 0)
    bind(gtk, "gtk_widget_show_all", None, P)(window)
    bind(gtk, "gtk_main", None)()


if __name__ == "__main__":
    main()
