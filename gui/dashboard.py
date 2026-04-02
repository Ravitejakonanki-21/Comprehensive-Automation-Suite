"""
gui/dashboard.py — Professional dark dashboard for Automation Suite.
"""

import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk
from datetime import datetime
from pathlib import Path
import math

try:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from config import gui_cfg, general_cfg
    from utils.logger import get_logger
except ImportError:
    from types import SimpleNamespace
    gui_cfg     = SimpleNamespace(window_size="1280x800", theme="dark", refresh_interval=3000)
    general_cfg = SimpleNamespace(app_name="Automation Suite", version="1.0.0")
    import logging
    def get_logger(name, **kw):
        logging.basicConfig(level=logging.DEBUG)
        return logging.getLogger(name)

log = get_logger("gui.dashboard", log_filename="dashboard")

# ── Palette: warm dark + single indigo accent ────────────────────────────────
C = {
    "bg":        "#0f0e13",
    "sidebar":   "#0c0b10",
    "card":      "#1a1927",
    "card2":     "#211f2f",
    "accent":    "#6366f1",
    "accent_dk": "#4f46e5",
    "danger":    "#e11d48",
    "danger_dk": "#be123c",
    "ghost_bg":  "#1a1927",
    "ghost_bd":  "#2e2d3d",
    "text":      "#f0effe",
    "subtext":   "#8884a0",
    "muted":     "#3a384d",
    "green":     "#10b981",
    "yellow":    "#f59e0b",
    "red":       "#e11d48",
    "border":    "#2e2d3d",
    "entry_bg":  "#111019",
    "header":    "#0c0b10",
}

F_UI   = ("Helvetica Neue", 10)
F_BOLD = ("Helvetica Neue", 10, "bold")
F_H1   = ("Helvetica Neue", 17, "bold")
F_H2   = ("Helvetica Neue", 12, "bold")
F_H3   = ("Helvetica Neue", 11, "bold")
F_MONO = ("Menlo", 10)
F_SM   = ("Helvetica Neue", 9)

NAV = [
    ("home",      "Home"),
    ("organizer", "Organizer"),
    ("scraper",   "Scraper"),
    ("email",     "Email"),
    ("monitor",   "Monitor"),
    ("scheduler", "Scheduler"),
    ("logs",      "Logs"),
]


# ── Reusable widgets ──────────────────────────────────────────────────────────

class Card(tk.Frame):
    def __init__(self, parent, title="", **kw):
        super().__init__(parent, bg=C["card"],
                         highlightbackground=C["border"], highlightthickness=1, **kw)
        if title:
            hdr = tk.Frame(self, bg=C["card2"], height=36)
            hdr.pack(fill="x")
            hdr.pack_propagate(False)
            tk.Frame(hdr, bg=C["accent"], width=3).pack(side="left", fill="y")
            tk.Label(hdr, text=title, bg=C["card2"], fg=C["text"], font=F_H3).pack(
                side="left", padx=12)


class Gauge(tk.Canvas):
    def __init__(self, parent, label="", size=130, **kw):
        super().__init__(parent, width=size, height=size + 26,
                         bg=C["card"], highlightthickness=0, **kw)
        self._size  = size
        self._label = label
        self._value = 0.0
        self._draw()

    def _draw(self):
        sz, v = self._size, self._value
        self.delete("all")
        p  = 14
        cx = sz // 2
        cy = sz // 2

        self.create_arc(p, p, sz-p, sz-p, start=135, extent=270,
                        style=tk.ARC, outline=C["muted"], width=10)

        ext = 270 * (v / 100)
        col = C["green"] if v < 60 else C["yellow"] if v < 85 else C["red"]
        if ext > 0:
            self.create_arc(p, p, sz-p, sz-p, start=135, extent=-ext,
                            style=tk.ARC, outline=col, width=10)

        r = 26
        self.create_oval(cx-r, cy-r, cx+r, cy+r, fill=C["card2"], outline=C["border"])
        self.create_text(cx, cy-4, text=f"{v:.0f}", font=("Helvetica Neue",15,"bold"), fill=C["text"])
        self.create_text(cx, cy+11, text="%", font=F_SM, fill=C["subtext"])
        self.create_text(cx, sz+13, text=self._label, font=F_BOLD, fill=C["subtext"])

    def set_value(self, v):
        self._value = max(0.0, min(100.0, v))
        self._draw()


