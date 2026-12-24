"""Widgets of the launcher that ttk does not have."""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk
from typing import Callable, NamedTuple, Optional

from PIL import Image, ImageOps, ImageTk

from core.config import DisplayConfig
from ui import theme
from ui.theme import px


def shorten(text: str, font: tkfont.Font, width: int) -> str:
    """text, cut to fit in width pixels."""
    if font.measure(text) <= width:
        return text
    while text and font.measure(text + "…") > width:
        text = text[:-1]
    return text.rstrip() + "…"


def wrap(label: ttk.Label) -> None:
    """Break the text of label into lines where the space for it ends."""
    def update(event: tk.Event) -> None:
        if event.width > px(100):  # less is a page that is not laid out yet
            label.configure(wraplength=event.width)
    label.bind("<Configure>", update)


def add_scrollbar(widget: tk.Widget, parent: tk.Misc, style: str = "Vertical.TScrollbar") -> None:
    """A scrollbar for column 1 of parent, hidden while everything fits."""
    # Its room stays reserved: if hiding it made wrapped text wider, and so
    # shorter, it could show and hide forever
    parent.columnconfigure(1, minsize=px(12))
    bar = ttk.Scrollbar(parent, orient=tk.VERTICAL, command=widget.yview, style=style)

    def update(first: str, last: str) -> None:
        if float(first) <= 0 and float(last) >= 1:
            bar.grid_remove()
        else:
            bar.grid()
        bar.set(first, last)

    bar.grid(row=0, column=1, sticky=(tk.N, tk.S, tk.E))
    widget.configure(yscrollcommand=update)


class FieldBox(tk.Frame):
    """The border around a tk.Text or tk.Listbox and its scrollbar."""

    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent, background=theme.FIELD, highlightthickness=px(1),
                         highlightbackground=theme.RAISED)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)

    def hold(self, widget: tk.Widget) -> None:
        widget.grid(row=0, column=0, sticky=tk.NSEW)
        add_scrollbar(widget, self, "Field.Vertical.TScrollbar")
        widget.bind("<FocusIn>", lambda _e: self.configure(highlightbackground=theme.BLUE))
        widget.bind("<FocusOut>", lambda _e: self.configure(highlightbackground=theme.RAISED))


