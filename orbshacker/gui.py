"""
gui.py – desktop interface.
"""

from __future__ import annotations

import json
import os
import queue
import random
import subprocess
import sys
import threading
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import filedialog, ttk

from . import config
from .config import Settings
from .discord_db import DiscordGamesDB, fetch_trending
from .errors import OrbshackerError
from .faker import FakeSession, GameFaker
from .path_utils import sanitize_path_segment, sanitize_relative_path
from . import steam

# ── palette ───────────────────────────────────────────────────────────────────
BG      = "#111214"
SIDE    = "#0d0e10"
RAISED  = "#1a1b1f"
_KEY    = "#010203"  # see-through colour for the hover deck
_TILES  = ("#5865f2", "#e5484d", "#8e4ec6", "#f76b15", "#12a594", "#3e63dd")
LINE    = "#25272c"
LINE_HI = "#3a3d44"
HOVER   = "#17181b"
SEL     = "#212328"
TEXT    = "#e8e8e6"
MUTED   = "#8b8e95"
FAINT   = "#55585f"
ACCENT  = "#9fe870"
DANGER  = "#ff7a6b"
WARN    = "#e8c46a"


def _resource(name: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    return base / "assets" / name


def _set_dpi_aware() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


def _style_titlebar(root: tk.Tk) -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        on = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(on), 4)
        r, g, b = int(BG[1:3], 16), int(BG[3:5], 16), int(BG[5:7], 16)
        color = ctypes.c_int(r | (g << 8) | (b << 16))
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(color), 4)
    except Exception:
        pass


def _pick(families: set[str], *names: str) -> str:
    for n in names:
        if n in families:
            return n
    return names[-1]


# ── widgets ───────────────────────────────────────────────────────────────────

class Btn(tk.Label):
    """Flat label-button. kinds: primary, ghost, quiet."""

    STYLES = {
        "primary": (TEXT, BG, "#ffffff", BG),
        "ghost":   (RAISED, TEXT, LINE, TEXT),
        "quiet":   (None, MUTED, None, TEXT),
    }

    def __init__(self, parent, app: "App", text: str, command=None, kind="ghost", font=None, **kw):
        self.app = app
        self.kind = kind
        self.command = command
        self.enabled = True
        bg, fg, _, _ = self.STYLES[kind]
        self._parent_bg = parent.cget("bg")
        super().__init__(parent, text=text, bg=bg or self._parent_bg, fg=fg,
                         font=font or app.f_ui_semi, cursor="hand2",
                         padx=app.px(14 if kind != "quiet" else 6), pady=app.px(6), **kw)
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<ButtonRelease-1>", self._click)

    def _colors(self, hover: bool):
        bg, fg, hbg, hfg = self.STYLES[self.kind]
        if not self.enabled:
            return (bg or self._parent_bg) if self.kind != "primary" else RAISED, FAINT
        if hover:
            return hbg or self._parent_bg, hfg
        return bg or self._parent_bg, fg

    def _enter(self, _e=None):
        bg, fg = self._colors(True)
        self.config(bg=bg, fg=fg)

    def _leave(self, _e=None):
        bg, fg = self._colors(False)
        self.config(bg=bg, fg=fg)

    def _click(self, e):
        if not self.enabled or not self.command:
            return
        if 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height():
            self.command()

    def set_enabled(self, on: bool):
        self.enabled = on
        self.config(cursor="hand2" if on else "arrow")
        self._leave()


class Field(tk.Frame):
    """Single-line input with a 1px border and placeholder."""

    def __init__(self, parent, app: "App", placeholder="", mono=False, width=None):
        super().__init__(parent, bg=LINE, padx=1, pady=1)
        self.app = app
        inner = tk.Frame(self, bg=RAISED)
        inner.pack(fill="both", expand=True)
        self.var = tk.StringVar()
        font = app.f_mono if mono else app.f_ui
        self.entry = tk.Entry(inner, textvariable=self.var, bg=RAISED, fg=TEXT,
                              insertbackground=TEXT, insertwidth=1, relief="flat", bd=0,
                              highlightthickness=0, font=font, selectbackground=LINE_HI,
                              selectforeground=TEXT, width=width or 20)
        self.entry.pack(fill="x", padx=app.px(10), pady=app.px(7))
        self.ph = tk.Label(inner, text=placeholder, bg=RAISED, fg=FAINT, font=font, cursor="xterm")
        self.ph.bind("<Button-1>", lambda e: self.entry.focus_set())
        self.var.trace_add("write", lambda *_: self._sync())
        self.entry.bind("<FocusIn>", lambda e: self.config(bg=LINE_HI))
        self.entry.bind("<FocusOut>", lambda e: self.config(bg=LINE))
        self.after(1, self._sync)

    def _sync(self):
        if self.var.get():
            self.ph.place_forget()
        else:
            self.ph.place(in_=self.entry, x=0, rely=0.5, anchor="w")

    def get(self) -> str:
        return self.var.get()

    def set(self, v: str):
        self.var.set(v)


class Toggle(tk.Frame):
    def __init__(self, parent, app: "App", text: str, value: bool, on_change, hint: str = ""):
        super().__init__(parent, bg=parent.cget("bg"))
        self.app = app
        self.value = value
        self.on_change = on_change
        w, h = app.px(30), app.px(16)
        self.c = tk.Canvas(self, width=w, height=h, bg=self.cget("bg"), highlightthickness=0, cursor="hand2")
        self.c.grid(row=0, column=0, rowspan=2, sticky="n", pady=(app.px(2), 0))
        lbl = tk.Label(self, text=text, bg=self.cget("bg"), fg=TEXT, font=app.f_ui, cursor="hand2")
        lbl.grid(row=0, column=1, sticky="w", padx=(app.px(12), 0))
        if hint:
            tk.Label(self, text=hint, bg=self.cget("bg"), fg=MUTED, font=app.f_small,
                     justify="left").grid(row=1, column=1, sticky="w", padx=(app.px(12), 0))
        for wdg in (self.c, lbl):
            wdg.bind("<Button-1>", self._flip)
        self._draw()

    def _draw(self):
        c = self.c
        c.delete("all")
        w, h = int(c.cget("width")), int(c.cget("height"))
        r = h / 2
        col = ACCENT if self.value else LINE_HI
        c.create_oval(0, 0, h, h, fill=col, width=0)
        c.create_oval(w - h, 0, w, h, fill=col, width=0)
        c.create_rectangle(r, 0, w - r, h, fill=col, width=0)
        pad = self.app.px(3)
        x = w - h if self.value else 0
        c.create_oval(x + pad, pad, x + h - pad, h - pad, fill=BG if self.value else TEXT, width=0)

    def _flip(self, _e=None):
        self.value = not self.value
        self._draw()
        self.on_change(self.value)


# ── app ───────────────────────────────────────────────────────────────────────

