#!/usr/bin/env python3
"""
NickName Sniper v2
Generuje nicki i na bieżąco sprawdza, czy są wolne - na wielu platformach naraz.

Wymagania: Python 3.8+ (tkinter jest w standardowej instalacji). Żadnych pip install.
Uruchomienie: python nick_sniper.py

Dodawanie platformy: napisz funkcję check_xxx(nick) -> (status, info),
a potem dopisz ją do słownika PLATFORMS (razem z walidatorem i minimalnym opóźnieniem).
"""

import ctypes
import itertools
import json
import os
import queue
import random
import re
import string
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import urllib.error
import urllib.request
from collections import deque
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

# ============================================================================
# STATUSY I HTTP
# ============================================================================
AVAILABLE = "WOLNY"
TAKEN = "ZAJĘTY"
RATE = "LIMIT"
ERROR = "BŁĄD"

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"


def http_request(url, timeout=10, headers=None):
    """Zwraca (kod_http, treść). Kod 0 = błąd sieci."""
    h = {"User-Agent": UA, "Accept": "application/json, text/html;q=0.9, */*;q=0.5"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", "replace")
        except Exception:
            body = ""
        return e.code, body
    except Exception as e:  # brak internetu, timeout itp.
        return 0, str(e)


# ============================================================================
# PLATFORMY  (walidator zwraca None gdy nick jest poprawny, inaczej opis błędu)
# ============================================================================
def rx_validator(pattern, msg):
    return lambda n: None if re.fullmatch(pattern, n) else msg


def validate_roblox(n):
    if not re.fullmatch(r"[A-Za-z0-9_]{3,20}", n):
        return "3-20 znaków: litery, cyfry, _"
    if n.startswith("_") or n.endswith("_") or n.count("_") > 1:
        return "_ tylko jeden i nie na brzegach"
    return None


def check_minecraft(n):
    code, _ = http_request("https://api.minecraftservices.com/minecraft/profile/lookup/name/" + n)
    if code == 200:
        return TAKEN, ""
    if code == 404:
        return AVAILABLE, ""
    if code == 429:
        return RATE, "limit zapytań"
    return ERROR, f"HTTP {code}"


def check_roblox(n):
    url = ("https://auth.roblox.com/v1/usernames/validate?Username=" + n +
           "&Birthday=2000-01-01&Context=Signup")
    code, body = http_request(url)
    if code == 429:
        return RATE, "limit zapytań"
    if code != 200:
        return ERROR, f"HTTP {code}"
    try:
        c = json.loads(body).get("code")
    except Exception:
        return ERROR, "zła odpowiedź"
    if c == 0:
        return AVAILABLE, ""
    if c == 1:
        return TAKEN, ""
    return ERROR, "odrzucony przez Roblox"


def check_github(n):
    code, _ = http_request("https://github.com/" + n)
    if code == 200:
        return TAKEN, ""
    if code == 404:
        return AVAILABLE, ""
    if code in (403, 429):
        return RATE, "limit zapytań"
    return ERROR, f"HTTP {code}"


def check_steam(n):
    code, body = http_request("https://steamcommunity.com/id/" + n, headers={"Accept-Language": "en"})
    if code == 429:
        return RATE, "limit zapytań"
    if code != 200:
        return ERROR, f"HTTP {code}"
    if "could not be found" in body:
        return AVAILABLE, "custom URL (heurystyka)"
    return TAKEN, ""


def check_reddit(n):
    code, body = http_request("https://www.reddit.com/api/username_available.json?user=" + n)
    if code == 429:
        return RATE, "limit zapytań"
    if code == 403:
        return ERROR, "Reddit blokuje zapytania"
    if code != 200:
        return ERROR, f"HTTP {code}"
    b = body.strip().lower()
    if b == "true":
        return AVAILABLE, ""
    if b == "false":
        return TAKEN, ""
    return ERROR, "zła odpowiedź"


def check_chess(n):
    code, _ = http_request("https://api.chess.com/pub/player/" + n.lower())
    if code == 200:
        return TAKEN, ""
    if code == 404:
        return AVAILABLE, ""
    if code == 429:
        return RATE, "limit zapytań"
    return ERROR, f"HTTP {code}"


class Platform:
    def __init__(self, validate, check, min_delay):
        self.validate = validate
        self.check = check
        self.min_delay = min_delay


PLATFORMS = {
    "Minecraft": Platform(rx_validator(r"[A-Za-z0-9_]{3,16}", "3-16 znaków: litery, cyfry, _"), check_minecraft, 0.8),
    "Roblox": Platform(validate_roblox, check_roblox, 0.5),
    "GitHub": Platform(rx_validator(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?", "litery, cyfry, - (nie na brzegach)"), check_github, 0.8),
    "Steam": Platform(rx_validator(r"[A-Za-z0-9_-]{3,32}", "3-32 znaki: litery, cyfry, _ -"), check_steam, 1.5),
    "Reddit": Platform(rx_validator(r"[A-Za-z0-9_-]{3,20}", "3-20 znaków: litery, cyfry, _ -"), check_reddit, 2.0),
    "Chess.com": Platform(rx_validator(r"[A-Za-z0-9_-]{3,25}", "3-25 znaków: litery, cyfry, _ -"), check_chess, 0.4),
}


# ============================================================================
# GENERATORY NICKÓW (leniwe - nicki powstają dopiero gdy są potrzebne)
# ============================================================================
SMALL_SPACE = 200_000


def random_source(min_len, max_len, charset, prefix, suffix):
    """Zwraca (liczba_możliwości_lub_None, fabryka_iteratora)."""
    fixed = len(prefix) + len(suffix)
    bodies = [L - fixed for L in range(min_len, max_len + 1) if L - fixed >= 0]
    space = sum(len(charset) ** b for b in bodies)

    if space <= SMALL_SPACE:
        def factory():
            items = [prefix + "".join(p) + suffix
                     for b in bodies for p in itertools.product(charset, repeat=b)]
            random.shuffle(items)
            return iter(items)
        return space, factory

    def factory():
        seen = set()
        while True:
            b = random.choice(bodies)
            s = prefix + "".join(random.choices(charset, k=b)) + suffix
            if s in seen:
                continue
            seen.add(s)
            yield s
    return None, factory


def pattern_source(pattern):
    """? = litera, # = cyfra, * = litera lub cyfra, inne znaki wpisują się dosłownie."""
    sets = []
    for ch in pattern:
        if ch == "?":
            sets.append(string.ascii_lowercase)
        elif ch == "#":
            sets.append(string.digits)
        elif ch == "*":
            sets.append(string.ascii_lowercase + string.digits)
        else:
            sets.append(ch)
    total = 1
    for s in sets:
        total *= len(s)

    if total <= 2_000_000:
        return total, lambda: ("".join(p) for p in itertools.product(*sets))

    def factory():
        seen = set()
        while True:
            s = "".join(random.choice(x) for x in sets)
            if s in seen:
                continue
            seen.add(s)
            yield s
    return None, factory


# ============================================================================
# SILNIK: producent generuje -> wiele wątków sprawdza jednocześnie
# ============================================================================
class Limiter:
    """Pilnuje odstępu między zapytaniami do jednej platformy (wspólny dla wszystkich wątków)."""

    def __init__(self, delay):
        self.delay = delay
        self.lock = threading.Lock()
        self.next_time = 0.0

    def wait(self, stop_event):
        with self.lock:
            now = time.monotonic()
            t = max(self.next_time, now)
            self.next_time = t + self.delay
            sleep_for = t - now
        if sleep_for > 0:
            return not stop_event.wait(sleep_for)
        return not stop_event.is_set()

    def block(self, seconds):
        with self.lock:
            self.next_time = max(self.next_time, time.monotonic() + seconds)


class Runner:
    def __init__(self, cfg, events):
        self.cfg = cfg
        self.events = events
        self.stop_event = threading.Event()
        self.producer_done = threading.Event()
        self.lock = threading.Lock()
        self.stats = {"checked": 0, "free": 0, "taken": 0, "errors": 0, "processed": 0}
        self.limiters = {p: Limiter(max(cfg["delay"], PLATFORMS[p].min_delay)) for p in cfg["platforms"]}
        self.q = queue.Queue(maxsize=max(4, cfg["threads"] * 3))
        self.workers = []

        mode = cfg["mode"]
        if mode == "random":
            self.total, self.source = random_source(cfg["min_len"], cfg["max_len"], cfg["charset"],
                                                    cfg["prefix"], cfg["suffix"])
        elif mode == "pattern":
            self.total, self.source = pattern_source(cfg["pattern"])
        else:
            nicks = cfg["nicks"]
            self.total = len(nicks)
            self.source = lambda: iter(nicks)

    def snapshot(self):
        with self.lock:
            return dict(self.stats)

    def start(self):
        threading.Thread(target=self._producer, daemon=True).start()
        for _ in range(self.cfg["threads"]):
            t = threading.Thread(target=self._worker, daemon=True)
            t.start()
            self.workers.append(t)
        threading.Thread(target=self._supervisor, daemon=True).start()

    def stop(self):
        self.stop_event.set()

    def _supervisor(self):
        for w in self.workers:
            w.join()
        self.events.put(("done",))

    def _producer(self):
        try:
            while not self.stop_event.is_set():
                for nick in self.source():
                    while not self.stop_event.is_set():
                        try:
                            self.q.put(nick, timeout=0.3)
                            break
                        except queue.Full:
                            pass
                    if self.stop_event.is_set():
                        return
                if not self.cfg["repeat"]:
                    break
                while not self.q.empty() and not self.stop_event.is_set():
                    self.stop_event.wait(0.2)
                for left in range(self.cfg["interval"], 0, -1):
                    self.events.put(("status", f"Monitor: kolejne sprawdzenie za {left}s"))
                    if self.stop_event.wait(1):
                        return
        finally:
            self.producer_done.set()

    def _worker(self):
        while not self.stop_event.is_set():
            try:
                nick = self.q.get(timeout=0.3)
            except queue.Empty:
                if self.producer_done.is_set() and self.q.empty():
                    return
                continue
            for p in self.cfg["platforms"]:
                if self.stop_event.is_set():
                    return
                if PLATFORMS[p].validate(nick):
                    continue  # nick niezgodny z zasadami platformy - nie marnujemy zapytania
                status, info = self._check(p, nick)
                with self.lock:
                    self.stats["checked"] += 1
                    if status == AVAILABLE:
                        self.stats["free"] += 1
                    elif status == TAKEN:
                        self.stats["taken"] += 1
                    else:
                        self.stats["errors"] += 1
                self.events.put(("row", nick, p, status, info))
                if status == AVAILABLE:
                    self.events.put(("hit", nick, p))
            with self.lock:
                self.stats["processed"] += 1

    def _check(self, platform, nick):
        lim = self.limiters[platform]
        info = ""
        for attempt in range(3):
            if not lim.wait(self.stop_event):
                return ERROR, "przerwano"
            status, info = PLATFORMS[platform].check(nick)
            if status != RATE:
                return status, info
            pause = 8 * (attempt + 1)
            lim.block(pause)
            self.events.put(("status", f"Limit zapytań ({platform}) - pauza {pause}s"))
        return RATE, info


# ============================================================================
# GUI - motyw i widgety
# ============================================================================
C = dict(
    bg="#0d0f14", panel="#14171f", card="#1a1e28", card2="#242936", input="#0f1218",
    border="#2a3040", text="#e8eaf0", muted="#8b92a6", accent="#7c5cff",
    accent_hover="#9078ff", green="#2fd47a", red="#ff5d6c", red_hover="#ff7683",
    yellow="#f5b942", disabled="#2a2f3d",
)


class FlatButton(tk.Label):
    def __init__(self, parent, text, command, bg, hover, fg="#ffffff", font=None, padx=16, pady=9):
        super().__init__(parent, text=text, bg=bg, fg=fg, font=font, padx=padx, pady=pady, cursor="hand2")
        self._bg, self._hover, self._fg, self._cmd = bg, hover, fg, command
        self._enabled = True
        self.bind("<Enter>", lambda e: self._enabled and self.configure(bg=self._hover))
        self.bind("<Leave>", lambda e: self._enabled and self.configure(bg=self._bg))
        self.bind("<ButtonRelease-1>", self._click)

    def _click(self, _e):
        if self._enabled and self._cmd:
            self._cmd()

    def set_enabled(self, on):
        self._enabled = on
        self.configure(bg=self._bg if on else C["disabled"],
                       fg=self._fg if on else C["muted"],
                       cursor="hand2" if on else "arrow")


class Chip(tk.Label):
    """Przełącznik w kształcie przycisku (włączony = fioletowy)."""

    def __init__(self, parent, text, value=False, font=None, on_change=None, padx=10, pady=6):
        super().__init__(parent, text=text, font=font, padx=padx, pady=pady, cursor="hand2")
        self.on = value
        self._cb = on_change
        self.bind("<Button-1>", self._toggle)
        self._paint()

    def _toggle(self, _e):
        self.on = not self.on
        self._paint()
        if self._cb:
            self._cb(self.on)

    def _paint(self):
        if self.on:
            self.configure(bg=C["accent"], fg="#ffffff")
        else:
            self.configure(bg=C["card2"], fg=C["muted"])


class Segmented(tk.Frame):
    """Wybór jednej opcji z kilku."""

    def __init__(self, parent, options, command, font):
        super().__init__(parent, bg=C["card2"])
        self.labels = {}
        self.command = command
        self.value = None
        for key, text in options:
            lb = tk.Label(self, text=text, font=font, padx=10, pady=6, cursor="hand2")
            lb.pack(side="left", expand=True, fill="x", padx=2, pady=2)
            lb.bind("<Button-1>", lambda e, k=key: self.select(k))
            self.labels[key] = lb

    def select(self, key):
        self.value = key
        for k, lb in self.labels.items():
            if k == key:
                lb.configure(bg=C["accent"], fg="#ffffff")
            else:
                lb.configure(bg=C["card2"], fg=C["muted"])
        self.command(key)


# ============================================================================
# APLIKACJA
# ============================================================================
class App(tk.Tk):
    def __init__(self):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)  # ostry obraz na Windows
        except Exception:
            pass
        super().__init__()
        self.title("NickName Sniper")
        self.geometry("1180x760")
        self.minsize(1050, 680)
        self.configure(bg=C["bg"])

        fams = set(tkfont.families())
        ui = next((f for f in ("Segoe UI", "SF Pro Text", "Helvetica Neue", "Ubuntu", "DejaVu Sans") if f in fams), "Helvetica")
        mono = next((f for f in ("Consolas", "Menlo", "DejaVu Sans Mono") if f in fams), "Courier")
        self.f = {
            "base": (ui, 10), "small": (ui, 9), "bold": (ui, 10, "bold"),
            "sec": (ui, 8, "bold"), "title": (ui, 17, "bold"), "big": (ui, 20, "bold"),
            "card_title": (ui, 11, "bold"), "mono": (mono, 10),
        }

        self.events = queue.Queue()
        self.runner = None
        self.running = False
        self.t0 = self.t_end = None
        self.samples = deque()
        self.notified = set()
        self.hit_count = 0
        self.save_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wolne_nicki.txt")

        self._style()
        self._build_header()
        self._build_sidebar()
        self._build_main()
        self.source_seg.select("random")
        self.after(150, self._poll)

    # ------------------------------------------------------------------ styl
    def _style(self):
        s = ttk.Style(self)
        try:
            s.theme_use("clam")
        except tk.TclError:
            pass
        s.configure("Treeview", background=C["card"], fieldbackground=C["card"], foreground=C["text"],
                    rowheight=27, borderwidth=0, relief="flat", font=self.f["base"])
        s.map("Treeview", background=[("selected", "#3a3170")], foreground=[("selected", "#ffffff")])
        s.configure("Treeview.Heading", background=C["card2"], foreground=C["muted"], relief="flat",
                    borderwidth=0, font=self.f["sec"], padding=(8, 6))
        s.map("Treeview.Heading", background=[("active", C["card2"])])
        s.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        s.configure("Dark.Vertical.TScrollbar", background=C["card2"], troughcolor=C["card"],
                    bordercolor=C["card"], arrowcolor=C["muted"], lightcolor=C["card2"],
                    darkcolor=C["card2"], gripcount=0, relief="flat")
        s.map("Dark.Vertical.TScrollbar", background=[("active", C["border"])])
        s.configure("Dark.Horizontal.TProgressbar", troughcolor=C["card"], background=C["accent"],
                    bordercolor=C["bg"], lightcolor=C["accent"], darkcolor=C["accent"], thickness=5)

    # --------------------------------------------------------------- helpers
    def _entry(self, parent, var, width=10):
        return tk.Entry(parent, textvariable=var, width=width, bg=C["input"], fg=C["text"],
                        insertbackground=C["text"], relief="flat", highlightthickness=1,
                        highlightbackground=C["border"], highlightcolor=C["accent"], font=self.f["base"])

    def _spin(self, parent, var, lo, hi, inc=1, width=5):
        return tk.Spinbox(parent, from_=lo, to=hi, increment=inc, textvariable=var, width=width,
                          bg=C["input"], fg=C["text"], buttonbackground=C["card2"], relief="flat",
                          highlightthickness=1, highlightbackground=C["border"], highlightcolor=C["accent"],
                          insertbackground=C["text"], font=self.f["base"], justify="center")

    def _label(self, parent, text, muted=True, font=None, bg=None):
        return tk.Label(parent, text=text, fg=C["muted"] if muted else C["text"],
                        bg=bg or C["panel"], font=font or self.f["small"])

    def _section(self, parent, text):
        tk.Label(parent, text=text.upper(), fg=C["muted"], bg=C["panel"], font=self.f["sec"]).pack(
            anchor="w", pady=(14, 6))

    @staticmethod
    def _num(var, default, cast=int):
        try:
            return cast(float(var.get()))
        except (ValueError, tk.TclError):
            return default

    # ---------------------------------------------------------------- nagłówek
    def _build_header(self):
        h = tk.Frame(self, bg=C["bg"])
        h.pack(side="top", fill="x", padx=22, pady=(16, 10))
        tk.Label(h, text="◎", fg=C["accent"], bg=C["bg"], font=(self.f["title"][0], 22, "bold")).pack(side="left")
        box = tk.Frame(h, bg=C["bg"])
        box.pack(side="left", padx=10)
        tk.Label(box, text="NickName Sniper", fg=C["text"], bg=C["bg"], font=self.f["title"]).pack(anchor="w")
        tk.Label(box, text="Generuj nicki i sprawdzaj ich dostępność na żywo", fg=C["muted"],
                 bg=C["bg"], font=self.f["small"]).pack(anchor="w")
        self.banner = tk.Label(h, text="", fg=C["green"], bg=C["bg"], font=self.f["card_title"], padx=14, pady=8)
        self.banner.pack(side="right")

    # ---------------------------------------------------------------- sidebar
    def _build_sidebar(self):
        side = tk.Frame(self, bg=C["panel"], width=340)
        side.pack(side="left", fill="y", padx=(22, 0), pady=(0, 18))
        side.pack_propagate(False)
        inner = tk.Frame(side, bg=C["panel"])
        inner.pack(fill="both", expand=True, padx=18, pady=(4, 16))

        # przyciski przypięte na dole
        btns = tk.Frame(inner, bg=C["panel"])
        btns.pack(side="bottom", fill="x", pady=(10, 0))
        self.btn_start = FlatButton(btns, "▶  Start", self.start, C["accent"], C["accent_hover"], font=self.f["bold"])
        self.btn_start.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.btn_stop = FlatButton(btns, "■  Stop", self.stop, C["red"], C["red_hover"], font=self.f["bold"])
        self.btn_stop.pack(side="left", fill="x", expand=True, padx=(6, 0))
        self.btn_stop.set_enabled(False)

        # platformy
        self._section(inner, "Platformy")
        grid = tk.Frame(inner, bg=C["panel"])
        grid.pack(fill="x")
        self.plat_chips = {}
        for i, name in enumerate(PLATFORMS):
            chip = Chip(grid, name, value=name in ("Minecraft", "Roblox"), font=self.f["small"])
            chip.grid(row=i // 3, column=i % 3, padx=3, pady=3, sticky="ew")
            self.plat_chips[name] = chip
        for c in range(3):
            grid.grid_columnconfigure(c, weight=1, uniform="plat")

        # źródło nicków
        self._section(inner, "Źródło nicków")
        self.source_seg = Segmented(inner, [("random", "Losowe"), ("pattern", "Wzorzec"), ("list", "Lista")],
                                    self._switch_source, self.f["small"])
        self.source_seg.pack(fill="x")
        self.src_box = tk.Frame(inner, bg=C["panel"], height=190)
        self.src_box.pack(fill="x", pady=(10, 0))
        self.src_box.pack_propagate(False)
        self.src_frames = {
            "random": self._build_random(self.src_box),
            "pattern": self._build_pattern(self.src_box),
            "list": self._build_list(self.src_box),
        }

        # wydajność
        self._section(inner, "Wydajność")
        perf = tk.Frame(inner, bg=C["panel"])
        perf.pack(fill="x")
        self.threads_var = tk.StringVar(value="4")
        self.delay_var = tk.StringVar(value="0.8")
        self._label(perf, "Wątki").grid(row=0, column=0, sticky="w")
        self._spin(perf, self.threads_var, 1, 16, 1, 5).grid(row=0, column=1, padx=(6, 18))
        self._label(perf, "Odstęp (s)").grid(row=0, column=2, sticky="w")
        self._spin(perf, self.delay_var, 0.0, 10.0, 0.1, 5).grid(row=0, column=3, padx=6)

        opts = tk.Frame(inner, bg=C["panel"])
        opts.pack(fill="x", pady=(10, 0))
        self.chip_save = Chip(opts, "Zapisuj wolne do pliku", value=True, font=self.f["small"])
        self.chip_save.pack(side="left", padx=(0, 6))
        self.chip_sound = Chip(opts, "Dźwięk", value=True, font=self.f["small"])
        self.chip_sound.pack(side="left")

    def _build_random(self, parent):
        f = tk.Frame(parent, bg=C["panel"])
        self.min_len = tk.StringVar(value="3")
        self.max_len = tk.StringVar(value="4")
        r = tk.Frame(f, bg=C["panel"])
        r.pack(fill="x")
        self._label(r, "Długość od").pack(side="left")
        self._spin(r, self.min_len, 1, 30, 1, 4).pack(side="left", padx=6)
        self._label(r, "do").pack(side="left")
        self._spin(r, self.max_len, 1, 30, 1, 4).pack(side="left", padx=6)

        self._label(f, "Znaki").pack(anchor="w", pady=(10, 4))
        cr = tk.Frame(f, bg=C["panel"])
        cr.pack(fill="x")
        self.cs_letters = Chip(cr, "a-z", value=True, font=self.f["small"])
        self.cs_digits = Chip(cr, "0-9", value=False, font=self.f["small"])
        self.cs_under = Chip(cr, "_", value=False, font=self.f["small"], padx=14)
        for c in (self.cs_letters, self.cs_digits, self.cs_under):
            c.pack(side="left", padx=(0, 6))

        pr = tk.Frame(f, bg=C["panel"])
        pr.pack(fill="x", pady=(12, 0))
        self.prefix_var = tk.StringVar()
        self.suffix_var = tk.StringVar()
        self._label(pr, "Początek").grid(row=0, column=0, sticky="w")
        self._entry(pr, self.prefix_var, 8).grid(row=0, column=1, padx=(6, 14))
        self._label(pr, "Koniec").grid(row=0, column=2, sticky="w")
        self._entry(pr, self.suffix_var, 8).grid(row=0, column=3, padx=6)
        return f

    def _build_pattern(self, parent):
        f = tk.Frame(parent, bg=C["panel"])
        self.pattern_var = tk.StringVar(value="ab??")
        self._label(f, "Wzorzec").pack(anchor="w")
        e = self._entry(f, self.pattern_var, 22)
        e.configure(font=self.f["mono"])
        e.pack(anchor="w", pady=(4, 8), ipady=4)
        tk.Label(f, text="?  = litera\n#  = cyfra\n*  = litera lub cyfra\nreszta znaków wpisuje się dosłownie\n\nnp.  x_??  →  x_aa, x_ab, ...",
                 justify="left", fg=C["muted"], bg=C["panel"], font=self.f["small"]).pack(anchor="w")
        return f

    def _build_list(self, parent):
        f = tk.Frame(parent, bg=C["panel"])
        self.list_text = tk.Text(f, height=5, width=10, bg=C["input"], fg=C["text"], insertbackground=C["text"],
                                 relief="flat", highlightthickness=1, highlightbackground=C["border"],
                                 highlightcolor=C["accent"], font=self.f["mono"], padx=6, pady=4)
        self.list_text.pack(fill="x")
        row = tk.Frame(f, bg=C["panel"])
        row.pack(fill="x", pady=(8, 0))
        FlatButton(row, "Wczytaj .txt", self._load_file, C["card2"], C["border"], font=self.f["small"],
                   padx=10, pady=5).pack(side="left")
        FlatButton(row, "Wyczyść", lambda: self.list_text.delete("1.0", "end"), C["card2"], C["border"],
                   font=self.f["small"], padx=10, pady=5).pack(side="left", padx=6)

        mon = tk.Frame(f, bg=C["panel"])
        mon.pack(fill="x", pady=(10, 0))
        self.chip_repeat = Chip(mon, "Monitor (powtarzaj)", value=False, font=self.f["small"])
        self.chip_repeat.pack(side="left")
        self.interval_var = tk.StringVar(value="60")
        self._label(mon, "co").pack(side="left", padx=(8, 4))
        self._spin(mon, self.interval_var, 10, 3600, 10, 5).pack(side="left")
        self._label(mon, "s").pack(side="left", padx=3)
        return f

    def _switch_source(self, key):
        for k, fr in self.src_frames.items():
            fr.pack_forget()
        self.src_frames[key].pack(fill="both", expand=True)

    def _load_file(self):
        path = filedialog.askopenfilename(filetypes=[("Pliki tekstowe", "*.txt"), ("Wszystkie", "*.*")])
        if path:
            with open(path, encoding="utf-8", errors="ignore") as f:
                self.list_text.delete("1.0", "end")
                self.list_text.insert("1.0", "\n".join(l.strip() for l in f if l.strip()))

    # ---------------------------------------------------------------- główny panel
    def _build_main(self):
        main = tk.Frame(self, bg=C["bg"])
        main.pack(side="left", fill="both", expand=True, padx=22, pady=(0, 18))
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(2, weight=3)
        main.grid_rowconfigure(3, weight=2)

        # statystyki
        stats = tk.Frame(main, bg=C["bg"])
        stats.grid(row=0, column=0, sticky="ew")
        self.stat = {}
        for i, (key, cap, color) in enumerate([
            ("checked", "Sprawdzone", C["text"]), ("free", "Wolne", C["green"]),
            ("taken", "Zajęte", C["muted"]), ("errors", "Błędy / limity", C["yellow"]),
            ("speed", "Zapytań / s", C["accent_hover"]), ("time", "Czas", C["text"]),
        ]):
            stats.grid_columnconfigure(i, weight=1, uniform="stat")
            card = tk.Frame(stats, bg=C["card"], highlightthickness=1, highlightbackground=C["border"])
            card.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 8, 0))
            v = tk.Label(card, text="0", font=self.f["big"], fg=color, bg=C["card"])
            v.pack(anchor="w", padx=14, pady=(10, 0))
            tk.Label(card, text=cap, font=self.f["small"], fg=C["muted"], bg=C["card"]).pack(
                anchor="w", padx=14, pady=(0, 10))
            self.stat[key] = v
        self.stat["time"].configure(text="00:00")
        self.stat["speed"].configure(text="0.0")

        # pasek postępu
        self.progress = ttk.Progressbar(main, style="Dark.Horizontal.TProgressbar", mode="determinate", maximum=100)
        self.progress.grid(row=1, column=0, sticky="ew", pady=(12, 12))

        # wolne nicki
        hits_card, hits_head = self._card(main, "✔  Wolne nicki")
        hits_card.grid(row=2, column=0, sticky="nsew")
        self.hits_count = tk.Label(hits_head, text="0", fg=C["green"], bg=C["card"], font=self.f["card_title"])
        self.hits_count.pack(side="left", padx=8)
        for text, cmd in (("Wyczyść", self._clear_hits), ("Eksportuj", self._export_hits), ("Kopiuj", self._copy_hits)):
            FlatButton(hits_head, text, cmd, C["card2"], C["border"], font=self.f["small"], padx=10, pady=4).pack(
                side="right", padx=(6, 0))
        wrap, self.hits = self._tree(hits_card, [
            ("nick", "NICK", 260, "w"), ("platform", "PLATFORMA", 140, "w"), ("time", "ZNALEZIONO", 110, "w")])
        wrap.pack(fill="both", expand=True, padx=1, pady=(0, 1))
        self.hits.tag_configure("hit", foreground=C["green"])
        self.hits.bind("<Double-1>", lambda e: self._copy_hits(selected_only=True))

        # log na żywo
        log_card, _ = self._card(main, "Na żywo")
        log_card.grid(row=3, column=0, sticky="nsew", pady=(12, 0))
        wrap, self.log = self._tree(log_card, [
            ("nick", "NICK", 200, "w"), ("platform", "PLATFORMA", 120, "w"), ("status", "STATUS", 110, "w"),
            ("info", "INFO", 260, "w"), ("time", "CZAS", 90, "w")])
        wrap.pack(fill="both", expand=True, padx=1, pady=(0, 1))
        self.log.tag_configure("free", foreground=C["green"])
        self.log.tag_configure("taken", foreground=C["muted"])
        self.log.tag_configure("err", foreground=C["yellow"])

        self.status_var = tk.StringVar(value="Gotowy. Wybierz platformy i źródło nicków, potem kliknij Start.")
        tk.Label(main, textvariable=self.status_var, fg=C["muted"], bg=C["bg"], font=self.f["small"],
                 anchor="w").grid(row=4, column=0, sticky="ew", pady=(10, 0))

    def _card(self, parent, title):
        card = tk.Frame(parent, bg=C["card"], highlightthickness=1, highlightbackground=C["border"])
        head = tk.Frame(card, bg=C["card"])
        head.pack(fill="x", padx=14, pady=(10, 8))
        tk.Label(head, text=title, fg=C["text"], bg=C["card"], font=self.f["card_title"]).pack(side="left")
        return card, head

    def _tree(self, parent, cols):
        wrap = tk.Frame(parent, bg=C["card"])
        tree = ttk.Treeview(wrap, columns=[c[0] for c in cols], show="headings", selectmode="extended")
        for key, title, width, anchor in cols:
            tree.heading(key, text=title, anchor="w")
            tree.column(key, width=width, anchor=anchor, stretch=key in ("nick", "info"))
        sb = ttk.Scrollbar(wrap, orient="vertical", command=tree.yview, style="Dark.Vertical.TScrollbar")
        tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        tree.pack(side="left", fill="both", expand=True)
        return wrap, tree

    # ---------------------------------------------------------------- akcje: wolne nicki
    def _hit_rows(self, selected_only=False):
        ids = self.hits.selection() if selected_only else ()
        if not ids:
            ids = self.hits.get_children("")
        return [(self.hits.set(i, "nick"), self.hits.set(i, "platform")) for i in ids]

    def _copy_hits(self, selected_only=False):
        rows = self._hit_rows(selected_only)
        if not rows:
            return
        text = "\n".join(n for n, _ in rows)
        self.clipboard_clear()
        self.clipboard_append(text)
        self.status_var.set(f"Skopiowano {len(rows)} nick(ów) do schowka.")

    def _export_hits(self):
        rows = self._hit_rows()
        if not rows:
            messagebox.showinfo("Eksport", "Brak wolnych nicków do zapisania.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".txt", initialfile="wolne_nicki.txt")
        if path:
            with open(path, "w", encoding="utf-8") as f:
                for n, p in rows:
                    f.write(f"{n}\t{p}\n")
            self.status_var.set(f"Zapisano {len(rows)} wpisów do {path}")

    def _clear_hits(self):
        self.hits.delete(*self.hits.get_children(""))
        self.hit_count = 0
        self.hits_count.configure(text="0")

    # ---------------------------------------------------------------- start / stop
    def start(self):
        if self.running:
            return
        platforms = [n for n, c in self.plat_chips.items() if c.on]
        if not platforms:
            messagebox.showwarning("Brak platform", "Zaznacz co najmniej jedną platformę.")
            return

        mode = self.source_seg.value
        cfg = {"mode": mode, "platforms": platforms, "repeat": False, "interval": 60,
               "threads": max(1, min(16, self._num(self.threads_var, 4))),
               "delay": max(0.0, self._num(self.delay_var, 0.8, float))}

        if mode == "random":
            mn, mx = self._num(self.min_len, 3), self._num(self.max_len, 4)
            charset = ((string.ascii_lowercase if self.cs_letters.on else "") +
                       (string.digits if self.cs_digits.on else "") + ("_" if self.cs_under.on else ""))
            prefix = self.prefix_var.get().strip().lower()
            suffix = self.suffix_var.get().strip().lower()
            if not charset:
                messagebox.showwarning("Znaki", "Wybierz przynajmniej jeden zestaw znaków.")
                return
            if mn < 1 or mx < mn or mx > 30:
                messagebox.showwarning("Długość", "Podaj poprawny zakres długości (1-30, od ≤ do).")
                return
            if len(prefix) + len(suffix) > mx:
                messagebox.showwarning("Długość", "Początek + koniec są dłuższe niż maksymalna długość nicku.")
                return
            cfg.update(min_len=mn, max_len=mx, charset=charset, prefix=prefix, suffix=suffix)
        elif mode == "pattern":
            pat = self.pattern_var.get().strip().lower()
            if not pat:
                messagebox.showwarning("Wzorzec", "Wpisz wzorzec, np. ab??")
                return
            cfg["pattern"] = pat
        else:
            nicks, seen = [], set()
            for n in self.list_text.get("1.0", "end").split():
                if n.lower() not in seen:
                    seen.add(n.lower())
                    nicks.append(n)
            if not nicks:
                messagebox.showwarning("Lista", "Wpisz lub wczytaj listę nicków.")
                return
            cfg["nicks"] = nicks
            cfg["repeat"] = self.chip_repeat.on
            cfg["interval"] = max(10, self._num(self.interval_var, 60))

        self.events = queue.Queue()
        self.runner = Runner(cfg, self.events)
        self.notified.clear()
        self.samples.clear()
        self.running = True
        self.t0, self.t_end = time.monotonic(), None
        self.btn_start.set_enabled(False)
        self.btn_stop.set_enabled(True)
        self.progress.stop()
        if self.runner.total is None or cfg["repeat"]:
            self.progress.configure(mode="indeterminate")
            self.progress.start(14)
        else:
            self.progress.configure(mode="determinate", value=0)
        self.status_var.set("Działa...")
        self.runner.start()

    def stop(self):
        if self.runner and self.running:
            self.runner.stop()
            self.btn_stop.set_enabled(False)
            self.status_var.set("Zatrzymywanie...")

    # ---------------------------------------------------------------- pętla UI
    def _poll(self):
        try:
            for _ in range(300):
                ev = self.events.get_nowait()
                kind = ev[0]
                if kind == "row":
                    self._on_row(*ev[1:])
                elif kind == "hit":
                    self._on_hit(*ev[1:])
                elif kind == "status":
                    if self.running:
                        self.status_var.set(ev[1])
                elif kind == "done":
                    self._on_done()
        except queue.Empty:
            pass
        self._refresh_stats()
        self.after(150, self._poll)

    def _refresh_stats(self):
        if not self.runner:
            return
        s = self.runner.snapshot()
        self.stat["checked"].configure(text=f"{s['checked']:,}".replace(",", " "))
        self.stat["free"].configure(text=str(s["free"]))
        self.stat["taken"].configure(text=f"{s['taken']:,}".replace(",", " "))
        self.stat["errors"].configure(text=str(s["errors"]))

        now = time.monotonic()
        if self.running:
            self.samples.append((now, s["checked"]))
            while self.samples and now - self.samples[0][0] > 6:
                self.samples.popleft()
            speed = 0.0
            if len(self.samples) > 1:
                dt = self.samples[-1][0] - self.samples[0][0]
                if dt > 0.5:
                    speed = (self.samples[-1][1] - self.samples[0][1]) / dt
            self.stat["speed"].configure(text=f"{speed:.1f}")
        end = self.t_end if self.t_end else now
        if self.t0:
            el = int(end - self.t0)
            self.stat["time"].configure(text=f"{el // 3600:02d}:{el % 3600 // 60:02d}:{el % 60:02d}"
                                        if el >= 3600 else f"{el // 60:02d}:{el % 60:02d}")

        total = self.runner.total
        if total and not self.runner.cfg["repeat"]:
            self.progress.configure(value=min(100, 100 * s["processed"] / total))

    def _on_row(self, nick, platform, status, info):
        if status == AVAILABLE:
            tag = "free"
        elif status == TAKEN:
            tag = "taken"
        else:
            tag = "err"
        self.log.insert("", 0, values=(nick, platform, status, info, datetime.now().strftime("%H:%M:%S")),
                        tags=(tag,))
        kids = self.log.get_children("")
        if len(kids) > 300:
            self.log.delete(kids[-1])

    def _on_hit(self, nick, platform):
        key = (nick.lower(), platform)
        if key in self.notified:
            return
        self.notified.add(key)
        now = datetime.now().strftime("%H:%M:%S")
        self.hits.insert("", 0, values=(nick, platform, now), tags=("hit",))
        self.hit_count += 1
        self.hits_count.configure(text=str(self.hit_count))

        if self.chip_save.on:
            try:
                with open(self.save_path, "a", encoding="utf-8") as f:
                    f.write(f"{nick}\t{platform}\t{datetime.now():%Y-%m-%d %H:%M:%S}\n")
            except OSError:
                pass
        if self.chip_sound.on:
            self.bell()
        self.banner.configure(text=f"✔  {nick} jest wolny na {platform}", bg="#16402b")
        self.after(2500, lambda: self.banner.configure(bg=C["bg"]))

        cfg = self.runner.cfg if self.runner else {}
        if cfg.get("mode") == "list" and cfg.get("repeat"):
            self.after(50, lambda: messagebox.showinfo("Wolny nick!", f"'{nick}' jest wolny na {platform}!"))

    def _on_done(self):
        self.running = False
        self.t_end = time.monotonic()
        self.progress.stop()
        self.progress.configure(mode="determinate")
        total = self.runner.total if self.runner else None
        s = self.runner.snapshot() if self.runner else {}
        if total and not self.runner.stop_event.is_set():
            self.progress.configure(value=100)
        else:
            self.progress.configure(value=0)
        self.btn_start.set_enabled(True)
        self.btn_stop.set_enabled(False)
        self.status_var.set(f"Zakończono. Sprawdzono {s.get('checked', 0)}, wolnych: {s.get('free', 0)}.")


if __name__ == "__main__":
    App().mainloop()
