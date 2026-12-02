#!/usr/bin/env python3
"""
FEET SNIPER
Generuje nicki i na bieżąco sprawdza, czy są wolne - na wielu platformach naraz.

Wymagania: Python 3.8+ (tkinter jest w standardowej instalacji).
Opcjonalnie:  pip install pillow   (własne tło w dowolnym formacie: jpg/png/webp)

Własne tło: kliknij "Zmień tło" albo połóż plik tlo.png / tlo.jpg obok skryptu.
Dodawanie platformy: napisz funkcję check_xxx(nick) -> (status, info)
i dopisz ją do słownika PLATFORMS (razem z walidatorem i minimalnym opóźnieniem).
"""

import ctypes
import itertools
import json
import math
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
import urllib.parse
import urllib.request
from collections import deque
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

try:
    from PIL import Image, ImageDraw, ImageTk
    HAVE_PIL = True
except Exception:  # Pillow nie jest wymagany
    HAVE_PIL = False

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS_FILE = os.path.join(HERE, "feet_sniper_settings.json")

# ============================================================================
# STATUSY I HTTP
# ============================================================================
AVAILABLE = "WOLNY"
TAKEN = "ZAJĘTY"
RATE = "LIMIT"
ERROR = "BŁĄD"

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"
RUNTIME = {"epic_token": ""}  # wartości ustawiane z GUI przed startem


def http_request(url, timeout=10, headers=None, data=None):
    """Zwraca (kod_http, treść). Kod 0 = błąd sieci. Z `data` robi POST."""
    h = {"User-Agent": UA, "Accept": "application/json, text/html;q=0.9, */*;q=0.5"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h, data=data)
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


def validate_discord(n):
    if not re.fullmatch(r"[A-Za-z0-9_.]{2,32}", n) or ".." in n:
        return "2-32 znaki: litery, cyfry, _ . (bez ..)"
    return None


def _simple(code_map, code, info_rate="limit zapytań"):
    """Pomocnik: mapuje kod HTTP na (status, info)."""
    if code in code_map:
        return code_map[code], ""
    if code == 429:
        return RATE, info_rate
    return ERROR, f"HTTP {code}"


def check_minecraft(n):
    code, _ = http_request("https://api.minecraftservices.com/minecraft/profile/lookup/name/" + n)
    return _simple({200: TAKEN, 404: AVAILABLE}, code)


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


def check_discord(n):
    payload = json.dumps({"username": n.lower()}).encode()
    code, body = http_request("https://discord.com/api/v9/unique-username/username-attempt-unauthed",
                              data=payload, headers={"Content-Type": "application/json"})
    if code == 429:
        return RATE, "limit zapytań (Discord jest bardzo restrykcyjny)"
    if code != 200:
        return ERROR, f"HTTP {code}"
    try:
        taken = json.loads(body).get("taken")
    except Exception:
        return ERROR, "zła odpowiedź"
    if taken is False:
        return AVAILABLE, ""
    if taken is True:
        return TAKEN, ""
    return ERROR, "zła odpowiedź"


def check_epic(n):
    tok = RUNTIME.get("epic_token", "").strip()
    if not tok:
        return ERROR, "brak tokenu Epic"
    url = ("https://account-public-service-prod.ol.epicgames.com/account/api/public/account/displayName/"
           + urllib.parse.quote(n))
    code, _ = http_request(url, headers={"Authorization": "Bearer " + tok})
    if code in (401, 403):
        return ERROR, "token wygasł lub jest zły"
    return _simple({200: TAKEN, 404: AVAILABLE}, code)


def check_twitch(n):
    code, _ = http_request("https://passport.twitch.tv/usernames/" + n + "?users_service=true")
    return _simple({200: TAKEN, 204: AVAILABLE}, code)


def check_github(n):
    code, _ = http_request("https://github.com/" + n)
    if code == 403:
        return RATE, "limit zapytań"
    return _simple({200: TAKEN, 404: AVAILABLE}, code)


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
    if code == 403:
        return ERROR, "Reddit blokuje zapytania"
    if code != 200:
        return _simple({}, code)
    b = body.strip().lower()
    if b == "true":
        return AVAILABLE, ""
    if b == "false":
        return TAKEN, ""
    return ERROR, "zła odpowiedź"


def check_chess(n):
    code, _ = http_request("https://api.chess.com/pub/player/" + n.lower())
    return _simple({200: TAKEN, 404: AVAILABLE}, code)


def check_lichess(n):
    code, _ = http_request("https://lichess.org/api/user/" + n)
    return _simple({200: TAKEN, 404: AVAILABLE}, code)


class Platform:
    def __init__(self, validate, check, min_delay):
        self.validate, self.check, self.min_delay = validate, check, min_delay