class ScrollPage(ttk.Frame):
    """A page that scrolls when its content, put in .body, does not fit."""

    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        canvas = self._canvas = tk.Canvas(self, background=theme.BASE, highlightthickness=0)
        canvas.grid(row=0, column=0, sticky=tk.NSEW)
        add_scrollbar(canvas, self)
        self.body = ttk.Frame(canvas, padding=(0, 0, px(4), px(16)))
        self._window: Optional[int] = None
        canvas.bind("<Configure>", self._on_configure)
        self.body.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))

    def _on_configure(self, event: tk.Event) -> None:
        # Added only now, because laying out the pages that are never opened
        # would make switching between configs slow
        if self._window is None:
            self._window = self._canvas.create_window((0, 0), window=self.body, anchor=tk.NW)
        self._canvas.itemconfigure(self._window, width=event.width)

    def bind_wheel(self) -> None:
        """Scroll with the wheel anywhere on the page. Call once it is filled."""
        tag = f"Wheel{self}"
        self.bind_class(tag, "<MouseWheel>", self._on_wheel)
        pending = [self._canvas]
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            if not isinstance(widget, (tk.Text, tk.Listbox)):  # these scroll themselves
                widget.bindtags((tag, *widget.bindtags()))

    def _on_wheel(self, event: tk.Event) -> str:
        if self._canvas.yview() != (0.0, 1.0):
            self._canvas.yview_scroll(-event.delta // 40, "units")
        return "break"  # or the wheel would also change the number under the mouse


class SectionTabs(ttk.Frame):
    """Tabs that show, under each title, the current value of that section."""

    def __init__(self, parent: tk.Misc, titles: list[str], on_change: Callable[[int], None]) -> None:
        super().__init__(parent, takefocus=True)
        self._on_change = on_change
        self._font = tkfont.Font(root=self, font=theme.FONT_SMALL)
        self._cells: list[tuple] = []
        self._values = [""] * len(titles)
        self.current = 0
        for index, title in enumerate(titles):
            self.columnconfigure(index, weight=1, uniform="tab")
            cell = tk.Frame(self, background=theme.BASE)
            cell.grid(row=0, column=index, sticky=tk.NSEW)
            name = tk.Label(cell, text=title, font=theme.FONT_STRONG, anchor=tk.W, borderwidth=0)
            name.pack(fill=tk.X, padx=px(10), pady=(px(8), 0))
            value = tk.Label(cell, font=self._font, anchor=tk.W, borderwidth=0, width=1)
            value.pack(fill=tk.X, padx=px(10), pady=(0, px(8)))
            line = tk.Frame(cell, height=px(2))
            line.pack(fill=tk.X)
            self._cells.append((cell, name, value, line))
            for widget in (cell, name, value):
                widget.bind("<Button-1>", lambda _e, i=index: self._click(i))
                widget.bind("<Enter>", lambda _e, i=index: self._paint(hover=i))
                widget.bind("<Leave>", lambda _e: self._paint())
            value.bind("<Configure>", lambda _e, i=index: self._show_value(i))
        self.bind("<Left>", lambda _e: self.select(max(self.current - 1, 0)))
        self.bind("<Right>", lambda _e: self.select(min(self.current + 1, len(titles) - 1)))
        self.bind("<FocusIn>", lambda _e: self._paint())
        self.bind("<FocusOut>", lambda _e: self._paint())
        self._paint()

    def _click(self, index: int) -> None:
        self.focus_set()
        self.select(index)

    def select(self, index: int) -> None:
        self.current = index
        self._paint()
        self._on_change(index)

    def set_values(self, values: list[str]) -> None:
        for index, value in enumerate(values):
            if value != self._values[index]:
                self._values[index] = value
                self._show_value(index)

    def _show_value(self, index: int) -> None:
        label = self._cells[index][2]
        label.configure(text=shorten(self._values[index], self._font, label.winfo_width() - 2))

    def _paint(self, hover: int = -1) -> None:
        focused = self.focus_get() is self
        for index, (cell, name, value, line) in enumerate(self._cells):
            selected = index == self.current
            background = theme.SURFACE if selected else theme.FIELD if index == hover else theme.BASE
            for widget in (cell, name, value):
                widget.configure(background=background)
            name.configure(foreground=theme.BLUE if selected else theme.TEXT)
            value.configure(foreground=theme.MUTED)
            accent = theme.TEXT if focused else theme.BLUE
            line.configure(background=accent if selected else theme.SURFACE)


class Row(NamedTuple):
    """A line of ConfigList."""

    key: str
    name: str
    detail: str
    status: str
    color: str  # of the dot and the status


class ConfigList(tk.Canvas):
    """The configs, each with what it captures and whether it is running."""

    ROW = 54

    def __init__(
        self, parent: tk.Misc, on_select: Callable[[], None], on_open: Callable[[], None]
    ) -> None:
        super().__init__(parent, background=theme.SIDE, highlightthickness=0, takefocus=True)
        self._on_select = on_select
        self._rows: list[Row] = []
        self._hover: Optional[int] = None
        self._images: dict[tuple, object] = {}
        self._name_font = tkfont.Font(root=self, font=theme.FONT_STRONG)
        self._small_font = tkfont.Font(root=self, font=theme.FONT_SMALL)
        self.selected: Optional[str] = None

        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<FocusIn>", lambda _e: self._draw())
        self.bind("<FocusOut>", lambda _e: self._draw())
        self.bind("<Button-1>", self._on_click)
        self.bind("<Double-1>", lambda e: on_open() if self._row_at(e) is not None else None)
        self.bind("<Return>", lambda _e: on_open())
        self.bind("<Motion>", lambda e: self._set_hover(self._row_at(e)))
        self.bind("<Leave>", lambda _e: self._set_hover(None))
        self.bind("<MouseWheel>", self._on_wheel)
        for key, step in (("<Up>", -1), ("<Down>", 1)):
            self.bind(key, lambda _e, s=step: self._move(s))

    def show(self, rows: list[Row]) -> None:
        if rows == self._rows:
            return
        self._rows = rows
        if self._index() is None:
            self.selected = None
        self._draw()

    def select(self, key: str) -> None:
        if key == self.selected:
            return
        self.selected = key
        self._draw()
        self._reveal()
        self._on_select()

    def _index(self) -> Optional[int]:
        return next((i for i, row in enumerate(self._rows) if row.key == self.selected), None)

    def _row_at(self, event: tk.Event) -> Optional[int]:
        index = int(self.canvasy(event.y) // px(self.ROW))
        return index if 0 <= index < len(self._rows) else None

    def _on_click(self, event: tk.Event) -> None:
        self.focus_set()
        index = self._row_at(event)
        if index is not None:
            self.select(self._rows[index].key)

    def _move(self, step: int) -> None:
        index = self._index()
        if self._rows:
            index = 0 if index is None else min(max(index + step, 0), len(self._rows) - 1)
            self.select(self._rows[index].key)

    def _set_hover(self, index: Optional[int]) -> None:
        if index != self._hover:
            self._hover = index
            self._draw()

    def _fits(self) -> bool:
        return len(self._rows) * px(self.ROW) <= self.winfo_height()

    def _on_wheel(self, event: tk.Event) -> None:
        if not self._fits():
            self.yview_scroll(-event.delta // 120, "units")
            self._set_hover(self._row_at(event))

    def _reveal(self) -> None:
        index = self._index()
        if index is None or self._fits():
            return
        total = len(self._rows) * px(self.ROW)
        top, bottom = index * px(self.ROW), (index + 1) * px(self.ROW)
        if top < self.canvasy(0):
            self.yview_moveto(top / total)
        elif bottom > self.canvasy(self.winfo_height()):
            self.yview_moveto((bottom - self.winfo_height()) / total)

    def _image(self, make: Callable, *args):
        key = (make, *args)
        if key not in self._images:
            self._images[key] = make(*args)
        return self._images[key]

    def _draw(self) -> None:
        self.delete("all")
        width, height = self.winfo_width(), px(self.ROW)
        if width < px(100):  # not laid out yet
            return
        self.configure(
            scrollregion=(0, 0, width, len(self._rows) * height), yscrollincrement=height
        )
        focused = self.focus_get() is self
        for index, row in enumerate(self._rows):
            y = index * height
            selected = row.key == self.selected
            if selected or index == self._hover:
                fill = theme.SURFACE if selected else theme.FIELD
                border = theme.RAISED if selected and focused else None
                self.create_image(0, y + px(2), anchor=tk.NW, image=self._image(
                    theme.rounded, width, height - px(4), fill, border))
            self.create_image(px(17), y + height // 2, image=self._image(theme.dot, row.color))
            left, right = px(32), width - px(12)
            status_width = self._small_font.measure(row.status)
            self.create_text(right, y + px(18), text=row.status, anchor=tk.E,
                             font=self._small_font, fill=row.color)
            self.create_text(left, y + px(18), anchor=tk.W, font=self._name_font, fill=theme.TEXT,
                             text=shorten(row.name, self._name_font,
                                          right - status_width - px(8) - left))
            self.create_text(left, y + px(36), anchor=tk.W, font=self._small_font, fill=theme.MUTED,
                             text=shorten(row.detail, self._small_font, right - left))


class SubtitlePreview(tk.Canvas):
    """How the subtitles will look on top of a video."""

    HEIGHT = 170
    TEXT, SOURCE, ROMAJI = "今天也請多多指教！", "今日もよろしくお願いします！", "kyou mo yoroshiku onegaishimasu"

    def __init__(self, parent: tk.Misc, config: DisplayConfig) -> None:
        super().__init__(parent, height=px(self.HEIGHT), highlightthickness=0,
                         background=theme.BASE)
        self._config = config
        self._opacity, self._size = config.opacity, config.font_size_translation
        self._pending: Optional[str] = None
        for event in ("<Configure>", "<Map>"):
            self.bind(event, lambda _e: self._draw_soon())

    def show(self, opacity: float, size: int) -> None:
        self._opacity, self._size = opacity, size
        self._draw_soon()

    def _draw_soon(self) -> None:
        """Draw once after a series of changes, and not in a hidden tab."""
        if self._pending is None and self.winfo_viewable():
            self._pending = self.after(10, self._draw)

    def _draw(self) -> None:
        self._pending = None
        width, height = self.winfo_width(), self.winfo_height()
        self.delete("all")
        inset = px(16)
        video = Image.linear_gradient("L").rotate(90).resize((width, height))
        video = ImageOps.colorize(video, "#e8a87c", "#41729f")
        box = (inset, inset, width - inset, height - inset)
        below = video.crop(box)
        background = Image.new("RGB", below.size, self._config.color_background)
        video.paste(Image.blend(below, background, self._opacity), box)
        self._video = ImageTk.PhotoImage(video, master=self)  # Tk does not keep it alive
        self.create_image(0, 0, anchor=tk.NW, image=self._video)

        c = self._config
        y = inset + px(8)
        for text, font, color in (
            (self.TEXT, (c.font_family, self._size, "bold"), c.color_translation),
            (self.SOURCE, (c.font_family, c.font_size_source), c.color_source),
            (self.ROMAJI, ("Arial", c.font_size_romaji, "italic"), c.color_romaji),
        ):
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (0, 0)):
                item = self.create_text(
                    inset + px(10) + dx * px(1), y + dy * px(1), text=text, font=font,
                    anchor=tk.NW, fill=color if (dx, dy) == (0, 0) else "#000000")
            y = self.bbox(item)[3] + px(2)