class PulseDot(tk.Canvas):
    def __init__(self, parent, size=10, **kw):
        super().__init__(parent, width=size, height=size,
                         bg=C["card"], highlightthickness=0, **kw)
        self._size  = size
        self._color = C["muted"]
        self._phase = 0.0
        self._tick()

    def _tick(self):
        s   = self._size
        r   = int((s//2 - 1) * (0.65 + 0.35 * math.sin(self._phase)))
        self.delete("all")
        cx = s // 2
        self.create_oval(cx-r, cx-r, cx+r, cx+r, fill=self._color, outline="")
        self._phase += 0.18
        self.after(70, self._tick)

    def set_color(self, col):
        self._color = col


# ── Dashboard ─────────────────────────────────────────────────────────────────

class Dashboard(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{general_cfg.app_name}  v{general_cfg.version}")
        self.geometry("1280x800")
        self.minsize(1000, 660)
        self.configure(bg=C["bg"])
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self._q: queue.Queue = queue.Queue()
        self._cur = "home"

        self.organizer = self.scraper = self.emailer = self.monitor = self.scheduler = None
        self._pages: dict[str, tk.Frame] = {}
        self._nav_items: dict[str, tuple] = {}

        self._setup_styles()
        self._build_ui()
        self._show("home")
        self._refresh()

    # ── ttk styles ────────────────────────────────────────────────────────────

    def _setup_styles(self):
        s = ttk.Style(self)
        s.theme_use("clam")

        # Buttons
        for name, bg, abg in [
            ("Action.TButton",  C["accent"],   C["accent_dk"]),
            ("Danger.TButton",  C["danger"],   C["danger_dk"]),
            ("Ghost.TButton",   C["card2"],    C["muted"]),
        ]:
            s.configure(name, background=bg, foreground=C["text"],
                        borderwidth=0, focusthickness=0, focuscolor="none",
                        padding=(14, 7), font=F_BOLD, relief="flat")
            s.map(name, background=[("active", abg), ("pressed", abg)],
                  foreground=[("active", C["text"])])

        s.configure("Sm.Ghost.TButton", background=C["card2"], foreground=C["subtext"],
                    borderwidth=0, focusthickness=0, focuscolor="none",
                    padding=(10, 4), font=F_SM, relief="flat")
        s.map("Sm.Ghost.TButton", background=[("active", C["muted"])],
              foreground=[("active", C["text"])])

        # Notebook (unused but set for safety)
        s.configure("TNotebook", background=C["bg"], borderwidth=0)

        # Treeview
        s.configure("T.Treeview", background=C["card"], foreground=C["text"],
                    fieldbackground=C["card"], rowheight=26, borderwidth=0, font=F_UI)
        s.configure("T.Treeview.Heading", background=C["card2"], foreground=C["accent"],
                    font=F_BOLD, relief="flat")
        s.map("T.Treeview", background=[("selected", C["accent"])],
              foreground=[("selected", "white")])

        # Combobox
        s.configure("TCombobox", fieldbackground=C["entry_bg"], background=C["card2"],
                    foreground=C["text"], selectbackground=C["accent"],
                    arrowcolor=C["subtext"], borderwidth=0)
        s.map("TCombobox", fieldbackground=[("readonly", C["entry_bg"])],
              foreground=[("readonly", C["text"])])

        # Scrollbar
        s.configure("TScrollbar", background=C["card2"], troughcolor=C["bg"],
                    borderwidth=0, arrowcolor=C["subtext"])

    # ── Layout ────────────────────────────────────────────────────────────────

    def _build_ui(self):
        # Sidebar
        sb = tk.Frame(self, bg=C["sidebar"], width=190)
        sb.pack(side="left", fill="y")
        sb.pack_propagate(False)

        # Logo
        logo = tk.Frame(sb, bg=C["sidebar"], height=64)
        logo.pack(fill="x")
        logo.pack_propagate(False)
        dot = tk.Canvas(logo, width=28, height=28, bg=C["sidebar"], highlightthickness=0)
        dot.pack(side="left", padx=(16, 8), pady=18)
        dot.create_oval(2, 2, 26, 26, fill=C["accent"], outline="")
        dot.create_text(14, 14, text="A", fill="white", font=("Helvetica Neue", 13, "bold"))
        tk.Label(logo, text=general_cfg.app_name.split()[0], bg=C["sidebar"],
                 fg=C["text"], font=F_H3).pack(side="left", pady=18)

        tk.Frame(sb, bg=C["border"], height=1).pack(fill="x")
        tk.Frame(sb, bg=C["sidebar"], height=8).pack()

        for key, label in NAV:
            self._nav_btn(sb, key, label)

        tk.Frame(sb, bg=C["sidebar"]).pack(fill="both", expand=True)
        tk.Frame(sb, bg=C["border"], height=1).pack(fill="x")
        tk.Label(sb, text=f"v{general_cfg.version}", bg=C["sidebar"],
                 fg=C["muted"], font=F_SM).pack(pady=8)

        # Right pane
        right = tk.Frame(self, bg=C["bg"])
        right.pack(side="left", fill="both", expand=True)

        # Header
        hdr = tk.Frame(right, bg=C["header"], height=52)
        hdr.pack(fill="x")
        hdr.pack_propagate(False)
        self._title_lbl = tk.Label(hdr, text="Home", bg=C["header"],
                                   fg=C["text"], font=F_H2)
        self._title_lbl.pack(side="left", padx=22, pady=12)

        rhs = tk.Frame(hdr, bg=C["header"])
        rhs.pack(side="right", padx=18)
        self._status_var = tk.StringVar(value="Ready")
        self._status_lbl = tk.Label(rhs, textvariable=self._status_var,
                                    bg=C["accent"], fg="white",
                                    font=("Helvetica Neue", 9), padx=10, pady=3)
        self._status_lbl.pack(side="right")
        self._clock_lbl = tk.Label(rhs, text="", bg=C["header"],
                                   fg=C["subtext"], font=F_SM)
        self._clock_lbl.pack(side="right", padx=(0, 14))

        tk.Frame(right, bg=C["accent"], height=2).pack(fill="x")

        self._content = tk.Frame(right, bg=C["bg"])
        self._content.pack(fill="both", expand=True)

        self._build_home()
        self._build_organizer()
        self._build_scraper()
        self._build_email()
        self._build_monitor()
        self._build_scheduler()
        self._build_logs()

    def _nav_btn(self, parent, key, label):
        f = tk.Frame(parent, bg=C["sidebar"], cursor="hand2")
        f.pack(fill="x", padx=6, pady=1)
        inner = tk.Frame(f, bg=C["sidebar"], padx=14, pady=9)
        inner.pack(fill="x")
        lbl = tk.Label(inner, text=label, bg=C["sidebar"], fg=C["subtext"], font=F_UI)
        lbl.pack(side="left")
        ind = tk.Frame(inner, bg=C["sidebar"], width=5, height=5)
        ind.pack(side="right")
        self._nav_items[key] = (f, inner, lbl, ind)

        for w in (f, inner, lbl, ind):
            w.bind("<Button-1>", lambda e, k=key: self._show(k))
            w.bind("<Enter>",    lambda e, k=key: self._nhover(k, True))
            w.bind("<Leave>",    lambda e, k=key: self._nhover(k, False))

    def _nhover(self, key, on):
        if key == self._cur: return
        col = C["card"] if on else C["sidebar"]
        f, inner, lbl, ind = self._nav_items[key]
        for w in (f, inner, lbl, ind): w.config(bg=col)

    def _show(self, key):
        self._cur = key
        for p in self._pages.values(): p.pack_forget()
        self._pages[key].pack(fill="both", expand=True)
        for k, (f, inner, lbl, ind) in self._nav_items.items():
            if k == key:
                col, fg, ic = C["card"], C["accent"], C["accent"]
            else:
                col, fg, ic = C["sidebar"], C["subtext"], C["sidebar"]
            for w in (f, inner, lbl, ind): w.config(bg=col)
            lbl.config(fg=fg); ind.config(bg=ic)
        self._title_lbl.config(text=next(l for k, l in NAV if k == key))

    def _page(self, key):
        fr = tk.Frame(self._content, bg=C["bg"])
        self._pages[key] = fr
        return fr

    def _scroll(self, parent):
        cv  = tk.Canvas(parent, bg=C["bg"], highlightthickness=0)
        vsb = ttk.Scrollbar(parent, orient="vertical", command=cv.yview)
        cv.configure(yscrollcommand=vsb.set)
        vsb.pack(side="right", fill="y")
        cv.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(cv, bg=C["bg"])
        win   = cv.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
        cv.bind("<Configure>",    lambda e: cv.itemconfig(win, width=e.width))
        cv.bind_all("<MouseWheel>",
                    lambda e: cv.yview_scroll(int(-1*(e.delta/120)), "units"))
        return inner

    # ── Widget helpers ────────────────────────────────────────────────────────

    def _btn(self, parent, text, cmd, style="Action.TButton"):
        return ttk.Button(parent, text=text, command=cmd, style=style)

    def _entry(self, parent, width=48):
        e = tk.Entry(parent, bg=C["entry_bg"], fg=C["text"], relief="flat",
                     width=width, font=F_UI, insertbackground=C["text"],
                     highlightbackground=C["border"], highlightthickness=1,
                     highlightcolor=C["accent"])
        return e

    def _label(self, parent, text, font=None, fg=None, bg=None, **kw):
        return tk.Label(parent, text=text, bg=bg or C["card"],
                        fg=fg or C["subtext"], font=font or F_SM, **kw)

    def _logbox(self, parent, height=8):
        box = scrolledtext.ScrolledText(
            parent, height=height, bg=C["entry_bg"], fg=C["text"],
            insertbackground=C["text"], relief="flat",
            font=F_MONO, state="disabled", padx=10, pady=8)
        box.pack(fill="both", expand=True, padx=12, pady=(4, 12))
        return box

    def _append(self, box, msg):
        ts = datetime.now().strftime("%H:%M:%S")
        box.config(state="normal")
        box.insert(tk.END, f"[{ts}]  {msg}\n")
        box.see(tk.END)
        box.config(state="disabled")

    def _status(self, msg):
        self._status_var.set(f"  {msg}  ")

    # ── Home ─────────────────────────────────────────────────────────────────

    def _build_home(self):
        fr = self._page("home")
        sc = self._scroll(fr)

        # Banner
        banner = tk.Frame(sc, bg=C["card2"],
                          highlightbackground=C["border"], highlightthickness=1)
        banner.pack(fill="x", padx=22, pady=(20, 0))
        tk.Label(banner, text="Welcome back", bg=C["card2"], fg=C["subtext"],
                 font=F_SM).pack(anchor="w", padx=20, pady=(14, 0))
        tk.Label(banner, text="Comprehensive Automation Suite",
                 bg=C["card2"], fg=C["text"], font=F_H1).pack(anchor="w", padx=20, pady=(2, 14))

        # Module status
        tk.Label(sc, text="MODULE STATUS", bg=C["bg"], fg=C["muted"],
                 font=("Helvetica Neue", 8, "bold")).pack(anchor="w", padx=26, pady=(20, 6))

        row = tk.Frame(sc, bg=C["bg"])
        row.pack(fill="x", padx=22)

        self._mod_status: dict[str, tuple] = {}
        for name, col in [
            ("File Organizer", C["accent"]),
            ("Web Scraper",    "#06b6d4"),
            ("Email",          "#ec4899"),
            ("System Monitor", C["yellow"]),
            ("Task Scheduler", C["green"]),
        ]:
            card = tk.Frame(row, bg=C["card"],
                            highlightbackground=C["border"], highlightthickness=1)
            card.pack(side="left", fill="both", expand=True, padx=4, pady=2)
            top = tk.Frame(card, bg=C["card"])
            top.pack(fill="x", padx=12, pady=(12, 6))
            ind = tk.Canvas(top, width=8, height=8, bg=C["card"], highlightthickness=0)
            ind.pack(side="left", pady=1)
            ind.create_oval(1, 1, 7, 7, fill=col, outline="")
            tk.Label(top, text=name, bg=C["card"], fg=C["text"],
                     font=F_BOLD).pack(side="left", padx=8)
            dot  = PulseDot(card, size=10)
            dot.config(bg=C["card"])
            stat = tk.Label(card, text="Idle", bg=C["card"],
                            fg=C["subtext"], font=F_SM)
            dot.pack(side="left", padx=(12, 4), pady=(0, 12))
            stat.pack(side="left", pady=(0, 12))
            self._mod_status[name] = (dot, stat)

        # Metrics + Quick Actions
        tk.Label(sc, text="LIVE METRICS", bg=C["bg"], fg=C["muted"],
                 font=("Helvetica Neue", 8, "bold")).pack(anchor="w", padx=26, pady=(22, 6))

        mid = tk.Frame(sc, bg=C["bg"])
        mid.pack(fill="x", padx=22)

        gauge_frame = tk.Frame(mid, bg=C["card"],
                               highlightbackground=C["border"], highlightthickness=1)
        gauge_frame.pack(side="left")
        gi = tk.Frame(gauge_frame, bg=C["card"])
        gi.pack(padx=16, pady=16)
        self._hgauges: dict[str, Gauge] = {}
        for lbl in ("CPU", "RAM", "Disk"):
            g = Gauge(gi, label=lbl, size=128)
            g.pack(side="left", padx=12)
            self._hgauges[lbl] = g

        qa = Card(mid, title="Quick Actions")
        qa.pack(side="left", fill="both", expand=True, padx=(12, 0))
        for txt, cmd, sty in [
            ("Start Organizer",  self._home_start_org,   "Action.TButton"),
            ("Start Monitor",    self._home_start_mon,   "Action.TButton"),
            ("Start Scheduler",  self._home_start_sched, "Action.TButton"),
            ("Stop All",         self._home_stop_all,    "Danger.TButton"),
        ]:
            self._btn(qa, txt, cmd, sty).pack(fill="x", padx=16, pady=5)

    def _home_start_org(self):
        if self.organizer and not self.organizer.is_running:
            threading.Thread(target=self.organizer.start, daemon=True).start()
            self._status("File Organizer started")

    def _home_start_mon(self):
        if self.monitor and not self.monitor.is_running:
            self.monitor.start(); self._status("Monitor started")

    def _home_start_sched(self):
        if self.scheduler and not self.scheduler.is_running:
            self.scheduler.start(); self._status("Scheduler started")

    def _home_stop_all(self):
        for svc in [self.organizer, self.monitor, self.scheduler]:
            if svc and getattr(svc, "is_running", False):
                threading.Thread(target=svc.stop, daemon=True).start()
        self._status("All services stopped")

    # ── Organizer ─────────────────────────────────────────────────────────────

    def _build_organizer(self):
        fr = self._page("organizer")
        sc = self._scroll(fr)

        cfg = Card(sc, title="Organizer Settings")
        cfg.pack(fill="x", padx=22, pady=20)

        for lbl, attr in [("Watch Folder", "_org_watch"), ("Output Folder", "_org_out")]:
            row = tk.Frame(cfg, bg=C["card"])
            row.pack(fill="x", padx=16, pady=5)
            self._label(row, lbl, width=14, anchor="w").pack(side="left")
            e = self._entry(row, 46)
            e.pack(side="left", padx=6)
            setattr(self, attr + "_e", e)
            self._btn(row, "Browse", lambda a=attr: self._browse(a),
                      "Ghost.TButton").pack(side="left", padx=4)

        row = tk.Frame(cfg, bg=C["card"])
        row.pack(fill="x", padx=16, pady=5)
        self._label(row, "Action", width=14, anchor="w").pack(side="left")
        self._org_action = ttk.Combobox(row, values=["move", "copy", "log_only"],
                                        width=14, state="readonly", font=F_UI)
        self._org_action.set("move")
        self._org_action.pack(side="left", padx=6)

        brow = tk.Frame(cfg, bg=C["card"])
        brow.pack(fill="x", padx=16, pady=12)
        self._btn(brow, "Start Watching",   self._org_start).pack(side="left", padx=(0, 6))
        self._btn(brow, "Stop",             self._org_stop,  "Danger.TButton").pack(side="left", padx=6)
        self._btn(brow, "Organise Now",     self._org_once,  "Ghost.TButton").pack(side="left", padx=6)
        self._btn(brow, "Export CSV",       self._org_csv,   "Ghost.TButton").pack(side="left", padx=6)

        act = Card(sc, title="Activity Log")
        act.pack(fill="both", expand=True, padx=22, pady=(0, 20))
        self._org_log = self._logbox(act)

    def _browse(self, attr):
        d = filedialog.askdirectory()
        if d:
            e = getattr(self, attr + "_e")
            e.delete(0, tk.END); e.insert(0, d)

    def _org_start(self):
        if not self.organizer: return
        w = self._org_watch_e.get().strip()
        o = self._org_out_e.get().strip()
        a = self._org_action.get()
        if w: self.organizer.watch_folder  = Path(w)
        if o: self.organizer.output_folder = Path(o)
        if a: self.organizer.action        = a
        threading.Thread(target=self.organizer.start, daemon=True).start()
        self._status("File Organizer watching…")

    def _org_stop(self):
        if self.organizer:
            threading.Thread(target=self.organizer.stop, daemon=True).start()
            self._status("File Organizer stopped")

    def _org_once(self):
        if not self.organizer: return
        def _run():
            n = self.organizer.organize_existing()
            self._q.put(("status", f"Organised {n} files"))
        threading.Thread(target=_run, daemon=True).start()

    def _org_csv(self):
        if self.organizer:
            p = self.organizer.export_csv(); self._status(f"CSV → {p}")

    # ── Scraper ───────────────────────────────────────────────────────────────

    def _build_scraper(self):
        fr = self._page("scraper")
        sc = self._scroll(fr)

        cfg = Card(sc, title="Scrape URLs")
        cfg.pack(fill="x", padx=22, pady=20)

        self._label(cfg, "Enter one URL per line").pack(anchor="w", padx=16, pady=(8, 2))
        self._sc_urls = scrolledtext.ScrolledText(
            cfg, height=5, bg=C["entry_bg"], fg=C["text"],
            insertbackground=C["text"], relief="flat", font=F_MONO, padx=8, pady=6)
        self._sc_urls.pack(fill="x", padx=16, pady=4)

        opts = tk.Frame(cfg, bg=C["card"])
        opts.pack(fill="x", padx=16, pady=4)
        self._sc_sel = tk.BooleanVar()
        self._sc_rob = tk.BooleanVar(value=True)
        for txt, var in [("Force Selenium", self._sc_sel), ("Respect robots.txt", self._sc_rob)]:
            tk.Checkbutton(opts, text=txt, variable=var, bg=C["card"], fg=C["text"],
                           selectcolor=C["entry_bg"], activebackground=C["card"],
                           font=F_UI).pack(side="left", padx=(0, 16))

        brow = tk.Frame(cfg, bg=C["card"])
        brow.pack(fill="x", padx=16, pady=10)
        self._btn(brow, "Scrape",      self._sc_run).pack(side="left", padx=(0, 6))
        self._btn(brow, "Export JSON", self._sc_json, "Ghost.TButton").pack(side="left", padx=6)
        self._btn(brow, "Export CSV",  self._sc_csv,  "Ghost.TButton").pack(side="left", padx=6)
        self._btn(brow, "Clear",       self._sc_clear, "Danger.TButton").pack(side="left", padx=6)

        res = Card(sc, title="Results")
        res.pack(fill="both", expand=True, padx=22, pady=(0, 20))
        self._sc_log = self._logbox(res)

    def _sc_run(self):
        if not self.scraper: return
        urls = [u.strip() for u in self._sc_urls.get("1.0", tk.END).splitlines() if u.strip()]
        if not urls: messagebox.showwarning("No URLs", "Enter at least one URL."); return
        sel = self._sc_sel.get(); rob = self._sc_rob.get()
        self._append(self._sc_log, f"Scraping {len(urls)} URL(s)…")
        def _run():
            self.scraper._respect_robots = rob
            for url in urls:
                r = self.scraper.scrape(url, force_selenium=sel)
                s = "OK" if r.success else "ERR"
                msg = (f"[{s}] {url}\n  Title: {r.title or 'N/A'} | "
                       f"Links: {len(r.links)} | Images: {len(r.images)}"
                       + (f"\n  Error: {r.error}" if r.error else ""))
                self._q.put(("sc_log", msg))
            self._q.put(("status", "Scraping complete"))
        threading.Thread(target=_run, daemon=True).start()

    def _sc_json(self):
        if self.scraper: p = self.scraper.export_json(); self._status(f"JSON → {p}")

    def _sc_csv(self):
        if self.scraper: p = self.scraper.export_csv(); self._status(f"CSV → {p}")

    def _sc_clear(self):
        if self.scraper: self.scraper.clear_results()
        self._sc_log.config(state="normal")
        self._sc_log.delete("1.0", tk.END)
        self._sc_log.config(state="disabled")

    # ── Email ─────────────────────────────────────────────────────────────────

    def _build_email(self):
        fr = self._page("email")
        sc = self._scroll(fr)

        cfg = Card(sc, title="Compose & Send")
        cfg.pack(fill="x", padx=22, pady=20)

        for lbl, attr, w in [("To (comma-sep)", "_em_to", 52), ("Subject", "_em_subj", 52)]:
            row = tk.Frame(cfg, bg=C["card"])
            row.pack(fill="x", padx=16, pady=4)
            self._label(row, lbl, width=16, anchor="w").pack(side="left")
            e = self._entry(row, w)
            e.pack(side="left", padx=6)
            setattr(self, attr + "_e", e)

        row = tk.Frame(cfg, bg=C["card"])
        row.pack(fill="x", padx=16, pady=4)
        self._label(row, "Template", width=16, anchor="w").pack(side="left")
        self._em_tpl = ttk.Combobox(row, values=["basic", "alert", "report"],
                                    width=14, state="readonly", font=F_UI)
        self._em_tpl.set("basic")
        self._em_tpl.pack(side="left", padx=6)

        self._label(cfg, "Body").pack(anchor="w", padx=16, pady=(8, 2))
        self._em_body = scrolledtext.ScrolledText(
            cfg, height=5, bg=C["entry_bg"], fg=C["text"],
            insertbackground=C["text"], relief="flat", font=F_UI, padx=8, pady=6)
        self._em_body.pack(fill="x", padx=16, pady=4)

        brow = tk.Frame(cfg, bg=C["card"])
        brow.pack(fill="x", padx=16, pady=10)
        self._btn(brow, "Send",          self._em_send).pack(side="left", padx=(0, 6))
        self._btn(brow, "Export Log",    self._em_export, "Ghost.TButton").pack(side="left", padx=6)

        log_c = Card(sc, title="Delivery Log")
        log_c.pack(fill="both", expand=True, padx=22, pady=(0, 20))
        self._em_log = self._logbox(log_c)

    def _em_send(self):
        if not self.emailer: return
        to   = [x.strip() for x in self._em_to_e.get().split(",") if x.strip()] or None
        subj = self._em_subj_e.get().strip() or "Automation Suite"
        body = self._em_body.get("1.0", tk.END).strip()
        tpl  = self._em_tpl.get()
        self._append(self._em_log, f"Sending to {to}…")
        def _run():
            ok  = self.emailer.send(to=to, subject=subj, template=tpl,
                                    context={"name": "User", "body": body})
            self._q.put(("em_log", "Sent OK" if ok else "Send failed"))
        threading.Thread(target=_run, daemon=True).start()

    def _em_export(self):
        if self.emailer: p = self.emailer.export_csv(); self._status(f"Log → {p}")

    # ── Monitor ───────────────────────────────────────────────────────────────

    def _build_monitor(self):
        fr = self._page("monitor")
        sc = self._scroll(fr)

        ctrl = tk.Frame(sc, bg=C["bg"])
        ctrl.pack(fill="x", padx=22, pady=(20, 0))
        self._btn(ctrl, "Start",       self._mon_start).pack(side="left", padx=(0, 6))
        self._btn(ctrl, "Stop",        self._mon_stop,     "Danger.TButton").pack(side="left", padx=6)
        self._btn(ctrl, "Export CSV",  self._mon_csv,      "Ghost.TButton").pack(side="left", padx=6)
        self._btn(ctrl, "Export JSON", self._mon_json,     "Ghost.TButton").pack(side="left", padx=6)

        top = tk.Frame(sc, bg=C["bg"])
        top.pack(fill="x", padx=22, pady=14)

        gf = tk.Frame(top, bg=C["card"],
                      highlightbackground=C["border"], highlightthickness=1)
        gf.pack(side="left")
        gi = tk.Frame(gf, bg=C["card"])
        gi.pack(padx=16, pady=16)
        self._mgauges: dict[str, Gauge] = {}
        for lbl in ("CPU", "RAM", "Disk"):
            g = Gauge(gi, label=lbl, size=136)
            g.pack(side="left", padx=12)
            self._mgauges[lbl] = g

        net = Card(top, title="Network I/O")
        net.pack(side="left", fill="both", expand=True, padx=(12, 0))
        self._net_lbl = tk.Label(net, text="Upload:    0.000 MB/s\nDownload:  0.000 MB/s",
                                 bg=C["card"], fg=C["accent"], font=("Menlo", 13), justify="left")
        self._net_lbl.pack(padx=20, pady=20, anchor="w")

        proc = Card(sc, title="Top Processes  (by CPU)")
        proc.pack(fill="x", padx=22, pady=(0, 12))
        cols = ("PID", "Name", "CPU %", "Mem %")
        self._proc_tree = ttk.Treeview(proc, columns=cols, show="headings",
                                       height=5, style="T.Treeview")
        for col, w in zip(cols, [80, 220, 110, 110]):
            self._proc_tree.heading(col, text=col)
            self._proc_tree.column(col, width=w, anchor="center")
        self._proc_tree.pack(fill="x", padx=16, pady=(4, 12))

        alrt = Card(sc, title="Alert Log")
        alrt.pack(fill="both", expand=True, padx=22, pady=(0, 20))
        self._alert_log = self._logbox(alrt)

    def _mon_start(self):
        if self.monitor and not self.monitor.is_running:
            self.monitor.start(); self._status("Monitor started")

    def _mon_stop(self):
        if self.monitor and self.monitor.is_running:
            threading.Thread(target=self.monitor.stop, daemon=True).start()
            self._status("Monitor stopped")

    def _mon_csv(self):
        if self.monitor: p = self.monitor.export_csv(); self._status(f"CSV → {p}")

    def _mon_json(self):
        if self.monitor: p = self.monitor.export_json(); self._status(f"JSON → {p}")

    # ── Scheduler ─────────────────────────────────────────────────────────────

    def _build_scheduler(self):
        fr = self._page("scheduler")
        sc = self._scroll(fr)

        add = Card(sc, title="Add New Task")
        add.pack(fill="x", padx=22, pady=20)

        row = tk.Frame(add, bg=C["card"])
        row.pack(fill="x", padx=16, pady=8)
        for lbl, attr, w in [("Task Name", "_sk_name", 26), ("Interval (every:5:minutes)", "_sk_interval", 26)]:
            self._label(row, lbl).pack(side="left", padx=(0, 6))
            e = self._entry(row, w)
            e.pack(side="left", padx=(0, 14))
            setattr(self, attr + "_e", e)

        brow = tk.Frame(add, bg=C["card"])
        brow.pack(fill="x", padx=16, pady=(0, 12))
        self._btn(brow, "Add Demo Task",   self._sk_add).pack(side="left", padx=(0, 6))
        self._btn(brow, "Start Scheduler", self._sk_start).pack(side="left", padx=6)
        self._btn(brow, "Stop",            self._sk_stop, "Danger.TButton").pack(side="left", padx=6)

        tasks = Card(sc, title="Scheduled Tasks")
        tasks.pack(fill="both", expand=True, padx=22, pady=(0, 12))

        cols = ("ID", "Name", "Interval", "Enabled", "Runs", "Last Run", "Status")
        self._sk_tree = ttk.Treeview(tasks, columns=cols, show="headings",
                                     height=8, style="T.Treeview")
        for col, w in zip(cols, [70, 160, 160, 70, 60, 180, 100]):
            self._sk_tree.heading(col, text=col)
            self._sk_tree.column(col, width=w, anchor="center")
        self._sk_tree.pack(fill="both", expand=True, padx=16, pady=(4, 4))

        act = tk.Frame(tasks, bg=C["card2"])
        act.pack(fill="x", padx=16, pady=8)
        for txt, cmd in [("Enable", self._sk_enable), ("Disable", self._sk_disable),
                         ("Run Now", self._sk_run_now)]:
            self._btn(act, txt, cmd, "Ghost.TButton").pack(side="left", padx=(0, 4))
        self._btn(act, "Remove", self._sk_remove, "Danger.TButton").pack(side="left", padx=4)

    def _sk_add(self):
        if not self.scheduler: return
        name = getattr(self, "_sk_name_e").get().strip() or "Demo Task"
        ivl  = getattr(self, "_sk_interval_e").get().strip() or "every:30:seconds"
        ctr  = {"n": 0}
        def _job():
            ctr["n"] += 1
            log.info("Task '%s' ran %d time(s)", name, ctr["n"])
        self.scheduler.add_task(name, _job, ivl)
        self._status(f"Task '{name}' added")
        self._refresh_tree()

    def _sk_start(self):
        if self.scheduler and not self.scheduler.is_running:
            self.scheduler.start(); self._status("Scheduler started")

    def _sk_stop(self):
        if self.scheduler:
            threading.Thread(target=self.scheduler.stop, daemon=True).start()
            self._status("Scheduler stopped")

    def _sk_sel_id(self):
        sel = self._sk_tree.selection()
        return self._sk_tree.item(sel[0])["values"][0] if sel else None

    def _sk_enable(self):
        tid = self._sk_sel_id()
        if tid and self.scheduler: self.scheduler.enable_task(str(tid))

    def _sk_disable(self):
        tid = self._sk_sel_id()
        if tid and self.scheduler: self.scheduler.disable_task(str(tid))

    def _sk_run_now(self):
        tid = self._sk_sel_id()
        if tid and self.scheduler:
            threading.Thread(target=self.scheduler.run_now, args=(str(tid),), daemon=True).start()

    def _sk_remove(self):
        tid = self._sk_sel_id()
        if tid and self.scheduler:
            self.scheduler.remove_task(str(tid)); self._refresh_tree()

    def _refresh_tree(self):
        if not self.scheduler: return
        for r in self._sk_tree.get_children(): self._sk_tree.delete(r)
        for t in self.scheduler.get_tasks():
            self._sk_tree.insert("", "end", values=(
                t["task_id"], t["name"], t["interval"],
                "Yes" if t["enabled"] else "No",
                t["run_count"], t["last_run"] or "—", t["last_status"]))

    # ── Logs ──────────────────────────────────────────────────────────────────

    def _build_logs(self):
        fr = self._page("logs")

        ctrl = tk.Frame(fr, bg=C["bg"])
        ctrl.pack(fill="x", padx=22, pady=14)
        tk.Label(ctrl, text="Log file:", bg=C["bg"], fg=C["subtext"], font=F_SM).pack(side="left")
        self._log_var = tk.StringVar()
        files = [str(p) for p in sorted(Path("logs").glob("*.log"))] if Path("logs").exists() else []
        self._log_cb = ttk.Combobox(ctrl, textvariable=self._log_var, values=files,
                                    width=34, state="readonly", font=F_UI)
        if files: self._log_cb.set(files[0])
        self._log_cb.pack(side="left", padx=8)
        self._btn(ctrl, "Refresh",   self._log_refresh, "Ghost.TButton").pack(side="left", padx=4)
        self._btn(ctrl, "Auto-tail", self._log_toggle,  "Ghost.TButton").pack(side="left", padx=4)

        card = Card(fr, title="Log Output")
        card.pack(fill="both", expand=True, padx=22, pady=(0, 20))
        self._log_view = scrolledtext.ScrolledText(
            card, bg=C["entry_bg"], fg=C["accent"], insertbackground=C["text"],
            relief="flat", font=F_MONO, state="disabled", padx=10, pady=8)
        self._log_view.pack(fill="both", expand=True, padx=12, pady=(4, 12))

        self._log_tail = False
        self._log_refresh()

    def _log_refresh(self):
        path = self._log_var.get()
        if not path or not Path(path).exists(): return
        try:
            lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()[-200:]
            self._log_view.config(state="normal")
            self._log_view.delete("1.0", tk.END)
            self._log_view.insert(tk.END, "\n".join(lines))
            self._log_view.see(tk.END)
            self._log_view.config(state="disabled")
        except OSError: pass

    def _log_toggle(self):
        self._log_tail = not self._log_tail

    # ── Refresh loop ──────────────────────────────────────────────────────────

    def _refresh(self):
        self._clock_lbl.config(text=datetime.now().strftime("%a %d %b  %H:%M:%S"))
        self._drain_q()
        self._update_monitor()
        self._refresh_tree()
        self._update_mod_status()
        if self._log_tail: self._log_refresh()
        self.after(gui_cfg.refresh_interval, self._refresh)

    def _drain_q(self):
        while not self._q.empty():
            try:
                kind, msg = self._q.get_nowait()
                if kind == "status":       self._status(msg)
                elif kind == "sc_log":     self._append(self._sc_log, msg)
                elif kind == "em_log":     self._append(self._em_log, msg)
            except queue.Empty: break

    def _update_monitor(self):
        if not self.monitor: return
        snap = self.monitor.latest()
        if not snap: return
        for lbl, val in [("CPU", snap.cpu_pct), ("RAM", snap.ram_pct), ("Disk", snap.disk_pct)]:
            self._mgauges[lbl].set_value(val)
            self._hgauges[lbl].set_value(val)
        self._net_lbl.config(
            text=f"Upload:    {snap.net_mbps_sent:.3f} MB/s\nDownload:  {snap.net_mbps_recv:.3f} MB/s")
        for a in snap.alerts: self._append(self._alert_log, f"ALERT  {a}")
        for r in self._proc_tree.get_children(): self._proc_tree.delete(r)
        for p in snap.top_processes:
            self._proc_tree.insert("", "end", values=(
                p.get("pid"), p.get("name"),
                f"{(p.get('cpu_percent') or 0):.1f}",
                f"{(p.get('memory_percent') or 0):.1f}"))

    def _update_mod_status(self):
        for name, svc in [("File Organizer", self.organizer),
                          ("System Monitor", self.monitor),
                          ("Task Scheduler", self.scheduler)]:
            if name not in self._mod_status: continue
            dot, lbl = self._mod_status[name]
            if svc is None:
                dot.set_color(C["muted"]); lbl.config(text="Idle", fg=C["subtext"])
            elif getattr(svc, "is_running", False):
                dot.set_color(C["green"]); lbl.config(text="Running", fg=C["green"])
            else:
                dot.set_color(C["red"]); lbl.config(text="Stopped", fg=C["red"])
        for name, svc in [("Web Scraper", self.scraper), ("Email", self.emailer)]:
            if name in self._mod_status:
                dot, lbl = self._mod_status[name]
                dot.set_color(C["green"] if svc else C["muted"])
                lbl.config(text="Ready" if svc else "Idle",
                           fg=C["green"] if svc else C["subtext"])

    def _on_close(self):
        if messagebox.askokcancel("Quit", "Stop all services and exit?"):
            for svc in [self.organizer, self.monitor, self.scheduler]:
                if svc and getattr(svc, "is_running", False):
                    try: svc.stop()
                    except Exception: pass
            self.destroy()


if __name__ == "__main__":
    Dashboard().mainloop()
