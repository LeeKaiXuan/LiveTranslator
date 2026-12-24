"""Look of the launcher: colors, fonts and ttk styles.

The colors are those of the Chrome extension's popup (chrome_extension/popup.html).
"""

from __future__ import annotations

import ctypes
import tkinter as tk
from tkinter import ttk
from typing import Optional

from PIL import Image, ImageDraw, ImageTk

SIDE = "#181825"  # sidebar and title bar
BASE = "#1e1e2e"
FIELD = "#28283a"
SURFACE = "#313244"  # buttons, selection
RAISED = "#45475a"  # borders, hover
TEXT = "#cdd6f4"
MUTED = "#a6adc8"
FAINT = "#6c7086"  # disabled
BLUE = "#89b4fa"
GREEN = "#a6e3a1"
RED = "#f38ba8"
YELLOW = "#f9e2af"

FONT = ("Segoe UI", 10)
FONT_SMALL = ("Segoe UI", 9)
FONT_STRONG = ("Segoe UI Semibold", 10)
FONT_SECTION = ("Segoe UI Semibold", 11)
FONT_TITLE = ("Segoe UI Semibold", 18)

RADIUS = 6
_SMOOTH = 4  # images are drawn this much larger, then scaled down

_scale = 1.0


def px(length: float) -> int:
    """Pixels on this screen for a length at 100% display scaling."""
    return round(length * _scale)