PLATFORMS = {
    "Minecraft": Platform(rx_validator(r"[A-Za-z0-9_]{3,16}", "3-16 znaków: litery, cyfry, _"), check_minecraft, 0.8),
    "Roblox": Platform(validate_roblox, check_roblox, 0.5),
    "Discord": Platform(validate_discord, check_discord, 3.0),
    "Epic Games": Platform(rx_validator(r"[A-Za-z0-9_.-]{3,16}", "3-16 znaków: litery, cyfry, _ . -"), check_epic, 1.0),
    "Twitch": Platform(rx_validator(r"[A-Za-z0-9_]{4,25}", "4-25 znaków: litery, cyfry, _"), check_twitch, 0.6),
    "GitHub": Platform(rx_validator(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?", "litery, cyfry, - (nie na brzegach)"), check_github, 0.8),
    "Steam": Platform(rx_validator(r"[A-Za-z0-9_-]{3,32}", "3-32 znaki: litery, cyfry, _ -"), check_steam, 1.5),
    "Reddit": Platform(rx_validator(r"[A-Za-z0-9_-]{3,20}", "3-20 znaków: litery, cyfry, _ -"), check_reddit, 2.0),
    "Chess.com": Platform(rx_validator(r"[A-Za-z0-9_-]{3,25}", "3-25 znaków: litery, cyfry, _ -"), check_chess, 0.4),
    "Lichess": Platform(rx_validator(r"[A-Za-z][A-Za-z0-9_-]{1,28}[A-Za-z0-9]", "3-30 znaków, zaczyna się literą"), check_lichess, 1.0),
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
# GRAFIKA: nocne miasto, księżyc i anime-dziewczyna rysowane w całości kodem
# (oryginalna ilustracja - bez żadnych plików graficznych)
# ============================================================================
def _hexrgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def lerp_color(a, b, t):
    ra, rb = _hexrgb(a), _hexrgb(b)
    return "#%02x%02x%02x" % tuple(int(ra[i] + (rb[i] - ra[i]) * t) for i in range(3))


def grad(stops, t):
    for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
        if t <= t1:
            return lerp_color(c0, c1, (t - t0) / (t1 - t0) if t1 > t0 else 0)
    return stops[-1][1]


def _cr(p0, p1, p2, p3, t):
    t2, t3 = t * t, t * t * t
    return tuple(0.5 * ((2 * p1[i]) + (-p0[i] + p2[i]) * t +
                        (2 * p0[i] - 5 * p1[i] + 4 * p2[i] - p3[i]) * t2 +
                        (-p0[i] + 3 * p1[i] - 3 * p2[i] + p3[i]) * t3) for i in (0, 1))


def spline(pts, closed=True, n=7):
    """Wygładza kontur przechodzący przez punkty. Punkt (x, y, 1) = ostry róg."""
    P = [(p[0], p[1]) for p in pts]
    sharp = [i for i, p in enumerate(pts) if len(p) > 2 and p[2]]
    m = len(P)

    def run(seq):
        ext = [seq[0]] + seq + [seq[-1]]
        out = []
        for i in range(1, len(ext) - 2):
            for k in range(n):
                out.append(_cr(ext[i - 1], ext[i], ext[i + 1], ext[i + 2], k / n))
        out.append(seq[-1])
        return out

    if not closed:
        return run(P)
    if not sharp:
        return [_cr(P[i - 1], P[i], P[(i + 1) % m], P[(i + 2) % m], k / n) for i in range(m) for k in range(n)]
    s0 = sharp[0]
    P2 = P[s0:] + P[:s0]
    sh = sorted((i - s0) % m for i in sharp)
    bounds = sh + [m]
    out = []
    for j in range(len(sh)):
        a, b = bounds[j], bounds[j + 1]
        seq = P2[a:b + 1] if b < m else P2[a:] + [P2[0]]
        out += run(seq)[:-1]
    return out


def _mir(pts):
    return [(-p[0], p[1]) + tuple(p[2:]) for p in pts]


class Pen:
    """Rysuje w układzie lokalnym (środek twarzy = 0,0) z przesunięciem i skalą."""

    def __init__(self, c, cx, cy, s):
        self.c, self.cx, self.cy, self.s = c, cx, cy, s

    def _flat(self, pts):
        out = []
        for x, y in pts:
            out += [self.cx + x * self.s, self.cy + y * self.s]
        return out

    def poly(self, pts, fill, closed=True, n=7):
        self.c.create_polygon(self._flat(spline(pts, closed, n)), fill=fill, outline="")

    def oval(self, x, y, rx, ry, fill, outline=""):
        s = self.s
        self.c.create_oval(self.cx + (x - rx) * s, self.cy + (y - ry) * s,
                           self.cx + (x + rx) * s, self.cy + (y + ry) * s, fill=fill, outline=outline)

    def line(self, pts, color, width):
        self.c.create_line(self._flat(spline(pts, False, 7)), fill=color,
                           width=max(1, width * self.s), capstyle="round", joinstyle="round")


def sparkle(c, x, y, r, color):
    k = r * 0.22
    c.create_polygon([x, y - r, x + k, y - k, x + r, y, x + k, y + k, x, y + r,
                      x - k, y + k, x - r, y, x - k, y - k], fill=color, outline="")


def draw_girl(c, cx, cy, s):
    p = Pen(c, cx, cy, s)
    HAIR_D, HAIR, HAIR_L = "#5b2a8c", "#8a3fd1", "#b777f2"
    SKIN, SKIN_S, NAVY = "#ffe5d9", "#f3c2b6", "#1c2048"

    # włosy z tyłu
    p.poly([(-100, -20), (-92, -72), (-52, -102), (0, -110), (52, -102), (92, -72), (100, -20),
            (114, 60), (106, 140), (90, 240), (-90, 240), (-106, 140), (-114, 60)], HAIR_D)
    # szyja i mundurek
    p.poly([(-18, 56), (18, 56), (22, 104), (0, 118), (-22, 104)], SKIN_S)
    p.poly([(-34, 96, 1), (-90, 112), (-140, 150), (-170, 240, 1), (170, 240, 1), (140, 150), (90, 112), (34, 96, 1)], NAVY)
    flap = [(-36, 97, 1), (-92, 116), (-118, 148, 1), (-70, 152), (-30, 138), (0, 124, 1)]
    p.poly(flap, "#eef0ff")
    p.poly(_mir(flap), "#eef0ff")
    p.poly([(-62, 122, 1), (-96, 132), (-108, 146, 1), (-80, 142)], "#ff4f7a")   # paski na kołnierzu
    p.poly(_mir([(-62, 122, 1), (-96, 132), (-108, 146, 1), (-80, 142)]), "#ff4f7a")
    loop = [(0, 128, 1), (-26, 114), (-34, 130), (-24, 146), (0, 133, 1)]
    p.poly(loop, "#ff4f7a")
    p.poly(_mir(loop), "#ff4f7a")
    p.poly([(-6, 134, 1), (-16, 168), (-3, 162), (3, 134, 1)], "#e0305f")
    p.poly([(6, 134, 1), (17, 170), (3, 163), (-3, 134, 1)], "#e0305f")
    p.oval(0, 130, 8, 7, "#e0305f")

    # twarz
    p.poly([(-50, -30), (-48, 10), (-36, 44), (-14, 66), (0, 70), (14, 66), (36, 44), (48, 10), (50, -30),
            (40, -58), (0, -66), (-40, -58)], SKIN)
    p.oval(-33, 36, 11, 5.5, "#ffb3c4")
    p.oval(33, 36, 11, 5.5, "#ffb3c4")
    p.line([(-2.5, 37), (0, 39.5), (2.5, 37)], SKIN_S, 2)
    p.poly([(-8, 51), (0, 54), (8, 51), (5, 60), (0, 62.5), (-5, 60)], "#c93a5e")
    p.oval(0, 59.5, 3.4, 1.8, "#ff8fa6")
    p.oval(0, 55.3, 3.4, 0.9, "#ffffff")

    # oczy
    for sg in (-1, 1):
        ex, ey = sg * 25, 10

        def E(pts):
            return [(ex + sg * x, ey + y) + tuple(rest) for (x, y, *rest) in pts]
        p.poly(E([(-13, -2), (-7, -11), (5, -13), (13, -5), (11, 6), (0, 14), (-9, 10)]), "#ffffff")
        p.oval(ex + sg * 1, ey + 1.5, 10.6, 13, "#3b1d7a")
        p.oval(ex + sg * 1, ey + 3.5, 8.6, 10.5, "#7a47e3")
        p.oval(ex + sg * 1, ey + 7, 6.5, 5.5, "#c59bff")
        p.oval(ex + sg * 1, ey + 0.5, 4.6, 6.4, "#1b0f3e")
        p.oval(ex - sg * 3, ey - 5, 4.4, 4.4, "#ffffff")
        p.oval(ex + sg * 5, ey + 6, 2.1, 2.1, "#ffffff")
        p.poly(E([(-13, -2, 1), (-8, -11), (2, -15), (11, -13), (18, -7, 1),
                  (12, -9.5), (2, -11.5), (-7, -8)]), "#26102f")
        p.line(E([(-9, 11), (0, 15), (10, 7)]), "#e9a9a0", 1.2)
        p.line([(ex - sg * 11, ey - 27), (ex, ey - 31.5), (ex + sg * 11, ey - 28)], HAIR_D, 3)

    # grzywka
    bangs = [(-62, -30, 1), (-64, -70), (-40, -98), (0, -106), (40, -98), (64, -70), (62, -30, 1),
             (52, -50, 1), (40, -20, 1), (28, -48, 1), (14, -13, 1), (2, -46, 1), (-10, -24, 1),
             (-22, -48, 1), (-36, -18, 1), (-48, -50, 1)]
    p.poly(bangs, HAIR)
    lock = [(-52, -30, 1), (-50, 20), (-54, 70), (-64, 125), (-76, 165, 1), (-98, 120), (-106, 50), (-98, -30), (-84, -62)]
    p.poly(lock, HAIR)
    p.poly(_mir(lock), HAIR)
    # refleksy na włosach
    p.poly([(-34, -88), (-8, -98), (22, -94), (-6, -88)], HAIR_L)
    p.poly([(-90, 10), (-86, 60), (-80, 120), (-92, 70)], HAIR_L)
    p.poly([(90, 10), (86, 60), (80, 120), (92, 70)], HAIR_D)
    # kokardka we włosach
    bow = [(-66, -62, 1), (-96, -82), (-100, -50, 1)]
    p.poly(bow, "#ff6fae")
    p.poly([(-66, -62, 1), (-44, -90), (-36, -62, 1)], "#ff6fae")
    p.oval(-66, -62, 7, 7, "#ff3f8e")


def draw_scene(c, w, h):
    rnd = random.Random(7)
    SKY = [(0, "#0b0820"), (0.55, "#34146a"), (0.88, "#a13a9c"), (1, "#e8719f")]
    bands = 56
    for i in range(bands):
        c.create_rectangle(0, h * i / bands, w, h * (i + 1) / bands + 1, fill=grad(SKY, i / (bands - 1)), outline="")
    # gwiazdy
    for _ in range(max(30, w // 14)):
        x, y, r = rnd.uniform(0, w), rnd.uniform(0, h * 0.62), rnd.choice((0.8, 1.0, 1.4, 1.8))
        c.create_oval(x - r, y - r, x + r, y + r, fill=rnd.choice(("#ffffff", "#ffd1ec", "#cfc2ff")), outline="")
    # księżyc z poświatą
    mx, my, R = w - 150, h * 0.46, h * 0.40
    for k, col in enumerate(("#3b1a6e", "#4a2284", "#5b2b9a", "#7239b4", "#9250cb", "#b872de")):
        rr = R + (6 - k) * 9
        c.create_oval(mx - rr, my - rr, mx + rr, my + rr, fill=col, outline="")
    c.create_oval(mx - R, my - R, mx + R, my + R, fill="#ffe8f3", outline="")
    for dx, dy, rr in ((-0.35, -0.2, 0.16), (0.28, 0.25, 0.2), (0.1, -0.45, 0.09)):
        c.create_oval(mx + (dx - rr) * R, my + (dy - rr) * R, mx + (dx + rr) * R, my + (dy + rr) * R,
                      fill="#f5d2e6", outline="")
    # panorama miasta
    x = -10
    while x < w:
        bw, bh = rnd.randint(20, 40), rnd.randint(26, 78)
        c.create_rectangle(x, h - bh, x + bw, h, fill="#170d36", outline="")
        for wy in range(int(h - bh + 6), int(h - 6), 11):
            for wx in range(int(x + 5), int(x + bw - 5), 9):
                if rnd.random() < 0.35:
                    c.create_rectangle(wx, wy, wx + 3, wy + 4, fill=rnd.choice(("#ffd86b", "#ff9ecb", "#9fd8ff")), outline="")
        x += bw + rnd.randint(0, 6)
    # dziewczyna + błyski
    gx, gy, gs = mx, h * 0.45, h / 255
    draw_girl(c, gx, gy, gs)
    for dx, dy, r, col in ((-140, -60, 9, "#ffffff"), (-120, 30, 6, "#ffb7dd"), (130, -75, 8, "#ffffff"),
                           (150, 10, 5, "#ffd1ec"), (-165, -15, 5, "#cfc2ff")):
        sparkle(c, gx + dx * gs / 0.85, gy + dy * gs / 0.85, r * h / 230, col)
    c.create_rectangle(0, h - 2, w, h, fill="#7c5cff", outline="")


# ============================================================================
# GUI - motyw i widgety
# ============================================================================
C = dict(
    bg="#0d0f14", panel="#14171f", card="#1a1e28", card2="#242936", input="#0f1218",
    border="#2a3040", text="#e8eaf0", muted="#8b92a6", accent="#7c5cff",
    accent_hover="#9078ff", green="#2fd47a", red="#ff5d6c", red_hover="#ff7683",
    yellow="#f5b942", disabled="#2a2f3d", pink="#ff6fae",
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
        self.set(not self.on)

    def set(self, value):
        self.on = value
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


class ScrollFrame(tk.Frame):
    """Ramka z przewijaniem kółkiem myszy (bez widocznego paska)."""

    def __init__(self, parent, bg):
        super().__init__(parent, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self.win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.win, width=e.width))
        self.bind("<Enter>", self._bind_wheel)
        self.bind("<Leave>", self._unbind_wheel)

    def _bind_wheel(self, _e):
        self.bind_all("<MouseWheel>", self._wheel)
        self.bind_all("<Button-4>", self._wheel)
        self.bind_all("<Button-5>", self._wheel)

    def _unbind_wheel(self, _e):
        self.unbind_all("<MouseWheel>")
        self.unbind_all("<Button-4>")
        self.unbind_all("<Button-5>")

    def _wheel(self, e):
        if self.inner.winfo_reqheight() <= self.canvas.winfo_height():
            return
        up = e.num == 4 or getattr(e, "delta", 0) > 0
        self.canvas.yview_scroll(-2 if up else 2, "units")


# ============================================================================
# APLIKACJA
# ============================================================================
HERO_H = 230


class App(tk.Tk):
    def __init__(self):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)  # ostry obraz na Windows
        except Exception:
            pass
        super().__init__()
        self.title("Feet Sniper")
        self.geometry("1240x860")
        self.minsize(1120, 760)
        self.configure(bg=C["bg"])

        fams = set(tkfont.families())
        ui = next((f for f in ("Segoe UI", "SF Pro Text", "Helvetica Neue", "Ubuntu", "DejaVu Sans") if f in fams), "Helvetica")
        mono = next((f for f in ("Consolas", "Menlo", "DejaVu Sans Mono") if f in fams), "Courier")
        self.f = {
            "base": (ui, 10), "small": (ui, 9), "bold": (ui, 10, "bold"),
            "sec": (ui, 8, "bold"), "big": (ui, 20, "bold"), "card_title": (ui, 11, "bold"),
            "mono": (mono, 10), "logo": (ui, 30, "bold"), "logo_sub": (ui, 11),
        }

        self.settings = self._load_settings()
        self.events = queue.Queue()
        self.runner = None
        self.running = False
        self.t0 = self.t_end = None
        self.samples = deque()
        self.notified = set()
        self.hit_count = 0
        self.save_path = os.path.join(HERE, "wolne_nicki.txt")
        self.petals = []
        self._bg_cache = (None, None)
        self._redraw_job = None
        self._banner_job = None

        self._style()
        self._build_sidebar()
        self._build_main()
        self.source_seg.select("random")
        self.after(150, self._poll)
        self.after(50, self._animate)

    # ------------------------------------------------------------------ ustawienia
    def _load_settings(self):
        try:
            with open(SETTINGS_FILE, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def _save_settings(self):
        try:
            with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
                json.dump(self.settings, f)
        except OSError:
            pass

    def _custom_bg_path(self):
        p = self.settings.get("bg")
        if p == "":
            return None
        if p and os.path.isfile(p):
            return p
        for name in ("tlo.png", "tlo.jpg", "tlo.jpeg", "tlo.webp", "tlo.gif"):
            cand = os.path.join(HERE, name)
            if os.path.isfile(cand):
                return cand
        return None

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
    def _entry(self, parent, var, width=10, show=None):
        return tk.Entry(parent, textvariable=var, width=width, bg=C["input"], fg=C["text"], show=show or "",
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

    def _section(self, parent, text, extra=None):
        row = tk.Frame(parent, bg=C["panel"])
        row.pack(fill="x", pady=(14, 6))
        tk.Label(row, text=text.upper(), fg=C["muted"], bg=C["panel"], font=self.f["sec"]).pack(side="left")
        for label, cmd in (extra or []):
            lb = tk.Label(row, text=label, fg=C["accent_hover"], bg=C["panel"], font=self.f["small"], cursor="hand2")
            lb.pack(side="right", padx=(8, 0))
            lb.bind("<Button-1>", lambda e, c=cmd: c())

    @staticmethod
    def _num(var, default, cast=int):
        try:
            return cast(float(var.get()))
        except (ValueError, tk.TclError):
            return default

    # ---------------------------------------------------------------- sidebar
    def _build_sidebar(self):
        side = tk.Frame(self, bg=C["panel"], width=340)
        side.pack(side="left", fill="y", padx=(22, 0), pady=18)
        side.pack_propagate(False)

        btns = tk.Frame(side, bg=C["panel"])
        btns.pack(side="bottom", fill="x", padx=18, pady=(8, 16))
        self.btn_start = FlatButton(btns, "▶  Start", self.start, C["accent"], C["accent_hover"], font=self.f["bold"])
        self.btn_start.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.btn_stop = FlatButton(btns, "■  Stop", self.stop, C["red"], C["red_hover"], font=self.f["bold"])
        self.btn_stop.pack(side="left", fill="x", expand=True, padx=(6, 0))
        self.btn_stop.set_enabled(False)

        scroll = ScrollFrame(side, C["panel"])
        scroll.pack(side="top", fill="both", expand=True, padx=18, pady=(0, 0))
        inner = scroll.inner

        # platformy
        self._section(inner, "Platformy", [("żadne", lambda: self._all_platforms(False)),
                                           ("wszystkie", lambda: self._all_platforms(True))])
        self.plat_grid = tk.Frame(inner, bg=C["panel"])
        self.plat_grid.pack(fill="x")
        self.plat_chips = {}
        for i, name in enumerate(PLATFORMS):
            chip = Chip(self.plat_grid, name, value=name in ("Minecraft", "Roblox"), font=self.f["small"],
                        on_change=lambda v: self._toggle_token())
            chip.grid(row=i // 3, column=i % 3, padx=3, pady=3, sticky="ew")
            self.plat_chips[name] = chip
        for c in range(3):
            self.plat_grid.grid_columnconfigure(c, weight=1, uniform="plat")

        self.token_frame = tk.Frame(inner, bg=C["panel"])
        self._label(self.token_frame, "Token Epic Games (Bearer) - wymagany przez Epic").pack(anchor="w", pady=(8, 3))
        self.epic_var = tk.StringVar(value=self.settings.get("epic_token", ""))
        self._entry(self.token_frame, self.epic_var, 30, show="•").pack(fill="x", ipady=3)

        # źródło nicków
        self._section(inner, "Źródło nicków")
        self.source_seg = Segmented(inner, [("random", "Losowe"), ("pattern", "Wzorzec"), ("list", "Lista")],
                                    self._switch_source, self.f["small"])
        self.source_seg.pack(fill="x")
        self.src_box = tk.Frame(inner, bg=C["panel"], height=185)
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
        opts.pack(fill="x", pady=(10, 8))
        self.chip_save = Chip(opts, "Zapisuj wolne do pliku", value=True, font=self.f["small"])
        self.chip_save.pack(side="left", padx=(0, 6))
        self.chip_sound = Chip(opts, "Dźwięk", value=True, font=self.f["small"])
        self.chip_sound.pack(side="left")

    def _all_platforms(self, value):
        for c in self.plat_chips.values():
            c.on = value
            c._paint()
        self._toggle_token()

    def _toggle_token(self):
        if self.plat_chips["Epic Games"].on:
            self.token_frame.pack(fill="x", after=self.plat_grid)
        else:
            self.token_frame.pack_forget()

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
        for fr in self.src_frames.values():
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
        main.pack(side="left", fill="both", expand=True, padx=22, pady=18)
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(3, weight=3)
        main.grid_rowconfigure(4, weight=2)

        # hero z grafiką
        self.hero = tk.Canvas(main, height=HERO_H, bg=C["bg"], highlightthickness=0)
        self.hero.grid(row=0, column=0, sticky="ew")
        self.hero.bind("<Configure>", lambda e: self._schedule_redraw())

        # statystyki
        stats = tk.Frame(main, bg=C["bg"])
        stats.grid(row=1, column=0, sticky="ew", pady=(12, 0))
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
            v.pack(anchor="w", padx=14, pady=(8, 0))
            tk.Label(card, text=cap, font=self.f["small"], fg=C["muted"], bg=C["card"]).pack(
                anchor="w", padx=14, pady=(0, 8))
            self.stat[key] = v
        self.stat["time"].configure(text="00:00")
        self.stat["speed"].configure(text="0.0")

        self.progress = ttk.Progressbar(main, style="Dark.Horizontal.TProgressbar", mode="determinate", maximum=100)
        self.progress.grid(row=2, column=0, sticky="ew", pady=(10, 10))

        # wolne nicki
        hits_card, hits_head = self._card(main, "✔  Wolne nicki")
        hits_card.grid(row=3, column=0, sticky="nsew")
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
        log_card.grid(row=4, column=0, sticky="nsew", pady=(10, 0))
        wrap, self.log = self._tree(log_card, [
            ("nick", "NICK", 200, "w"), ("platform", "PLATFORMA", 120, "w"), ("status", "STATUS", 110, "w"),
            ("info", "INFO", 260, "w"), ("time", "CZAS", 90, "w")])
        wrap.pack(fill="both", expand=True, padx=1, pady=(0, 1))
        self.log.tag_configure("free", foreground=C["green"])
        self.log.tag_configure("taken", foreground=C["muted"])
        self.log.tag_configure("err", foreground=C["yellow"])

        self.status_var = tk.StringVar(value="Gotowy. Wybierz platformy i źródło nicków, potem kliknij Start.")
        tk.Label(main, textvariable=self.status_var, fg=C["muted"], bg=C["bg"], font=self.f["small"],
                 anchor="w").grid(row=5, column=0, sticky="ew", pady=(8, 0))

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

    # ---------------------------------------------------------------- hero: tło, tytuł, płatki
    def _schedule_redraw(self):
        if self._redraw_job:
            self.after_cancel(self._redraw_job)
        self._redraw_job = self.after(80, self._redraw_hero)

    def _custom_bg_image(self, w, h):
        """Własne tło (wymaga Pillow dla skalowania/jpg). Zwraca PhotoImage lub None."""
        path = self._custom_bg_path()
        if not path:
            return None
        key = (path, w, h)
        if self._bg_cache[0] == key:
            return self._bg_cache[1]
        img = None
        try:
            if HAVE_PIL:
                im = Image.open(path).convert("RGB")
                r = max(w / im.width, h / im.height)
                im = im.resize((int(im.width * r) + 1, int(im.height * r) + 1), Image.LANCZOS)
                x0, y0 = (im.width - w) // 2, (im.height - h) // 3
                im = im.crop((x0, y0, x0 + w, y0 + h)).convert("RGBA")
                ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
                d = ImageDraw.Draw(ov)
                span = int(w * 0.65)
                for x in range(span):  # przyciemnienie z lewej, żeby tytuł był czytelny
                    d.line((x, 0, x, h), fill=(8, 6, 20, int(205 * (1 - x / span) ** 1.4)))
                img = ImageTk.PhotoImage(Image.alpha_composite(im, ov).convert("RGB"))
            else:
                img = tk.PhotoImage(file=path)  # tylko png/gif, bez skalowania
                if img.width() > w:
                    img = img.subsample(math.ceil(img.width() / w))
        except Exception:
            img = None
        self._bg_cache = (key, img)
        return img

    def _redraw_hero(self):
        c = self.hero
        w, h = c.winfo_width(), HERO_H
        if w < 50:
            return
        c.delete("all")
        if self._custom_bg_path():
            self._draw_custom(c, w, h)
        else:
            draw_scene(c, w, h)

        # logo: celownik + tytuł
        lx, ly = 52, 78
        for r, wd in ((26, 3), (15, 2)):
            c.create_oval(lx - r, ly - r, lx + r, ly + r, outline="#ffffff", width=wd)
        c.create_line(lx - 36, ly, lx - 8, ly, fill="#ffffff", width=2)
        c.create_line(lx + 8, ly, lx + 36, ly, fill="#ffffff", width=2)
        c.create_line(lx, ly - 36, lx, ly - 8, fill="#ffffff", width=2)
        c.create_line(lx, ly + 8, lx, ly + 36, fill="#ffffff", width=2)
        c.create_oval(lx - 3, ly - 3, lx + 3, ly + 3, fill=C["pink"], outline="")
        for dx, dy, col in ((3, 3, "#14081f"), (0, 0, "#ffffff")):
            c.create_text(98 + dx, 66 + dy, text="FEET SNIPER", anchor="w", fill=col, font=self.f["logo"])
        for dx, dy, col in ((2, 2, "#14081f"), (0, 0, "#ffd9ec")):
            c.create_text(100 + dx, 104 + dy, text="generuj nicki i łap je zanim ktoś inny to zrobi", anchor="w",
                          fill=col, font=self.f["logo_sub"])

        # przyciski tła
        b1 = FlatButton(c, "🖼 Zmień tło", self._pick_bg, "#2a1f4d", "#3d2d70", font=self.f["small"], padx=10, pady=4)
        b2 = FlatButton(c, "Domyślne", self._reset_bg, "#2a1f4d", "#3d2d70", font=self.f["small"], padx=10, pady=4)
        c.create_window(26, h - 16, window=b1, anchor="sw")
        c.create_window(130, h - 16, window=b2, anchor="sw")

        # płatki sakury
        rnd = random.Random()
        self.petals = []
        for _ in range(26):
            sz = rnd.uniform(3.5, 7)
            x, y = rnd.uniform(0, w), rnd.uniform(0, h)
            pid = c.create_oval(x - sz, y - sz * 0.6, x + sz, y + sz * 0.6,
                                fill=rnd.choice(("#ffb7d5", "#ff9cc6", "#ffd1e6", "#ffffff")), outline="")
            self.petals.append({"id": pid, "x": x, "y": y, "vy": rnd.uniform(0.6, 1.6),
                                "vx": rnd.uniform(-0.5, 0.2), "ph": rnd.uniform(0, 6.28), "sz": sz})
        self._hero_w = w

    def _draw_custom(self, c, w, h):
        # tło pod spodem: domyślne niebo (gdyby obraz był mniejszy niż baner)
        for i in range(h // 4):
            c.create_rectangle(0, i * 4, w, i * 4 + 4, fill=lerp_color("#0b0820", "#34146a", i / (h / 4)), outline="")
        img = self._custom_bg_image(w, h)
        if img is None:
            c.delete("all")
            draw_scene(c, w, h)
            return
        self._hero_img = img  # trzymamy referencję
        c.create_image(w // 2 if not HAVE_PIL else 0, 0, image=img, anchor="n" if not HAVE_PIL else "nw")
        c.create_rectangle(0, h - 2, w, h, fill="#7c5cff", outline="")

    def _animate(self):
        w = getattr(self, "_hero_w", 0)
        if w and self.petals:
            t = time.time()
            for p in self.petals:
                p["y"] += p["vy"]
                p["x"] += p["vx"] + math.sin(t * 1.3 + p["ph"]) * 0.6
                if p["y"] > HERO_H + 10:
                    p["y"], p["x"] = -10, random.uniform(0, w)
                if p["x"] < -10:
                    p["x"] = w + 10
                s = p["sz"]
                self.hero.coords(p["id"], p["x"] - s, p["y"] - s * 0.6, p["x"] + s, p["y"] + s * 0.6)
        self.after(45, self._animate)

    def _pick_bg(self):
        types = [("Obrazy", "*.png *.jpg *.jpeg *.webp *.gif *.bmp"), ("Wszystkie", "*.*")]
        if not HAVE_PIL:
            types = [("PNG / GIF", "*.png *.gif"), ("Wszystkie", "*.*")]
            self.status_var.set("Bez Pillow działają tylko PNG/GIF i bez skalowania. Zainstaluj: pip install pillow")
        path = filedialog.askopenfilename(filetypes=types)
        if path:
            self.settings["bg"] = path
            self._save_settings()
            self._bg_cache = (None, None)
            self._redraw_hero()

    def _reset_bg(self):
        self.settings["bg"] = ""  # pusty = wymuś domyślne tło (ignoruj też tlo.png obok skryptu)
        self._save_settings()
        self._bg_cache = (None, None)
        self._redraw_hero()

    def _show_banner(self, text):
        c = self.hero
        c.delete("banner")
        t = c.create_text(100, 150, text=text, anchor="w", fill=C["green"], font=self.f["card_title"], tags="banner")
        x0, y0, x1, y1 = c.bbox(t)
        r = c.create_rectangle(x0 - 10, y0 - 5, x1 + 10, y1 + 5, fill="#103524", outline=C["green"], tags="banner")
        c.tag_lower(r, t)
        if self._banner_job:
            self.after_cancel(self._banner_job)
        self._banner_job = self.after(3500, lambda: c.delete("banner"))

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
        self.clipboard_clear()
        self.clipboard_append("\n".join(n for n, _ in rows))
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
        if "Epic Games" in platforms and not self.epic_var.get().strip():
            messagebox.showwarning("Epic Games", "Epic wymaga tokenu - wklej go w polu pod platformami "
                                                 "albo odznacz Epic Games.")
            return
        RUNTIME["epic_token"] = self.epic_var.get().strip()
        self.settings["epic_token"] = RUNTIME["epic_token"]
        self._save_settings()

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
        if self.t0:
            el = int((self.t_end or now) - self.t0)
            self.stat["time"].configure(text=f"{el // 3600:02d}:{el % 3600 // 60:02d}:{el % 60:02d}"
                                        if el >= 3600 else f"{el // 60:02d}:{el % 60:02d}")

        total = self.runner.total
        if total and not self.runner.cfg["repeat"]:
            self.progress.configure(value=min(100, 100 * s["processed"] / total))

    def _on_row(self, nick, platform, status, info):
        tag = "free" if status == AVAILABLE else "taken" if status == TAKEN else "err"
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
        self.hits.insert("", 0, values=(nick, platform, datetime.now().strftime("%H:%M:%S")), tags=("hit",))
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
        self._show_banner(f"✔  {nick} jest wolny na {platform}")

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
        self.progress.configure(value=100 if total and not self.runner.stop_event.is_set() else 0)
        self.btn_start.set_enabled(True)
        self.btn_stop.set_enabled(False)
        self.status_var.set(f"Zakończono. Sprawdzono {s.get('checked', 0)}, wolnych: {s.get('free', 0)}.")


if __name__ == "__main__":
    App().mainloop()