class App:
    def __init__(self):
        _set_dpi_aware()
        self.root = root = tk.Tk()
        root.withdraw()
        self.scale = max(1.0, root.winfo_fpixels("1i") / 96.0)

        fam = set(tkfont.families())
        ui = _pick(fam, "Segoe UI Variable Text", "Segoe UI")
        semi = _pick(fam, "Segoe UI Variable Text Semibold", "Segoe UI Semibold", "Segoe UI")
        disp = _pick(fam, "Segoe UI Variable Display Semib", "Segoe UI Semibold", "Segoe UI")
        mono = _pick(fam, "Cascadia Mono", "Consolas")
        self.f_ui = (ui, 10)
        self.f_ui_semi = (semi, 10)
        self.f_small = (ui, 9)
        self.f_title = (disp, 15)
        self.f_mono = (mono, 10)
        self.f_mono_small = (mono, 9)
        self.f_word = (mono, 12)

        self.settings = config.load_settings()
        self.faker = GameFaker(self.settings)
        self.db: DiscordGamesDB | None = None
        self.q: queue.Queue = queue.Queue()

        root.title("orbshacker")
        root.configure(bg=BG)
        root.geometry(f"{self.px(1040)}x{self.px(680)}")
        root.minsize(self.px(820), self.px(520))
        try:
            root.iconbitmap(default=str(_resource("orbshacker.ico")))
        except Exception:
            pass
        root.report_callback_exception = lambda *a: self.status(f"Error: {a[1]}", DANGER)
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        self._style_ttk()
        self._build()
        root.update_idletasks()
        _style_titlebar(root)
        root.deiconify()

        root.after(40, self._drain)
        root.after(1000, self._tick)
        root.after(200, self._check_discord)
        self.load_db()

    def px(self, v: float) -> int:
        return int(round(v * self.scale))

    # ── threading ─────────────────────────────────────────────────────────────
    def bg(self, fn, ok=None, err=None):
        def run():
            try:
                res = fn()
            except Exception as e:  # noqa: BLE001
                self.q.put((err, e))
            else:
                self.q.put((ok, res))
        threading.Thread(target=run, daemon=True).start()

    def _drain(self):
        try:
            while True:
                cb, val = self.q.get_nowait()
                if cb:
                    cb(val)
        except queue.Empty:
            pass
        self.root.after(40, self._drain)

    # ── ttk ───────────────────────────────────────────────────────────────────
    def _style_ttk(self):
        s = ttk.Style(self.root)
        s.theme_use("clam")
        s.configure("Orb.Treeview", background=BG, fieldbackground=BG, foreground=TEXT,
                    rowheight=self.px(30), borderwidth=0, relief="flat", font=self.f_ui)
        s.map("Orb.Treeview", background=[("selected", SEL)], foreground=[("selected", TEXT)])
        s.configure("Orb.Treeview.Heading", background=BG, foreground=FAINT, relief="flat",
                    borderwidth=0, font=self.f_small, padding=(self.px(2), self.px(6)))
        s.map("Orb.Treeview.Heading", background=[("active", BG)], foreground=[("active", MUTED)])
        s.layout("Orb.Treeview", [("Orb.Treeview.treearea", {"sticky": "nswe"})])
        s.layout("Orb.Treeview.Item", [("Treeitem.padding", {"sticky": "nswe", "children": [
            ("Treeitem.text", {"side": "left", "sticky": ""})]})])
        s.configure("Orb.Vertical.TScrollbar", troughcolor=BG, background=LINE, bordercolor=BG,
                    lightcolor=LINE, darkcolor=LINE, arrowsize=self.px(6), gripcount=0, relief="flat")
        s.map("Orb.Vertical.TScrollbar", background=[("active", LINE_HI)])
        s.layout("Orb.Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
            ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])

    def _tree(self, parent, columns: list[tuple[str, str, int, bool]], selectmode="browse") -> ttk.Treeview:
        wrap = tk.Frame(parent, bg=BG)
        wrap.pack(fill="both", expand=True)
        tree = ttk.Treeview(wrap, style="Orb.Treeview", columns=[c[0] for c in columns],
                            show="headings", selectmode=selectmode)
        for cid, title, width, stretch in columns:
            tree.heading(cid, text=title.upper(), anchor="w")
            tree.column(cid, width=self.px(width), stretch=stretch, anchor="w")
        sb = ttk.Scrollbar(wrap, orient="vertical", command=tree.yview, style="Orb.Vertical.TScrollbar")
        tree.configure(yscrollcommand=sb.set)
        tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        tree.tag_configure("hover", background=HOVER)
        tree.tag_configure("mono", font=self.f_mono)
        state = {"iid": None}

        def motion(e):
            iid = tree.identify_row(e.y)
            if iid == state["iid"]:
                return
            if state["iid"] and tree.exists(state["iid"]):
                tree.item(state["iid"], tags=())
            state["iid"] = iid if iid and iid not in tree.selection() else None
            if state["iid"]:
                tree.item(iid, tags=("hover",))

        def leave(_e):
            if state["iid"] and tree.exists(state["iid"]):
                tree.item(state["iid"], tags=())
            state["iid"] = None

        tree.bind("<Motion>", motion)
        tree.bind("<Leave>", leave)
        tree.bind("<<TreeviewSelect>>", lambda e: leave(e), add="+")
        if selectmode == "extended":
            # ttk has Shift+click range select but no Shift+arrow; add it.
            def shift_move(step):
                kids = tree.get_children()
                if not kids:
                    return "break"
                cur = tree.focus() if tree.focus() in kids else kids[0]
                anchor = state.get("anchor")
                if anchor not in kids:
                    sel = [kids.index(s) for s in tree.selection()] or [kids.index(cur)]
                    c = kids.index(cur)
                    anchor = kids[max(sel, key=lambda i: abs(i - c))]
                state["anchor"] = anchor
                i = max(0, min(len(kids) - 1, kids.index(cur) + step))
                a = kids.index(anchor)
                tree.selection_set(kids[min(a, i):max(a, i) + 1])
                tree.focus(kids[i])
                tree.see(kids[i])
                return "break"

            def reset_anchor(_e=None):
                state["anchor"] = None

            tree.bind("<Shift-Up>", lambda e: shift_move(-1))
            tree.bind("<Shift-Down>", lambda e: shift_move(1))
            for seq in ("<Up>", "<Down>", "<ButtonPress-1>"):
                tree.bind(seq, lambda e: None if e.state & 1 else reset_anchor(), add="+")
        tree.empty = tk.Label(wrap, text="", bg=BG, fg=FAINT, font=self.f_ui, justify="center")
        return tree

    def _tree_empty(self, tree, text: str | None):
        if text:
            tree.empty.config(text=text)
            tree.empty.place(relx=0.5, rely=0.42, anchor="center")
        else:
            tree.empty.place_forget()

    # ── layout ────────────────────────────────────────────────────────────────
    def _build(self):
        r = self.root
        r.grid_columnconfigure(0, weight=1)
        r.grid_rowconfigure(2, weight=1)

        # header
        head = tk.Frame(r, bg=BG)
        head.grid(row=0, column=0, sticky="ew", padx=self.px(24), pady=(self.px(16), 0))
        tk.Label(head, text="orbshacker", bg=BG, fg=TEXT, font=self.f_word).pack(side="left")
        tk.Label(head, text=f"v{config.VERSION}", bg=BG, fg=FAINT, font=self.f_mono_small
                 ).pack(side="left", padx=(self.px(8), 0), pady=(self.px(3), 0))
        self.db_retry = Btn(head, self, "Retry", self.load_db, kind="quiet", font=self.f_small)
        self.db_label = tk.Label(head, text="", bg=BG, fg=MUTED, font=self.f_small)
        self.db_label.pack(side="right")
        self.db_dot = tk.Canvas(head, width=self.px(8), height=self.px(8), bg=BG, highlightthickness=0)
        self.db_dot.pack(side="right", padx=(0, self.px(8)))

        # nav
        nav = tk.Frame(r, bg=BG)
        nav.grid(row=1, column=0, sticky="ew", pady=(self.px(14), 0))
        tabs = tk.Frame(nav, bg=BG)
        tabs.pack(fill="x", padx=self.px(24))
        tk.Frame(nav, bg=LINE, height=1).pack(fill="x")
        self.tabs: dict[str, tuple[tk.Label, tk.Frame]] = {}
        for i, name in enumerate(("Library", "Favorites", "Steam", "Manual", "Settings")):
            col = tk.Frame(tabs, bg=BG)
            col.pack(side="left", padx=(0, self.px(22)))
            lbl = tk.Label(col, text=name, bg=BG, fg=MUTED, font=self.f_ui_semi, cursor="hand2")
            lbl.pack(pady=(0, self.px(8)))
            bar = tk.Frame(col, bg=BG, height=2)
            bar.pack(fill="x")
            lbl.bind("<Button-1>", lambda e, n=name: self.show(n))
            lbl.bind("<Enter>", lambda e, l=lbl, n=name: l.config(fg=TEXT))
            lbl.bind("<Leave>", lambda e, l=lbl, n=name: l.config(fg=TEXT if self.page == n else MUTED))
            self.tabs[name] = (lbl, bar)
            r.bind(f"<Control-Key-{i + 1}>", lambda e, n=name: self.show(n))

        # body
        body = tk.Frame(r, bg=BG)
        body.grid(row=2, column=0, sticky="nsew")
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(0, weight=1)
        main = tk.Frame(body, bg=BG)
        main.grid(row=0, column=0, sticky="nsew")
        main.grid_rowconfigure(0, weight=1)
        main.grid_columnconfigure(0, weight=1)
        tk.Frame(body, bg=LINE, width=1).grid(row=0, column=1, sticky="ns")
        side = tk.Frame(body, bg=SIDE, width=self.px(290))
        side.grid(row=0, column=2, sticky="nsew")
        side.grid_propagate(False)
        side.pack_propagate(False)

        self.pages: dict[str, tk.Frame] = {}
        for name, builder in (("Library", self._build_library), ("Favorites", self._build_favorites), ("Steam", self._build_steam),
                              ("Manual", self._build_manual), ("Settings", self._build_settings)):
            f = tk.Frame(main, bg=BG)
            f.grid(row=0, column=0, sticky="nsew", padx=self.px(24), pady=(self.px(18), self.px(16)))
            builder(f)
            self.pages[name] = f
        self._build_side(side)

        # status bar
        tk.Frame(r, bg=LINE, height=1).grid(row=3, column=0, sticky="ew")
        bar = tk.Frame(r, bg=SIDE)
        bar.grid(row=4, column=0, sticky="ew")
        self.status_lbl = tk.Label(bar, text="", bg=SIDE, fg=MUTED, font=self.f_small, anchor="w")
        self.status_lbl.pack(side="left", padx=self.px(24), pady=self.px(6))
        self.discord_lbl = tk.Label(bar, text="Discord", bg=SIDE, fg=FAINT, font=self.f_small)
        self.discord_lbl.pack(side="right", padx=(0, self.px(24)))
        self.discord_dot = tk.Canvas(bar, width=self.px(7), height=self.px(7), bg=SIDE, highlightthickness=0)
        self.discord_dot.pack(side="right", padx=(0, self.px(7)))

        self.page = ""
        self.show("Library")

    def show(self, name: str):
        self.page = name
        for n, (lbl, bar) in self.tabs.items():
            lbl.config(fg=TEXT if n == name else MUTED)
            bar.config(bg=TEXT if n == name else BG)
        self.pages[name].tkraise()
        if getattr(self, "_float", None) is not None:
            self._float.withdraw()
        focus = {"Library": getattr(self, "lib_search", None), "Steam": getattr(self, "st_search", None),
                 "Manual": getattr(self, "man_field", None)}.get(name)
        if focus:
            focus.entry.focus_set()

    def status(self, text: str, color: str = MUTED):
        self.status_lbl.config(text=text, fg=color)

    @staticmethod
    def _dot(canvas: tk.Canvas, color: str):
        canvas.delete("all")
        s = int(canvas.cget("width"))
        canvas.create_oval(0, 0, s - 1, s - 1, fill=color, width=0)

    def _section(self, parent, text: str):
        return tk.Label(parent, text=text.upper(), bg=parent.cget("bg"), fg=FAINT, font=self.f_small, anchor="w")

    # ── library ───────────────────────────────────────────────────────────────
    def _build_library(self, f: tk.Frame):
        top = tk.Frame(f, bg=BG)
        top.pack(fill="x")
        self.lib_search = Field(top, self, "Search by name or alias — PUBG, LoL, Valorant")
        self.lib_search.pack(side="left", fill="x", expand=True)
        self.lib_count = tk.Label(top, text="", bg=BG, fg=FAINT, font=self.f_small)
        self.lib_count.pack(side="right", padx=(self.px(14), 0))
        self.lib_search.var.trace_add("write", lambda *_: self._lib_debounce())
        self.lib_search.entry.bind("<Down>", lambda e: self._focus_first(self.lib_tree))
        self.lib_search.entry.bind("<Return>", lambda e: self._focus_first(self.lib_tree))
        self.lib_search.entry.bind("<Escape>", lambda e: self.lib_search.set(""))

        self.lib_detail = tk.Frame(f, bg=BG)
        self.lib_detail.pack(fill="x", side="bottom", pady=(self.px(14), 0))
        mid = tk.Frame(f, bg=BG)
        mid.pack(fill="both", expand=True, pady=(self.px(14), 0))
        self.lib_tree = self._tree(mid, [("name", "Game", 300, True), ("exe", "Process", 240, False)], "extended")
        self.lib_tree.bind("<<TreeviewSelect>>", lambda e: self._lib_select(), add="+")
        self.lib_tree.bind("<Double-1>", lambda e: self._lib_start())
        self._float = None
        self.lib_tree.bind("<Motion>", self._float_move, add="+")
        self.lib_tree.bind("<Leave>", self._float_hide, add="+")
        self.lib_tree.bind("<Return>", lambda e: self._lib_start())
        self._tree_empty(self.lib_tree, "Loading the games database…")
        self.lib_results: list = []
        self.lib_sel: list = []
        self.trending: list = []
        self.lib_game = None
        self.lib_exe: str | None = None
        self._lib_after = None
        self._render_lib_detail()

    def _focus_first(self, tree):
        kids = tree.get_children()
        if kids:
            tree.focus_set()
            if not tree.selection():
                tree.selection_set(kids[0])
            tree.focus(tree.selection()[0])
        return "break"

    def _lib_debounce(self):
        if self._lib_after:
            self.root.after_cancel(self._lib_after)
        self._lib_after = self.root.after(120, self._lib_search)

    def _lib_search(self):
        tree = self.lib_tree
        tree.delete(*tree.get_children())
        if not self.db:
            return
        if len(self.lib_sel) > 1:
            self.lib_sel = []
            self._render_lib_detail()
        q = self.lib_search.get().strip()
        self.lib_count.config(text="" if q or not self.trending else "Trending on Discord")
        if not q and not self.trending:
            self.lib_results = []
            self._tree_empty(tree, "Type to search the games Discord can detect.")
            return
        self.lib_results = self.db.search_games(q) if q else self.trending
        if not self.lib_results:
            self._tree_empty(tree, f"Nothing matches “{q}”.\nTry an abbreviation, or use Manual.")
            return
        self._tree_empty(tree, None)
        for i, g in enumerate(self.lib_results):
            exe = self.db.get_win32_executable(g) or (self.db.get_all_executables(g) or ["—"])[0]
            tree.insert("", "end", iid=str(i), values=("  " + g.get("name", "?"), exe.split("/")[-1]))

    def _lib_select(self):
        sel = self.lib_tree.selection()
        if not sel or not self.db:
            return
        self.lib_sel = [self.lib_results[int(i)] for i in sel]
        if len(self.lib_sel) > 1:
            self._render_lib_detail()
            return
        g = self.lib_sel[0]
        self.lib_game = g
        exes = self.db.get_all_executables(g)
        self.lib_exe = exes[0] if exes else None
        self._render_lib_detail()

    def _render_lib_detail(self):
        d = self.lib_detail
        self._render_float()
        for w in d.winfo_children():
            w.destroy()
        tk.Frame(d, bg=LINE, height=1).pack(fill="x", pady=(0, self.px(14)))
        if len(self.lib_sel) > 1:
            row = tk.Frame(d, bg=BG)
            row.pack(fill="x")
            tk.Label(row, text=f"{len(self.lib_sel)} games selected", bg=BG, fg=TEXT, font=self.f_title,
                     anchor="w").pack(side="left")
            Btn(row, self, "Start all", self._lib_start, kind="primary").pack(side="right")
            Btn(row, self, "☆ Favorite all", self._lib_fav_many, kind="quiet").pack(side="right", padx=(0, self.px(10)))
            tk.Label(d, text="Each uses its main process. Games with no Windows process are skipped.",
                     bg=BG, fg=FAINT, font=self.f_small, anchor="w").pack(fill="x", pady=(self.px(8), 0))
            return
        g = self.lib_game
        if not g:
            tk.Label(d, text="Select a game to see the process it will fake.", bg=BG, fg=FAINT,
                     font=self.f_ui, anchor="w").pack(fill="x", pady=(0, self.px(4)))
            return
        row = tk.Frame(d, bg=BG)
        row.pack(fill="x")
        tk.Label(row, text=g.get("name", "?"), bg=BG, fg=TEXT, font=self.f_title, anchor="w"
                 ).pack(side="left")
        start = Btn(row, self, "Start", self._lib_start, kind="primary")
        start.pack(side="right")
        if self.lib_exe:
            fav = self._is_fav(g.get("name", ""), self.lib_exe)
            Btn(row, self, "★ Favorited" if fav else "☆ Favorite", self._lib_toggle_fav, kind="quiet"
                ).pack(side="right", padx=(0, self.px(10)))
        exes = self.db.get_all_executables(g) if self.db else []
        if not exes:
            start.set_enabled(False)
            tk.Label(d, text="Discord lists no Windows process for this game. Use Manual instead.",
                     bg=BG, fg=WARN, font=self.f_small, anchor="w").pack(fill="x", pady=(self.px(6), 0))
            return
        chips = tk.Frame(d, bg=BG)
        chips.pack(fill="x", pady=(self.px(10), 0))
        shown = exes[:4]
        for e in shown:
            on = e == self.lib_exe
            c = tk.Label(chips, text=e, font=self.f_mono_small, cursor="hand2",
                         bg=TEXT if on else RAISED, fg=BG if on else MUTED,
                         padx=self.px(8), pady=self.px(3))
            c.pack(side="left", padx=(0, self.px(6)))
            c.bind("<Button-1>", lambda ev, e=e: self._lib_pick_exe(e))
            if not on:
                c.bind("<Enter>", lambda ev, c=c: c.config(fg=TEXT))
                c.bind("<Leave>", lambda ev, c=c: c.config(fg=MUTED))
        if len(exes) > len(shown):
            tk.Label(chips, text=f"+{len(exes) - len(shown)}", bg=BG, fg=FAINT, font=self.f_small
                     ).pack(side="left")
        tk.Label(d, text=str(self.faker.target_for(self.lib_exe)), bg=BG, fg=FAINT,
                 font=self.f_mono_small, anchor="w").pack(fill="x", pady=(self.px(8), 0))

    def _render_float(self):
        """Multi-selection as a card deck that hovers by the cursor over the game list."""
        if self._float is not None:
            self._float.destroy()
            self._float = None
        if len(self.lib_sel) < 2:
            return
        top = self._float = tk.Toplevel(self.root, bg=_KEY)
        top.overrideredirect(True)
        top.attributes("-transparentcolor", _KEY)
        top.attributes("-topmost", True)
        top.attributes("-alpha", 0.96)
        top.withdraw()
        self._card_stack(top, self.lib_sel)
        x, y = self.root.winfo_pointerxy()
        if self.root.winfo_containing(x, y) is self.lib_tree:
            self._float_move(type("E", (), {"x_root": x, "y_root": y}))

    def _float_move(self, e):
        if self._float is not None:
            self._float.geometry(f"+{e.x_root + self.px(4)}+{e.y_root + self.px(6)}")
            self._float.deiconify()

    def _float_hide(self, e=None):
        if self._float is not None:
            self._float.withdraw()

    def _card_stack(self, parent, games: list):
        """The selection gathered into one small deck: tilted cards behind, a count badge on top."""
        import math
        cw, ch, m = self.px(132), self.px(96), self.px(14)
        cv = tk.Canvas(parent, bg=_KEY, highlightthickness=0, bd=0, width=cw + 2 * m, height=ch + 2 * m)
        cv.pack()
        cx, cy = m + cw / 2, m + ch / 2

        def card(angle, dx, dy, outline, width):
            a = math.radians(angle)
            pts = []
            for x, y in ((-cw / 2, -ch / 2), (cw / 2, -ch / 2), (cw / 2, ch / 2), (-cw / 2, ch / 2)):
                pts += [cx + dx + x * math.cos(a) - y * math.sin(a), cy + dy + x * math.sin(a) + y * math.cos(a)]
            cv.create_polygon(pts, fill=RAISED, outline=outline, width=width)

        if len(games) > 2:
            card(-7, -self.px(4), self.px(2), ACCENT, 1)
        card(5, self.px(4), self.px(1), ACCENT, 1)
        card(0, 0, 0, ACCENT, 2)
        g = games[-1]
        name = g.get("name", "?")
        p = self.px(8)
        x0, y0 = cx - cw / 2 + p, cy - ch / 2 + p
        tile = _TILES[sum(map(ord, name)) % len(_TILES)]
        cv.create_rectangle(x0, y0, cx + cw / 2 - p, y0 + self.px(52), fill=tile, width=0)
        initials = "".join(w[0] for w in name.split() if w[:1].isalnum())[:3].upper() or "?"
        cv.create_text(cx, y0 + self.px(26), text=initials, fill="#ffffff", font=self.f_title)
        cv.create_text(x0, cy + ch / 2 - self.px(16), anchor="w", fill=TEXT, font=self.f_small,
                       text=name if len(name) <= 17 else name[:16] + "…")
        r = self.px(11)
        bx, by = cx + cw / 2 - self.px(2), cy - ch / 2 + self.px(2)
        cv.create_oval(bx - r, by - r, bx + r, by + r, fill=ACCENT, outline=BG, width=2)
        cv.create_text(bx, by, text=str(len(games)), fill=BG, font=self.f_small)

    def _lib_pick_exe(self, exe: str):
        self.lib_exe = exe
        self._render_lib_detail()

    def _lib_picks(self) -> list[tuple[str, str]]:
        """(name, exe) for every selected game that has a Windows process."""
        out = []
        for g in self.lib_sel:
            exe = self.db.get_win32_executable(g) or next(iter(self.db.get_all_executables(g)), None)
            if exe:
                out.append((g.get("name", exe), exe))
        return out

    def _lib_fav_many(self):
        new = [{"name": n, "exe": e} for n, e in self._lib_picks()]
        self._set_favs(self.settings.favorites + [f for f in new if f not in self.settings.favorites])
        self.status(f"Added {len(new)} games to favorites.")

    def _start_many(self, pairs: list[tuple[str, str]]):
        running = {s.exe_path for s in self.faker.sessions if s.running}
        for name, exe in pairs:
            target = self.faker.target_for(exe)
            if target not in running:  # skip quietly instead of a status warning per game
                running.add(target)
                self.start_fake(target, name, self.settings.chosen_folder)

    def _lib_start(self):
        if len(self.lib_sel) > 1:
            self._start_many(self._lib_picks())
            return
        if not self.lib_game or not self.lib_exe:
            return
        self.start_fake(self.faker.target_for(self.lib_exe), self.lib_game.get("name", self.lib_exe),
                        self.settings.chosen_folder)

    # ── favorites ─────────────────────────────────────────────────────────────
    def _is_fav(self, name: str, exe: str) -> bool:
        return {"name": name, "exe": exe} in self.settings.favorites

    def _lib_toggle_fav(self):
        fav = {"name": self.lib_game.get("name", self.lib_exe), "exe": self.lib_exe}
        favs = [f for f in self.settings.favorites if f != fav]
        if len(favs) == len(self.settings.favorites):
            favs.append(fav)
        self._set_favs(favs)

    def _set_favs(self, favs: list):
        self._apply(favorites=favs)
        self._render_lib_detail()
        self._fav_refresh()

    def _build_favorites(self, f: tk.Frame):
        bar = tk.Frame(f, bg=BG)
        bar.pack(fill="x", side="bottom", pady=(self.px(14), 0))
        tk.Frame(bar, bg=LINE, height=1).pack(fill="x", pady=(0, self.px(14)))
        self.fav_start = Btn(bar, self, "Start", self._fav_start, kind="primary")
        self.fav_start.pack(side="right")
        self.fav_remove = Btn(bar, self, "Remove", self._fav_remove)
        self.fav_remove.pack(side="right", padx=(0, self.px(10)))
        self.fav_all = Btn(bar, self, "Start all", self._fav_start_all)
        self.fav_all.pack(side="left")
        self.fav_play = Btn(bar, self, "Play in order", self._fav_play)
        self.fav_play.pack(side="left", padx=(self.px(10), 0))
        self.playlist: list = []
        self.playlist_session: FakeSession | None = None
        self.playlist_run = 0  # bumped on start/stop so stale callbacks are ignored
        Btn(bar, self, "Import", self._fav_import, kind="quiet").pack(side="left", padx=(self.px(10), 0))
        self.fav_export = Btn(bar, self, "Export", self._fav_export, kind="quiet")
        self.fav_export.pack(side="left")
        self.fav_shuffle = Btn(bar, self, "Shuffle", self._fav_shuffle, kind="quiet")
        self.fav_shuffle.pack(side="left")
        self.fav_tree = self._tree(f, [("name", "Game", 300, True), ("exe", "Process", 240, False)], "extended")
        self.fav_tree.bind("<<TreeviewSelect>>", lambda e: self._fav_buttons(), add="+")
        self.fav_tree.bind("<Double-1>", lambda e: self._fav_start())
        self.fav_tree.bind("<Return>", lambda e: self._fav_start())
        self.fav_tree.bind("<Delete>", lambda e: self._fav_remove())
        self.fav_tree.bind("<ButtonPress-1>", lambda e: setattr(self, "_fav_grab", self.fav_tree.identify_row(e.y)), add="+")
        self.fav_tree.bind("<B1-Motion>", self._fav_drag, add="+")
        self.fav_tree.bind("<ButtonRelease-1>", self._fav_drop, add="+")
        self._fav_dragging = None
        self._fav_grab = None
        self._fav_refresh()

    def _fav_refresh(self):
        t = self.fav_tree
        t.delete(*t.get_children())
        for i, fav in enumerate(self.settings.favorites):
            t.insert("", "end", iid=str(i), values=("  " + fav["name"], fav["exe"]))
        self._tree_empty(t, None if self.settings.favorites else
                         "No favorites yet.\nSelect a game in Library and press ☆ Favorite.")
        self._fav_buttons()

    def _fav_selected(self):
        return [self.settings.favorites[int(i)] for i in self.fav_tree.selection()]

    def _fav_buttons(self):
        on = bool(self._fav_selected())
        self.fav_start.set_enabled(on)
        self.fav_remove.set_enabled(on)
        self.fav_all.set_enabled(bool(self.settings.favorites))
        self.fav_play.set_enabled(bool(self.settings.favorites) or self.playlist_active)
        self.fav_export.set_enabled(bool(self.settings.favorites))
        self.fav_shuffle.set_enabled(len(self.settings.favorites) > 1)

    def _fav_start(self):
        self._start_many([(f["name"], f["exe"]) for f in self._fav_selected()])

    def _fav_start_all(self):
        self._start_many([(f["name"], f["exe"]) for f in self.settings.favorites])

    # Playlist: each favorite runs for the timer length, then the next one starts.
    @property
    def playlist_active(self) -> bool:
        return bool(self.playlist or self.playlist_session) or getattr(self, "_playlist_starting", False)

    def _fav_play(self):
        if self.playlist_active:
            self._playlist_end("Playlist stopped.", stop_current=True)
            return
        self.playlist_run += 1
        self.playlist = list(self.settings.favorites)
        self.fav_play.config(text="Stop playlist")
        self._playlist_next()

    def _playlist_end(self, msg: str, stop_current: bool = False):
        s = self.playlist_session
        self.playlist_run += 1
        self.playlist, self.playlist_session, self._playlist_starting = [], None, False
        if stop_current and s:
            self.faker.stop(s, delete=True)
            self._render_side()
        self.fav_play.config(text="Play in order")
        self._fav_buttons()
        self.status(msg)

    def _playlist_next(self):
        if not self.playlist:
            self._playlist_end("Playlist finished.")
            return
        total = len(self.settings.favorites)
        fav = self.playlist.pop(0)
        pos = total - len(self.playlist)
        target = self.faker.target_for(fav["exe"])
        run = self.playlist_run
        self._playlist_starting = True

        def work():
            s = self.faker.create(target, fav["name"], self.settings.chosen_folder)
            self.faker.launch(s)
            return s

        def ok(s):
            if run != self.playlist_run:  # playlist was stopped meanwhile
                self.faker.stop(s, delete=True)
                return
            self._playlist_starting = False
            self.playlist_session = s
            self._render_side()
            self.status(f"Playlist {pos}/{total}: {fav['name']} for {s.minutes} min.")

        def fail(e):
            if run == self.playlist_run:
                self._playlist_starting = False
                self._failed(e)
                self._playlist_next()

        self.bg(work, ok, fail)

    def _fav_drag(self, e):
        t = self.fav_tree
        item = self._fav_grab
        over = t.identify_row(e.y)
        if not item or not over or over == item:
            return
        self._fav_dragging = item
        t.config(cursor="sb_v_double_arrow")
        t.move(item, "", t.index(over))  # live preview; saved on drop

    def _fav_drop(self, _e):
        item, self._fav_dragging, self._fav_grab = self._fav_dragging, None, None
        if not item:
            return
        t = self.fav_tree
        t.config(cursor="")
        order = [self.settings.favorites[int(i)] for i in t.get_children()]
        new_index = t.index(item)
        self._set_favs(order)
        t.selection_set(str(new_index))

    def _fav_shuffle(self):
        favs = list(self.settings.favorites)
        random.shuffle(favs)
        self._set_favs(favs)
        self.status("Favorites shuffled.")

    def _fav_export(self):
        p = filedialog.asksaveasfilename(title="Export favorites", defaultextension=".json",
                                         initialfile="orbshacker-favorites.json",
                                         filetypes=[("JSON", "*.json")])
        if not p:
            return
        try:
            Path(p).write_text(json.dumps({"favorites": self.settings.favorites}, indent=2), encoding="utf-8")
            self.status(f"Exported {len(self.settings.favorites)} favorites to {p}.")
        except OSError as e:
            self.status(f"Couldn't export: {e}", DANGER)

    def _fav_import(self):
        p = filedialog.askopenfilename(title="Import favorites", filetypes=[("JSON", "*.json")])
        if not p:
            return
        try:
            if Path(p).stat().st_size > 1024 * 1024:
                raise ValueError("file is too large")
            raw = json.loads(Path(p).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            self.status(f"Couldn't import: {e}", DANGER)
            return
        # Same validation as the settings file; accepts {"favorites": [...]} or a bare list.
        new = Settings.from_dict({"favorites": raw.get("favorites") if isinstance(raw, dict) else raw}).favorites
        favs = list(self.settings.favorites)
        added = [f for f in new if f not in favs]
        self._set_favs(favs + added)
        self.status(f"Imported {len(added)} new favorite{'s' * (len(added) != 1)}.")

    def _fav_remove(self):
        sel = self._fav_selected()
        if sel:
            self._set_favs([f for f in self.settings.favorites if f not in sel])

    # ── steam ─────────────────────────────────────────────────────────────────
    def _build_steam(self, f: tk.Frame):
        self.steam_path = steam.get_steam_path()
        loc = tk.Frame(f, bg=BG)
        loc.pack(fill="x")
        self._section(loc, "Steam folder").pack(side="left")
        self.st_path_lbl = tk.Label(loc, text="", bg=BG, fg=MUTED, font=self.f_mono_small)
        self.st_path_lbl.pack(side="left", padx=(self.px(12), 0))
        Btn(loc, self, "Change", self._steam_locate, kind="quiet", font=self.f_small).pack(side="right")
        self._steam_path_label()

        top = tk.Frame(f, bg=BG)
        top.pack(fill="x", pady=(self.px(12), 0))
        self.st_search = Field(top, self, "Search the Steam store — add “Demo” for demos")
        self.st_search.pack(side="left", fill="x", expand=True)
        self.st_btn = Btn(top, self, "Search", self._steam_search)
        self.st_btn.pack(side="right", padx=(self.px(10), 0))
        self.st_search.entry.bind("<Return>", lambda e: self._steam_search())

        self.st_detail = tk.Frame(f, bg=BG)
        self.st_detail.pack(fill="x", side="bottom", pady=(self.px(14), 0))
        mid = tk.Frame(f, bg=BG)
        mid.pack(fill="both", expand=True, pady=(self.px(14), 0))
        self.st_tree = self._tree(mid, [("name", "Title", 380, True), ("appid", "App ID", 110, False)])
        self.st_tree.bind("<<TreeviewSelect>>", lambda e: self._steam_select(), add="+")
        self._tree_empty(self.st_tree, "For quests that also check Steam for a download.\n"
                                       "Writes a placeholder appmanifest and removes it afterwards.")
        self.st_results: list = []
        self.st_item = None
        self.st_info = None
        self.st_exe = None
        self._render_steam_detail()

    def _steam_path_label(self):
        if self.steam_path:
            self.st_path_lbl.config(text=str(self.steam_path), fg=MUTED)
        else:
            self.st_path_lbl.config(text="not found", fg=WARN)

    def _steam_locate(self):
        p = filedialog.askdirectory(title="Locate your Steam folder", mustexist=True,
                                    initialdir=str(self.steam_path or "C:/"))
        if not p:
            return
        p = Path(p)
        if not ((p / "steamapps").is_dir() or (p / "steam.exe").is_file()):
            self.status("That folder doesn't look like a Steam install (no steamapps or steam.exe).", DANGER)
            return
        self.steam_path = p
        self._steam_path_label()
        self._render_steam_detail()

    def _steam_search(self):
        q = self.st_search.get().strip()
        if not q:
            return
        self.st_btn.set_enabled(False)
        self.status(f"Searching Steam for “{q}”…")

        def done(items):
            self.st_btn.set_enabled(True)
            self.st_results = items
            t = self.st_tree
            t.delete(*t.get_children())
            self._tree_empty(t, None if items else f"Steam returned nothing for “{q}”.")
            for i, it in enumerate(items):
                t.insert("", "end", iid=str(i), values=("  " + it["name"], it["id"]))
            self.status(f"{len(items)} result{'s' * (len(items) != 1)} from Steam.")

        def fail(e):
            self.st_btn.set_enabled(True)
            self.status(f"Steam search failed: {e}", DANGER)

        self.bg(lambda: steam.search_steam_games(q), done, fail)

    def _steam_select(self):
        sel = self.st_tree.selection()
        if not sel:
            return
        item = self.st_results[int(sel[0])]
        self.st_item, self.st_info = item, None
        self._render_steam_detail(loading=True)
        appid = item["id"]

        def done(info):
            if self.st_item is item:
                self.st_info = info
                self._render_steam_detail()

        def fail(e):
            if self.st_item is item:
                self.st_info = {"name": sanitize_path_segment(item["name"]),
                                "installdir": sanitize_path_segment(item["name"]),
                                "executable": sanitize_relative_path(item["name"] + ".exe"),
                                "depot_id": None}
                self._render_steam_detail()
                self.status(f"Couldn't fetch app info ({e}). Using a guess — check the executable.", WARN)

        self.bg(lambda: steam.fetch_steam_app_info(appid), done, fail)

    def _render_steam_detail(self, loading=False):
        d = self.st_detail
        for w in d.winfo_children():
            w.destroy()
        tk.Frame(d, bg=LINE, height=1).pack(fill="x", pady=(0, self.px(14)))
        if not self.st_item:
            tk.Label(d, text="Pick the exact app the quest names — demos have their own App ID.",
                     bg=BG, fg=FAINT, font=self.f_ui, anchor="w").pack(fill="x", pady=(0, self.px(4)))
            return
        row = tk.Frame(d, bg=BG)
        row.pack(fill="x")
        tk.Label(row, text=self.st_item["name"], bg=BG, fg=TEXT, font=self.f_title, anchor="w"
                 ).pack(side="left")
        start = Btn(row, self, "Start", self._steam_start, kind="primary")
        start.pack(side="right")
        if loading or not self.st_info:
            start.set_enabled(False)
            tk.Label(d, text="Reading app info…", bg=BG, fg=FAINT, font=self.f_small, anchor="w"
                     ).pack(fill="x", pady=(self.px(8), 0))
            return
        if not self.steam_path:
            start.set_enabled(False)

        grid = tk.Frame(d, bg=BG)
        grid.pack(fill="x", pady=(self.px(10), 0))
        grid.grid_columnconfigure(1, weight=1)
        info = self.st_info
        self._section(grid, "Executable").grid(row=0, column=0, sticky="w", pady=self.px(3))
        self.st_exe = Field(grid, self, "Game.exe", mono=True)
        self.st_exe.set(info["executable"])
        self.st_exe.grid(row=0, column=1, sticky="ew", padx=(self.px(16), 0), pady=self.px(3))
        self._section(grid, "Install dir").grid(row=1, column=0, sticky="w", pady=self.px(3))
        tk.Label(grid, text=info["installdir"], bg=BG, fg=MUTED, font=self.f_mono_small, anchor="w"
                 ).grid(row=1, column=1, sticky="w", padx=(self.px(16), 0))
        self._section(grid, "Manifest").grid(row=2, column=0, sticky="w", pady=self.px(3))
        mp = steam.manifest_path(self.steam_path, self.st_item["id"]) if self.steam_path else "Set your Steam folder first"
        tk.Label(grid, text=str(mp), bg=BG, fg=MUTED, font=self.f_mono_small, anchor="w"
                 ).grid(row=2, column=1, sticky="w", padx=(self.px(16), 0))

    def _steam_start(self):
        if not (self.st_item and self.st_info and self.steam_path):
            return
        info, item, sp = self.st_info, self.st_item, self.steam_path
        exe = sanitize_relative_path(self.st_exe.get() if self.st_exe else info["executable"])
        if not exe.lower().endswith(".exe"):
            exe += ".exe"
        installdir = sanitize_path_segment(info["installdir"])
        common = sp / "steamapps" / "common"
        target = common / installdir / Path(exe)
        if self._already_running(target):
            return

        def work():
            mp = steam.manifest_path(sp, item["id"])
            existed = mp.exists()
            acf = steam.generate_appmanifest(item["id"], info["name"], installdir, sp, info.get("depot_id"))
            try:
                s = self.faker.create(target, item["name"], common, extra_files=[acf])
            except Exception:
                if not existed:
                    acf.unlink(missing_ok=True)
                raise
            self.faker.launch(s)
            return s

        self.status(f"Starting {target.name}…")
        self.bg(work, self._started, self._failed)

    # ── manual ────────────────────────────────────────────────────────────────
    def _build_manual(self, f: tk.Frame):
        self._section(f, "Process name").pack(fill="x")
        row = tk.Frame(f, bg=BG)
        row.pack(fill="x", pady=(self.px(8), 0))
        self.man_field = Field(row, self, "TslGame.exe", mono=True)
        self.man_field.pack(side="left", fill="x", expand=True)
        Btn(row, self, "Start", self._man_start, kind="primary").pack(side="right", padx=(self.px(10), 0))
        self.man_field.entry.bind("<Return>", lambda e: self._man_start())
        self.man_path = tk.Label(f, text="", bg=BG, fg=FAINT, font=self.f_mono_small, anchor="w")
        self.man_path.pack(fill="x", pady=(self.px(8), 0))
        self.man_field.var.trace_add("write", lambda *_: self._man_preview())
        self._man_preview()

        tk.Label(f, text=(
            "Use this when a game isn't in Discord's list, or when you already know the\n"
            "process name the quest wants. It must match exactly, including subfolders —\n"
            "for example  Binaries/Win64/Game-Win64-Shipping.exe."),
            bg=BG, fg=MUTED, font=self.f_ui, justify="left", anchor="w"
        ).pack(fill="x", pady=(self.px(28), 0))

    def _man_preview(self):
        name = self.man_field.get().strip()
        self.man_path.config(text=str(self.faker.target_for(name)) if name else "")

    def _man_start(self):
        name = self.man_field.get().strip()
        if not name:
            self.man_field.entry.focus_set()
            return
        target = self.faker.target_for(name)
        self.start_fake(target, target.name, self.settings.chosen_folder)

    # ── settings ──────────────────────────────────────────────────────────────
    def _build_settings(self, f: tk.Frame):
        s = self.settings
        self._section(f, "Output folder").pack(fill="x")
        row = tk.Frame(f, bg=BG)
        row.pack(fill="x", pady=(self.px(8), 0))
        self.set_folder = Field(row, self, "", mono=True)
        self.set_folder.set(str(s.chosen_folder))
        self.set_folder.pack(side="left", fill="x", expand=True)
        Btn(row, self, "Browse", self._set_browse).pack(side="right", padx=(self.px(10), 0))
        self.set_folder.entry.bind("<FocusOut>", lambda e: self._apply_folder())
        self.set_folder.entry.bind("<Return>", lambda e: self._apply_folder())
        tk.Label(f, text=f"Fakes go in a {config.FAKE_EXE_DIR} folder inside it.", bg=BG, fg=FAINT,
                 font=self.f_small, anchor="w").pack(fill="x", pady=(self.px(6), 0))

        self._section(f, "Timer").pack(fill="x", pady=(self.px(26), 0))
        row = tk.Frame(f, bg=BG)
        row.pack(fill="x", pady=(self.px(8), 0))
        self.set_minutes = Field(row, self, "15", mono=True, width=5)
        self.set_minutes.set(str(s.timer_minutes))
        self.set_minutes.pack(side="left")
        tk.Label(row, text="minutes — most quests need 15", bg=BG, fg=MUTED, font=self.f_ui
                 ).pack(side="left", padx=(self.px(10), 0))
        self.set_minutes.entry.bind("<FocusOut>", lambda e: self._apply_minutes())
        self.set_minutes.entry.bind("<Return>", lambda e: self._apply_minutes())

        self._section(f, "Cleanup").pack(fill="x", pady=(self.px(26), 0))
        Toggle(f, self, "Auto-Close", s.auto_close,
               lambda v: self._apply(auto_close=v),
               "Off: the fake keeps running after the timer ends until you close or stop it."
               ).pack(fill="x", pady=(self.px(10), 0))
        Toggle(f, self, "Delete fakes when they close", s.auto_delete,
               lambda v: self._apply(auto_delete=v),
               "Removes the exe, its folder and any Steam manifest it created."
               ).pack(fill="x", pady=(self.px(14), 0))
        Toggle(f, self, "Stop running fakes when orbshacker closes", s.stop_on_exit,
               lambda v: self._apply(stop_on_exit=v),
               "Off: fakes keep counting down after you close this window."
               ).pack(fill="x", pady=(self.px(14), 0))

        foot = tk.Frame(f, bg=BG)
        foot.pack(fill="x", side="bottom")
        tk.Label(foot, text=f"Settings file  {config.settings_path()}", bg=BG, fg=FAINT,
                 font=self.f_mono_small, anchor="w").pack(fill="x")
        tk.Label(foot, text=f"orbshacker {config.VERSION} · {config.DEVELOPER} · GPL-3.0 · "
                            "use at your own risk, this breaks Discord's ToS",
                 bg=BG, fg=FAINT, font=self.f_small, anchor="w").pack(fill="x", pady=(self.px(4), 0))

    def _apply(self, **changes):
        for k, v in changes.items():
            setattr(self.settings, k, v)
        try:
            config.save_settings(self.settings)
            self.status("Settings saved.")
        except OSError as e:
            self.status(f"Couldn't save settings: {e}", DANGER)
        self._render_lib_detail()
        self._man_preview()

    def _set_browse(self):
        p = filedialog.askdirectory(title="Where should fakes be created?", mustexist=True,
                                    initialdir=str(self.settings.chosen_folder))
        if p:
            self.set_folder.set(str(Path(p)))
            self._apply_folder()

    def _apply_folder(self):
        raw = self.set_folder.get().strip()
        p = Path(raw).expanduser() if raw else None
        if not p or not p.is_absolute() or not p.is_dir():
            self.status("Output folder must be an existing absolute path.", DANGER)
            self.set_folder.set(str(self.settings.chosen_folder))
            return
        if p != self.settings.chosen_folder:
            self._apply(chosen_folder=p)

    def _apply_minutes(self):
        try:
            m = int(self.set_minutes.get().strip())
        except ValueError:
            m = -1
        if not config.TIMER_MIN <= m <= config.TIMER_MAX:
            self.status(f"Timer must be {config.TIMER_MIN}–{config.TIMER_MAX} minutes.", DANGER)
            self.set_minutes.set(str(self.settings.timer_minutes))
            return
        if m != self.settings.timer_minutes:
            self._apply(timer_minutes=m)

    # ── running sidebar ───────────────────────────────────────────────────────
    def _build_side(self, side: tk.Frame):
        head = tk.Frame(side, bg=SIDE)
        head.pack(fill="x", padx=self.px(20), pady=(self.px(18), self.px(10)))
        self._section(head, "Running").pack(side="left")
        self.run_count = tk.Label(head, text="0", bg=SIDE, fg=FAINT, font=self.f_mono_small)
        self.run_count.pack(side="left", padx=(self.px(8), 0))
        self.stop_all_btn = Btn(head, self, "Stop all", self._stop_all, kind="quiet", font=self.f_small)
        # Rows live in a frame inside a canvas so a long list can scroll with the mouse wheel.
        cv = tk.Canvas(side, bg=SIDE, highlightthickness=0, bd=0)
        cv.pack(fill="both", expand=True)
        self.run_list = tk.Frame(cv, bg=SIDE)
        win = cv.create_window(0, 0, window=self.run_list, anchor="nw")
        cv.bind("<Configure>", lambda e: cv.itemconfigure(win, width=e.width))
        def resized(e):
            cv.configure(scrollregion=(0, 0, 0, e.height))
            if e.height <= cv.winfo_height():
                cv.yview_moveto(0)
        self.run_list.bind("<Configure>", resized)

        def wheel(e):
            under = self.root.winfo_containing(e.x_root, e.y_root)
            if under is not None and (str(under) + ".").startswith(str(side) + ".") \
                    and self.run_list.winfo_height() > cv.winfo_height():
                cv.yview_scroll(-3 if e.delta > 0 else 3, "units")
        self.root.bind_all("<MouseWheel>", wheel, add="+")
        self.run_empty = tk.Label(side, text="Nothing running.\nStart a game and it shows up here.",
                                  bg=SIDE, fg=FAINT, font=self.f_small, justify="left", anchor="nw")
        self.run_rows: dict[int, dict] = {}
        self._render_side()

    def _render_side(self):
        sessions = list(self.faker.sessions)
        ids = [s.id for s in sessions]
        if ids != list(self.run_rows):
            for w in self.run_list.winfo_children():
                w.destroy()
            self.run_rows = {}
            for s in sessions:
                self.run_rows[s.id] = self._side_row(s)
        self.run_count.config(text=str(len(sessions)))
        if sessions:
            self.run_empty.place_forget()
            self.stop_all_btn.pack(side="right")
        else:
            self.run_empty.place(x=self.px(20), y=self.px(52))
            self.stop_all_btn.pack_forget()
        for s in sessions:
            row = self.run_rows[s.id]
            rem = s.remaining
            m, sec = divmod(rem, 60)
            done = rem == 0
            row["time"].config(text="done" if done else f"{m:02d}:{sec:02d}", fg=ACCENT if done else MUTED)
            bar: tk.Canvas = row["bar"]
            w = bar.winfo_width()
            frac = 1 - rem / max(1, s.minutes * 60)
            bar.coords(row["fill"], 0, 0, int(w * frac), 2)

    def _side_row(self, s: FakeSession) -> dict:
        f = tk.Frame(self.run_list, bg=SIDE)
        f.pack(fill="x", padx=self.px(20), pady=(0, self.px(14)))
        top = tk.Frame(f, bg=SIDE)
        top.pack(fill="x")
        dot = tk.Canvas(top, width=self.px(7), height=self.px(7), bg=SIDE, highlightthickness=0)
        dot.pack(side="left", padx=(0, self.px(8)))
        self._dot(dot, ACCENT)
        tk.Label(top, text=s.exe_path.name, bg=SIDE, fg=TEXT, font=self.f_mono_small, anchor="w"
                 ).pack(side="left")
        x = Btn(top, self, "✕", lambda s=s: self._stop(s), kind="quiet", font=self.f_small)
        x.config(padx=self.px(4), pady=0)
        x.pack(side="right")
        mid = tk.Frame(f, bg=SIDE)
        mid.pack(fill="x", pady=(self.px(2), self.px(6)))
        label = s.label if len(s.label) <= 28 else s.label[:27] + "…"
        tk.Label(mid, text=label, bg=SIDE, fg=FAINT, font=self.f_small, anchor="w"
                 ).pack(side="left", padx=(self.px(15), 0))
        t = tk.Label(mid, text="", bg=SIDE, fg=MUTED, font=self.f_mono_small)
        t.pack(side="right")
        bar = tk.Canvas(f, height=2, bg=LINE, highlightthickness=0, bd=0)
        bar.pack(fill="x", padx=(self.px(15), 0))
        fill = bar.create_rectangle(0, 0, 0, 2, fill=ACCENT, width=0)
        return {"time": t, "bar": bar, "fill": fill}

    def _stop(self, s: FakeSession):
        left = self.faker.stop(s, delete=True)
        self._render_side()
        if left:
            self.status(f"Stopped {s.exe_path.name}, but couldn't delete {left[0]}.", WARN)
        else:
            self.status(f"Stopped {s.exe_path.name} and removed its files.")

    def _stop_all(self):
        if self.playlist_active:
            self._playlist_end("Playlist stopped.")
        n = len(self.faker.sessions)
        left = self.faker.stop_all(delete=True)
        self._render_side()
        self.status(f"Stopped {n} fake{'s' * (n != 1)}." + (f" {len(left)} file(s) couldn't be removed." if left else ""),
                    WARN if left else MUTED)

    def _tick(self):
        s = self.playlist_session
        if s and (not s.running or s.remaining == 0):
            # Time's up (or the user pressed ✕): move on to the next game.
            self.playlist_session = None
            self.faker.stop(s, delete=self.settings.auto_delete)
            self._playlist_next()
        for s in list(self.faker.sessions):
            if s.process is not None and not s.running:
                # Process ended on its own (timer finished or window closed).
                self.faker.stop(s, delete=self.settings.auto_delete)
        self._render_side()
        self.root.after(1000, self._tick)

    # ── starting fakes ────────────────────────────────────────────────────────
    def _already_running(self, target: Path) -> bool:
        if any(s.exe_path == target and s.running for s in self.faker.sessions):
            self.status(f"{target.name} is already running.", WARN)
            return True
        return False

    def start_fake(self, target: Path, label: str, limit_dir: Path):
        if self._already_running(target):
            return
        if not self.settings.chosen_folder.is_dir():
            self.status(f"Output folder {self.settings.chosen_folder} doesn't exist. Fix it in Settings.", DANGER)
            return

        def work():
            s = self.faker.create(target, label, limit_dir)
            try:
                self.faker.launch(s)
            except Exception:
                self.faker.stop(s, delete=True)
                raise
            return s

        self.status(f"Starting {target.name}…")
        self.bg(work, self._started, self._failed)

    def _started(self, s: FakeSession):
        self._render_side()
        hint = "" if self._discord_up else " Discord isn't running, so it won't see it yet."
        self.status(f"{s.exe_path.name} is running — {s.minutes} min.{hint}",
                    TEXT if not hint else WARN)

    def _failed(self, e: Exception):
        msg = str(e) if isinstance(e, OrbshackerError) else f"{type(e).__name__}: {e}"
        self.status(msg, DANGER)

    def _trending_loaded(self, pairs: list[tuple[str, str]]):
        self.trending = [self.db.by_id(gid) or {"id": gid, "name": name, "executables": []}
                         for gid, name in pairs]
        if not self.lib_search.get().strip():
            self._lib_search()

    # ── database ──────────────────────────────────────────────────────────────
    def load_db(self):
        self.db_retry.pack_forget()
        self._dot(self.db_dot, WARN)
        self.db_label.config(text="loading games…")

        def ok(db: DiscordGamesDB):
            self.db = db
            self._dot(self.db_dot, ACCENT)
            self.db_label.config(text=f"{len(db.games):,} games · {db.source}")
            self._lib_search()
            self.bg(fetch_trending, self._trending_loaded, lambda e: None)  # optional; library works without it

        def fail(e):
            self._dot(self.db_dot, DANGER)
            self.db_label.config(text="database unavailable")
            self.db_retry.pack(side="right", padx=(0, self.px(6)))
            self._tree_empty(self.lib_tree, "Couldn't reach Discord or the backup list.\n"
                                            "Manual and Steam still work.")
            self.status(str(e), DANGER)

        self.bg(DiscordGamesDB.load, ok, fail)

    # ── discord presence ──────────────────────────────────────────────────────
    _discord_up = False

    def _check_discord(self):
        def probe() -> bool:
            if sys.platform != "win32":
                return False
            out = subprocess.run(["tasklist", "/NH", "/FO", "CSV"], capture_output=True, text=True,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=10).stdout
            names = {line.split(",")[0].strip('"').lower() for line in out.splitlines() if line}
            return bool(names & {"discord.exe", "discordptb.exe", "discordcanary.exe", "vesktop.exe"})

        def done(up: bool):
            self._discord_up = up
            self._dot(self.discord_dot, ACCENT if up else FAINT)
            self.discord_lbl.config(text="Discord running" if up else "Discord not running",
                                    fg=MUTED if up else FAINT)
            self.root.after(5000, self._check_discord)

        self.bg(probe, done, lambda e: done(False))

    # ── exit ──────────────────────────────────────────────────────────────────
    def on_close(self):
        if self.settings.stop_on_exit:
            self.faker.stop_all(delete=True)
        self.root.destroy()

    def run(self):
        self.root.mainloop()


def main() -> None:
    App().run()