def use_real_pixels() -> None:
    """Draw sharply on scaled displays. Call before creating the window."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass


def rounded(
    width: int, height: int, fill: str, border: Optional[str] = None, radius: Optional[int] = None
) -> ImageTk.PhotoImage:
    """A filled rounded rectangle, transparent outside its corners."""
    s = _SMOOTH
    radius = px(RADIUS) if radius is None else radius
    image = Image.new("RGBA", (width * s, height * s))
    ImageDraw.Draw(image).rounded_rectangle(
        (0, 0, width * s - 1, height * s - 1), radius * s, fill,
        border, px(1) * s if border else 0,
    )
    return ImageTk.PhotoImage(image.resize((width, height), Image.LANCZOS))


def dot(color: str) -> ImageTk.PhotoImage:
    size = px(8)
    return rounded(size, size, color, radius=size // 2)


def _drawing(width: int, height: int, draw) -> ImageTk.PhotoImage:
    """draw(canvas, s) paints in units of s = one pixel at 100% scaling."""
    s = _scale * _SMOOTH
    image = Image.new("RGBA", (px(width) * _SMOOTH, px(height) * _SMOOTH))
    draw(ImageDraw.Draw(image), s)
    return ImageTk.PhotoImage(image.resize((px(width), px(height)), Image.LANCZOS))


def _chevron(color: str, width: int, height: int, up: bool = False) -> ImageTk.PhotoImage:
    def draw(d, s):
        x, y, r = width / 2, height / 2, 3.5
        rise = -r / 2 if up else r / 2
        points = [(x - r, y - rise), (x, y + rise), (x + r, y - rise)]
        d.line([(a * s, b * s) for a, b in points], color, round(1.4 * s), joint="curve")
    return _drawing(width, height, draw)


def _switch(on: bool, track: str, knob: str) -> ImageTk.PhotoImage:
    def draw(d, s):
        d.rounded_rectangle((0, 0, 36 * s - 1, 20 * s - 1), 10 * s, track)
        x = 26 if on else 10
        d.ellipse(((x - 6) * s, 4 * s, (x + 6) * s, 16 * s), knob)
    return _drawing(36, 20, draw)


def _radio(ring: str, inner: Optional[str]) -> ImageTk.PhotoImage:
    def draw(d, s):
        d.ellipse((s, s, 17 * s, 17 * s), FIELD, ring, round(1.6 * s))
        if inner:
            d.ellipse((5 * s, 5 * s, 13 * s, 13 * s), inner)
    return _drawing(18, 18, draw)


def _slider(color: str) -> ImageTk.PhotoImage:
    return _drawing(16, 16, lambda d, s: d.ellipse((s, s, 15 * s, 15 * s), color))


def dark_title_bar(root: tk.Tk) -> None:
    """Color the title bar like the sidebar (Windows 11; ignored elsewhere)."""
    root.update_idletasks()
    try:
        hwnd = ctypes.c_void_p(ctypes.windll.user32.GetParent(ctypes.c_void_p(root.winfo_id())))
        dark_mode, caption, text = 20, 35, 36
        for attribute, value in (
            (dark_mode, 1), (caption, _colorref(SIDE)), (text, _colorref(TEXT))
        ):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attribute, ctypes.byref(ctypes.c_int(value)), 4
            )
    except (AttributeError, OSError):
        pass


def _colorref(color: str) -> int:
    return int(color[5:7] + color[3:5] + color[1:3], 16)


def text_options() -> dict:
    """Options that make a tk.Text or tk.Listbox, in a FieldBox, match the ttk fields."""
    return {
        "background": FIELD, "foreground": TEXT,
        "selectbackground": RAISED, "selectforeground": TEXT,
        "highlightthickness": 0, "borderwidth": 0, "relief": tk.FLAT,
    }


def apply(root: tk.Tk) -> None:
    """Set up the styles. Call before creating other widgets."""
    global _scale
    _scale = root.winfo_fpixels("1i") / 96
    root.configure(background=BASE)

    style = ttk.Style(root)
    style.theme_use("clam")
    images = root._theme_images = []  # Tk does not keep them alive

    def element(name: str, default, *states, **options) -> None:
        images.append(default)
        images.extend(image for *_, image in states)
        style.element_create(name, "image", default, *states, **options)

    # The middle of an image is repeated to fill the widget. That is slow for
    # small images, so these are about as large as the widgets.
    def box(fill: str, border: Optional[str] = None) -> ImageTk.PhotoImage:
        return rounded(px(300), px(40), fill, border)

    edge = px(RADIUS) + 1
    box_options = {"border": edge, "width": 2 * edge, "height": 2 * edge, "sticky": "nsew"}

    style.configure(
        ".", background=BASE, foreground=TEXT, font=FONT, borderwidth=0, focuscolor=BLUE,
        insertcolor=TEXT, insertwidth=px(1),
        selectbackground=RAISED, selectforeground=TEXT,
    )
    style.map(".", foreground=[("disabled", FAINT)])
    style.configure("Side.TFrame", background=SIDE)
    style.configure("Side.TLabel", background=SIDE)
    style.configure("SideMuted.TLabel", background=SIDE, foreground=MUTED, font=FONT_SMALL)
    style.configure("SideTitle.TLabel", background=SIDE, font=FONT_SECTION)
    style.configure("Muted.TLabel", foreground=MUTED, font=FONT_SMALL)
    style.configure("Section.TLabel", font=FONT_SECTION)
    style.configure("Title.TLabel", font=FONT_TITLE)

    # Buttons: name, fill, hover, text
    for name, fill, hover, text in (
        ("", SURFACE, RAISED, TEXT),
        ("Start.", GREEN, "#bcebb8", SIDE),
        ("Stop.", SURFACE, RAISED, RED),
        ("Apply.", BLUE, "#a7c7fb", SIDE),
    ):
        element(
            f"{name}Round.button", box(fill),
            ("disabled", box(FIELD)), ("pressed", box(fill)), ("active", box(hover)),
            ("focus", box(fill, TEXT)),
            **box_options,
        )
        style.layout(f"{name}TButton", [(f"{name}Round.button", {"sticky": "nsew", "children": [
            ("Button.padding", {"sticky": "nsew", "children": [
                ("Button.label", {"sticky": ""})]})]})])
        style.configure(
            f"{name}TButton", foreground=text, anchor=tk.CENTER, padding=(px(14), px(4)),
            font=FONT_STRONG if name else FONT,
        )
        style.map(f"{name}TButton", background=[])  # clam's would show at the corners
    style.configure("Side.TButton", background=SIDE)

    # Entry, combobox, spinbox
    element(
        "Round.field", box(FIELD, RAISED),
        ("disabled", box(BASE, SURFACE)), ("focus", box(FIELD, BLUE)),
        **box_options,
    )
    element("Round.downarrow", _chevron(MUTED, 24, 20))
    element("Round.Spinbox.uparrow", _chevron(MUTED, 22, 12, up=True),
            ("active", _chevron(TEXT, 22, 12, up=True)))
    element("Round.Spinbox.downarrow", _chevron(MUTED, 22, 12), ("active", _chevron(TEXT, 22, 12)))

    def field(widget: str, *arrows) -> list:
        return [("Round.field", {"sticky": "nsew", "children": [
            *arrows,
            (f"{widget}.padding", {"sticky": "nsew", "expand": True, "children": [
                (f"{widget}.textarea", {"sticky": "nsew"})]})]})]

    style.layout("TEntry", field("Entry"))
    style.layout("TCombobox", field(
        "Combobox", ("Round.downarrow", {"side": "right", "sticky": ""})))
    style.layout("TSpinbox", field("Spinbox", ("null", {"side": "right", "sticky": "", "children": [
        ("Round.Spinbox.uparrow", {"side": "top"}),
        ("Round.Spinbox.downarrow", {"side": "bottom"})]})))
    for widget in ("TEntry", "TCombobox", "TSpinbox"):
        style.configure(widget, padding=(px(8), px(3)))
    style.configure("Side.TEntry", background=SIDE)
    # A read-only choice should not look like selected text
    style.map("TCombobox", selectbackground=[("readonly", FIELD)])
    for option, value in (
        ("background", FIELD), ("foreground", TEXT), ("font", FONT), ("borderWidth", 0),
        ("selectBackground", RAISED), ("selectForeground", TEXT),
    ):
        root.option_add(f"*TCombobox*Listbox.{option}", value)

    # On/off switch and choice
    element(
        "Switch.indicator", _switch(False, RAISED, MUTED),
        ("selected", "focus", _switch(True, BLUE, TEXT)),
        ("selected", _switch(True, BLUE, SIDE)),
        ("focus", _switch(False, RAISED, TEXT)),
    )
    style.layout("TCheckbutton", [("Switch.indicator", {"side": "left", "sticky": ""})])
    element(
        "Choice.indicator", _radio(FAINT, None),
        ("disabled", _radio(SURFACE, None)),
        ("selected", _radio(BLUE, BLUE)),
        ("focus", _radio(TEXT, None)), ("active", _radio(MUTED, None)),
    )
    style.layout("TRadiobutton", [("Radiobutton.padding", {"sticky": "nsew", "children": [
        ("Choice.indicator", {"side": "left", "sticky": ""}),
        ("Radiobutton.label", {"side": "left", "sticky": "w"})]})])
    style.configure("TRadiobutton", padding=(0, px(5)))
    style.map("TRadiobutton", background=[], foreground=[("disabled", FAINT)])

    # Slider
    def track(d, s):
        d.rounded_rectangle((0, 6 * s, 300 * s, 10 * s), 2 * s, RAISED)
    element("Round.Scale.trough", _drawing(300, 16, track),
            border=(px(4), 0), width=px(60), sticky="ew")
    element("Round.Scale.slider", _slider(BLUE), ("focus", _slider(TEXT)),
            ("active", _slider("#a7c7fb")))
    style.layout("Horizontal.TScale", [("Round.Scale.trough", {"sticky": "ew", "children": [
        ("Round.Scale.slider", {"side": "left", "sticky": ""})]})])

    # Scrollbar: only a thumb
    def thumb(color: str) -> ImageTk.PhotoImage:
        return rounded(px(8), px(300), color, radius=px(4))
    element("Round.Scrollbar.trough", _drawing(8, 300, lambda d, s: None),
            height=px(28), sticky="ns")
    element("Round.Scrollbar.thumb", thumb(RAISED), ("active", thumb(FAINT)),
            border=(0, px(5)), height=px(28), sticky="ns")
    style.layout("Vertical.TScrollbar", [("Round.Scrollbar.trough", {"sticky": "ns", "children": [
        ("Round.Scrollbar.thumb", {"expand": True, "sticky": "nsew"})]})])
    style.configure("Field.Vertical.TScrollbar", background=FIELD)
