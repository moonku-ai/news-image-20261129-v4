#!/usr/bin/env python3
"""news-image-20261129 v4 — "Harbour Atlas".

Pure Python stdlib. Draws one 1024x1024 PNG summing up the world news of
Sunday 29 November 2026 (63 verified stories: 3 heroes + 12 grid + 48 ALSO)
and writes it to /output/entry.png (or $MAKEFUN_OUTPUT for local runs).

Glyphs come from atlas.bin (built at build time by tools/make_atlas.py from
Liberation fonts; the atlas is committed beside this file, so the program
needs no network and no font files at run time).

Run:  python3 main.py
Test:  python3 test_main.py
"""
import json
import math
import os
import struct
import sys
import zlib

W, H = 1024, 1024

PAPER = (247, 244, 236)   # warm white
CARD = (255, 253, 248)    # card white
INK = (30, 42, 50)        # blue-black ink
TEAL = (14, 107, 107)     # data teal
RED = (193, 39, 45)       # signal red
AMBER = (217, 142, 4)     # amber
MUTED = (90, 101, 112)    # grey-blue
HAIR = (201, 194, 180)    # hairline
LIGHT = (233, 230, 220)   # light rule
WHITE = (255, 255, 255)
BLACK = (0, 0, 0)

ATLAS = None


def load_atlas(path=None):
    """Load atlas.bin into ATLAS. Returns the parsed header."""
    global ATLAS
    if path is None:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "atlas.bin")
    with open(path, "rb") as f:
        data = f.read()
    assert data[:4] == b"NW29", "bad atlas magic"
    (hlen,) = struct.unpack("<I", data[4:8])
    header = json.loads(data[8:8 + hlen].decode("utf-8"))
    ATLAS = {"header": header, "blob": data[8 + hlen:]}
    return header


def _font(name, size):
    return ATLAS["header"]["fonts"][name][str(size)]


def _glyph(name, size, ch):
    return _font(name, size)["chars"].get(ch)


def text_width(name, size, text):
    """Width in px of text in the named font/size, using atlas advances."""
    total = 0
    for ch in text:
        g = _glyph(name, size, ch)
        if g is None:
            raise KeyError("missing glyph %s/%d %r" % (name, size, ch))
        total += g[4]
    return total


def wrap(text, name, size, maxw):
    """Greedy word wrap; returns a list of lines, each <= maxw px."""
    lines, cur = [], ""
    for word in text.split(" "):
        trial = word if not cur else cur + " " + word
        if text_width(name, size, trial) <= maxw or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def check_glyph_coverage():
    """Every character used by any rendered string must have a glyph."""
    used = []
    strings = []
    for s in STORIES:
        strings += [s["headline"], s["body"], s["city"], s["topic"],
                    s["source"], s.get("why", "")]
        if s["kind"] == "also":
            strings.append("%d %s: %s" % (s["id"], s["city"], s["headline"]))
    strings += [b for b, _ in NUMBERS] + [s for _, s in NUMBERS]
    strings += [UTC_TEXT, MASTHEAD, DECK, KICKER, DATECHECK_TITLE,
                HOW_SURE, SOURCES_LINE]
    strings += ["%s %d" % (r, n) for r, n in region_counts().items()]
    for s in strings:
        for ch in s:
            used.append(ch)
    missing = []
    for fname, sizes in (("serif_b", (44, 19, 17, 12)), ("serif_i", (15,)),
                         ("sans_b", (19, 13, 12, 11, 10, 9)),
                         ("sans", (11, 10, 9))):
        for size in sizes:
            chars = _font(fname, size)["chars"]
            for ch in sorted(set(used)):
                if ch not in chars:
                    missing.append((fname, size, ch))
    return missing


class Canvas:
    def __init__(self, w=W, h=H, bg=PAPER):
        self.w, self.h = w, h
        self.px = bytearray(bg * (w * h))

    def _set(self, x, y, color):
        if 0 <= x < self.w and 0 <= y < self.h:
            i = (y * self.w + x) * 3
            self.px[i:i + 3] = bytes(color)

    def fill_rect(self, x, y, w, h, color):
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(self.w, x + w), min(self.h, y + h)
        row = bytes(color) * (x1 - x0)
        for yy in range(y0, y1):
            i = (yy * self.w + x0) * 3
            self.px[i:i + len(row)] = row

    def hline(self, x, y, w, color):
        self.fill_rect(x, y, w, 1, color)

    def vline(self, x, y, h, color):
        self.fill_rect(x, y, 1, h, color)

    def rect(self, x, y, w, h, color):
        self.hline(x, y, w, color)
        self.hline(x, y + h - 1, w, color)
        self.vline(x, y, h, color)
        self.vline(x + w - 1, y, h, color)

    def line(self, x0, y0, x1, y1, color):
        dx, dy = abs(x1 - x0), abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        err = dx - dy
        while True:
            self._set(x0, y0, color)
            if x0 == x1 and y0 == y1:
                return
            e2 = 2 * err
            if e2 > -dy:
                err -= dy
                x0 += sx
            if e2 < dx:
                err += dx
                y0 += sy

    def disc(self, cx, cy, r, color):
        for yy in range(cy - r, cy + r + 1):
            for xx in range(cx - r, cx + r + 1):
                if (xx - cx) ** 2 + (yy - cy) ** 2 <= r * r:
                    self._set(xx, yy, color)

    def ring(self, cx, cy, r, color):
        for a in range(360):
            x = cx + int(round(r * math.cos(math.radians(a))))
            y = cy + int(round(r * math.sin(math.radians(a))))
            self._set(x, y, color)

    def poly(self, points, color):
        """Scanline fill of a simple polygon."""
        if len(points) < 3:
            return
        ys = [p[1] for p in points]
        for y in range(min(ys), max(ys) + 1):
            xs = []
            n = len(points)
            for i in range(n):
                x0, y0 = points[i]
                x1, y1 = points[(i + 1) % n]
                if (y0 <= y < y1) or (y1 <= y < y0):
                    t = (y - y0) / (y1 - y0)
                    xs.append(x0 + t * (x1 - x0))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                self.fill_rect(int(xs[i]), y, int(xs[i + 1]) - int(xs[i]),
                               1, color)

    def blit_glyph(self, gx, gy, w, h, off, color):
        blob = ATLAS["blob"]
        for row in range(h):
            for col in range(w):
                a = blob[off + row * w + col]
                if a == 0:
                    continue
                x, y = gx + col, gy + row
                if 0 <= x < self.w and 0 <= y < self.h:
                    i = (y * self.w + x) * 3
                    if a == 255:
                        self.px[i:i + 3] = bytes(color)
                    else:
                        for c in range(3):
                            self.px[i + c] = (
                                self.px[i + c] * (255 - a) + color[c] * a
                            ) // 255

    def text(self, x, baseline, s, name, size, color):
        """Draw text with its baseline at y; returns width drawn."""
        font = _font(name, size)
        ascent = font["ascent"]
        pen = x
        for ch in s:
            g = _glyph(name, size, ch)
            if g is None:
                raise KeyError("missing glyph %s/%d %r" % (name, size, ch))
            dx, dy, w, h, adv, off = g
            if w and h:
                self.blit_glyph(pen + dx, baseline - ascent + dy, w, h, off,
                                color)
            pen += adv
        return pen - x

    def text_block(self, x, y, s, name, size, color, maxw, leading):
        """Draw wrapped text; returns height used."""
        lines = wrap(s, name, size, maxw)
        ascent = _font(name, size)["ascent"]
        for i, ln in enumerate(lines):
            self.text(x, y + ascent + i * leading, ln, name, size, color)
        return len(lines) * leading

# ---------------------------------------------------------------- content
KICKER = "THE WORLD IN ONE DAY"
MASTHEAD = "Sunday 29 November 2026"
DECK = "Spain's right wins, Iran's mine claim, Taiwan's final count. The day in full, checked."
NUMBERS = [
    ("191-197", "PP+Vox seats, clear 176"),
    ("7,434,677", "Taiwan referendum yes votes"),
    ("2-1", "Spain win the Davis Cup"),
    ("59.8%", "Swiss back fireworks ban"),
    ("1,017", "drones downed, 2nd night"),
    ("40-34", "France win Nations Championship"),
]
UTC_TEXT = ("00:30 Taiwan count in · 05:30 Moscow drones · 08:00 Spain polls open · "
            "10:00 Netanyahu meets Eisenkot · 14:00 Chess Game 5 · 15:47 Cygnus launch · "
            "16:00 Qatar GP · 19:00 Spain polls close")
DATECHECK_TITLE = "DATE CHECK"
DATECHECK_LEFT = [
    "NZ final count: coalition one seat short (Fri)",
    "DMK backs delimitation bill (Sat)",
    "Germany passes 556bn euro budget (Sat)",
    "Real Madrid 1-2 Alaves (Sat)",
    "EU budget summit fails (Thu)",
    "Cloud One breach reported (Fri)",
    "Kenya's MacKenzie cult verdict (Fri)",
    "US Air Force cloud breach (Fri)",
]
DATECHECK_NOTYET = [
    "Spain government talks (days ahead)",
    "India v NZ, day 4 (Mon)",
    "NFL Week 12 finals",
]
HOW_SURE = ("CONFIRMED: official count or several outlets  ·  OFFICIAL: on the record  ·  "
            "REPORTED: carried by named outlets  ·  CLAIM: one side's word, unverified  ·  "
            "TODAY: still to happen")
SOURCES_LINE = ("Sources: Reuters · AP · BBC · CNN · NYT · FIA · ATP · Chess.com · ABC · SWI · BFS · "
                "EFE · USGS · NASA · CEC · Times. Scenes are drawings. Every story happened on, or was "
                "first reported on, Sunday 29 November 2026.")

REGION_ORDER = ["EUROPE", "MIDDLE EAST", "EAST ASIA", "SE ASIA", "S.&C. ASIA",
                "OCEANIA", "N. AMERICA", "LATIN AM.", "SCIENCE", "TECH"]
REGION_COLORS = {
    "EUROPE": TEAL, "MIDDLE EAST": RED, "EAST ASIA": (31, 90, 140),
    "SE ASIA": AMBER, "S.&C. ASIA": (122, 74, 140), "OCEANIA": (42, 122, 90),
    "N. AMERICA": (90, 90, 100), "LATIN AM.": (176, 92, 20),
    "SCIENCE": (90, 60, 140), "TECH": (70, 110, 160),
}

HERO1_SEATS = [("PP", 133), ("PSOE", 116), ("VOX", 64), ("OTHER", 37)]
HERO3_SEATS = [("KMT", 11), ("DPP", 10), ("IND", 1)]

STORIES = [
    {"id": 1, "kind": "hero", "region": "EUROPE", "city": "MADRID",
     "topic": "ELECTION", "status": "REPORTED", "scene": "ballot",
     "headline": "The right wins Spain",
     "body": ("PP 128-133 seats, PSOE 110-116, Vox 63-64. PP and Vox hold 191-197 "
              "of 350, past 176. Sanchez concedes after eight years; turnout 69.9%."),
     "why": "Vox enters national government for the first time since Franco; Spain turns right.",
     "source": "Interior Ministry · Reuters"},
    {"id": 2, "kind": "hero", "region": "MIDDLE EAST", "city": "STRAIT OF HORMUZ",
     "topic": "WAR", "status": "CLAIM", "scene": "tanker",
     "headline": "Iran says two more tankers struck mines off Hormuz",
     "body": ("The Guard says two tankers hit mines near Khasab; one burns east of "
              "the strait. Ships unnamed, claim unverified; Washington calls it fabrication."),
     "why": "The Gulf's oil route is shut by war; every hull is a rumour until it is named.",
     "source": "IRGC · Reuters"},
    {"id": 3, "kind": "hero", "region": "EAST ASIA", "city": "TAIPEI",
     "topic": "ELECTION", "status": "CONFIRMED", "scene": "tower",
     "headline": "Final count: KMT keeps Taipei, DPP doubles its map",
     "body": ("KMT 11 of 22 posts, DPP 10, one independent. Chiang Wan-an 781,312 "
              "votes, 53.7%; DPP takes Taichung; referendum YES 7,434,677."),
     "why": "The 'nuclear-free homeland' policy ends; the DPP's best local night in a decade.",
     "source": "CEC final tally · Taipei Times"},
    {"id": 4, "kind": "grid", "region": "OCEANIA", "city": "MELBOURNE",
     "topic": "ELECTION", "status": "CONFIRMED", "scene": "skyline",
     "headline": "Coalition wins Victoria; Wilson, 36, to be premier",
     "body": ("Vote Saturday; Sunday count puts Coalition past 45 seats; "
              "Labor's 12-year rule ends."),
     "source": "ABC · AAP"},
    {"id": 5, "kind": "grid", "region": "MIDDLE EAST", "city": "JERUSALEM",
     "topic": "POLITICS", "status": "REPORTED", "scene": "dome",
     "headline": "Netanyahu offers Eisenkot the first turn as PM",
     "body": ("Caretaker PM proposes rotation; rival would sit first; "
              "they meet Sunday 10:00 Herzliya."),
     "source": "Reuters · BBC"},
    {"id": 6, "kind": "grid", "region": "SE ASIA", "city": "MOE BYE",
     "topic": "WAR", "status": "REPORTED", "scene": "house",
     "headline": "Strikes kill 21 at a wedding; 60 dead in three days",
     "body": ("Saturday strike on a wedding house; toll confirmed Sunday; "
              "market in Mrauk-U also hit."),
     "source": "AFP · BBC"},
    {"id": 7, "kind": "grid", "region": "MIDDLE EAST", "city": "RIYADH",
     "topic": "WAR", "status": "REPORTED", "scene": "shield",
     "headline": "Saudi defences stop Houthi missiles over Riyadh",
     "body": ("Air defences intercept missiles aimed at the capital; "
              "Houthis claim hits, unconfirmed."),
     "source": "SPA · Reuters"},
    {"id": 8, "kind": "grid", "region": "S.&C. ASIA", "city": "ASADABAD",
     "topic": "DISASTER", "status": "CONFIRMED", "scene": "school",
     "headline": "School blast toll stands at 10 dead, 110 hurt",
     "body": ("Saturday blast at a depot beside the school; most victims "
              "children; 15 in hospital."),
     "source": "AP · BBC"},
    {"id": 9, "kind": "grid", "region": "EUROPE", "city": "KYIV",
     "topic": "WAR", "status": "OFFICIAL", "scene": "drone",
     "headline": "Ukraine counts 162 drones in the night barrage",
     "body": ("Kyiv says 141 of 162 drones downed; strikes hit 10 sites, "
              "seven in Nizhyn."),
     "source": "AP · Ukraine AF"},
    {"id": 10, "kind": "grid", "region": "N. AMERICA", "city": "LOS ANGELES",
     "topic": "EARTHQUAKE", "status": "CONFIRMED", "scene": "quake",
     "headline": "M5.0 quake rattles Los Angeles",
     "body": ("Saturday 09:30 PT off Manhattan Beach; 40+ aftershocks; "
              "no major damage."),
     "source": "USGS · CNN"},
    {"id": 11, "kind": "grid", "region": "EUROPE", "city": "BERN",
     "topic": "REFERENDUM", "status": "CONFIRMED", "scene": "check",
     "headline": "Swiss vote: fireworks banned, arms eased, VAT fails",
     "body": ("Fireworks YES 59.8%, arms YES 54.3%; VAT rise NO 55.2%, "
              "married tax NO 58.9%."),
     "source": "BFS · SWI"},
    {"id": 12, "kind": "grid", "region": "EUROPE", "city": "TIRANA",
     "topic": "UNREST", "status": "REPORTED", "scene": "crowd",
     "headline": "Tirana protests spill into a second day",
     "body": ("12 more hurt Sunday; tear gas and rubber bullets as crowds "
              "demand Rama quit."),
     "source": "Reuters"},
    {"id": 13, "kind": "grid", "region": "MIDDLE EAST", "city": "LUSAIL",
     "topic": "MOTOR RACING", "status": "CONFIRMED", "scene": "racecar",
     "headline": "Antonelli wins Qatar Grand Prix",
     "body": ("Passes Russell after damage; Piastri 3rd; Verstappen seals "
              "2nd in the championship."),
     "source": "FIA · Formula 1"},
    {"id": 14, "kind": "grid", "region": "N. AMERICA", "city": "CAPE CANAVERAL",
     "topic": "SPACE", "status": "OFFICIAL", "scene": "rocket",
     "headline": "Cygnus cargo ship lifts off for the space station",
     "body": ("Falcon 9, 10:47 EST; 11,000 lb of cargo; docks 1 Dec."),
     "source": "NASA"},
    {"id": 15, "kind": "grid", "region": "EUROPE", "city": "BOLOGNA",
     "topic": "TENNIS", "status": "CONFIRMED", "scene": "tennis",
     "headline": "Spain win the Davis Cup, 2-1 over Italy",
     "body": ("Musetti beats Jodar, Alcaraz levels, doubles seal a 7th "
              "title, first since 2019."),
     "source": "Reuters · ATP"},
    {"id": 16, "kind": "also", "region": "EUROPE", "city": "Geneva",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Sindarov beats Gukesh, 3-2",
     "body": "", "source": "Chess.com"},
    {"id": 17, "kind": "also", "region": "EUROPE", "city": "Valencia",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Fernandez wins; Marquez 2nd",
     "body": "", "source": "Reuters"},
    {"id": 18, "kind": "also", "region": "EUROPE", "city": "London",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Arsenal 2-2 City; Timber 82'",
     "body": "", "source": "Reuters"},
    {"id": 19, "kind": "also", "region": "OCEANIA", "city": "Christchurch",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "NZ 133/3, lead India by 243",
     "body": "", "source": "CricTracker"},
    {"id": 20, "kind": "also", "region": "EUROPE", "city": "Manchester",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Brentford thrash United 4-0",
     "body": "", "source": "Reuters"},
    {"id": 21, "kind": "also", "region": "EUROPE", "city": "Kharkiv",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Philip Morris plant hit; 11 hurt",
     "body": "", "source": "Reuters"},
    {"id": 22, "kind": "also", "region": "S.&C. ASIA", "city": "Balochistan",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Gunmen kill 11 coal miners",
     "body": "", "source": "Reuters"},
    {"id": 23, "kind": "also", "region": "MIDDLE EAST", "city": "Gaza",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Israel allows stabilisation force in",
     "body": "", "source": "Reuters"},
    {"id": 24, "kind": "also", "region": "EUROPE", "city": "London",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "France 40-34 S. Africa, win title",
     "body": "", "source": "Reuters"},
    {"id": 25, "kind": "also", "region": "MIDDLE EAST", "city": "Jeddah",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Houthis threaten Red Sea ports",
     "body": "", "source": "Reuters"},
    {"id": 26, "kind": "also", "region": "EUROPE", "city": "Comrat",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Gagauzia votes for new leader",
     "body": "", "source": "Reuters"},
    {"id": 27, "kind": "also", "region": "MIDDLE EAST", "city": "Riyadh",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Pakistan sends troops to Saudi",
     "body": "", "source": "Reuters"},
    {"id": 28, "kind": "also", "region": "MIDDLE EAST", "city": "West Bank",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Israel seeks first death penalty",
     "body": "", "source": "Reuters"},
    {"id": 29, "kind": "also", "region": "LATIN AM.", "city": "Mexico",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Albanese lands after Costa Rica bar",
     "body": "", "source": "Reuters"},
    {"id": 30, "kind": "also", "region": "EAST ASIA", "city": "Beijing",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "China renews reunification call",
     "body": "", "source": "Reuters"},
    {"id": 31, "kind": "also", "region": "EUROPE", "city": "Liverpool",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Merseyside derby ends level",
     "body": "", "source": "Times"},
    {"id": 32, "kind": "also", "region": "N. AMERICA", "city": "New York",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Macy's 100th parade, Sat",
     "body": "", "source": "AP"},
    {"id": 33, "kind": "also", "region": "N. AMERICA", "city": "New York",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "NFL Sunday, Week 12, ten games",
     "body": "", "source": ""},
    {"id": 34, "kind": "also", "region": "EUROPE", "city": "Naples",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Serie A: Napoli v Sassuolo today",
     "body": "", "source": ""},
    {"id": 35, "kind": "also", "region": "SCIENCE", "city": "Space",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Hera sees DART's crater up close",
     "body": "", "source": ""},
    {"id": 36, "kind": "also", "region": "EUROPE", "city": "Sarajevo",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Hate probe into Zupanic opens",
     "body": "", "source": ""},
    {"id": 37, "kind": "also", "region": "TECH", "city": "Tech",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Durov warns iPhone users on old iOS",
     "body": "", "source": ""},
    {"id": 38, "kind": "also", "region": "EAST ASIA", "city": "Asia",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Meituan swings to Q3 profit",
     "body": "", "source": ""},
    {"id": 39, "kind": "also", "region": "EAST ASIA", "city": "Tokyo",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Japan plans Y56.3tn defence",
     "body": "", "source": ""},
    {"id": 40, "kind": "also", "region": "EAST ASIA", "city": "Beijing",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "China calls US tariffs \"disruptive\"",
     "body": "", "source": ""},
    {"id": 41, "kind": "also", "region": "S.&C. ASIA", "city": "New Delhi",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "BJP hails women's quota reforms",
     "body": "", "source": ""},
    {"id": 42, "kind": "also", "region": "S.&C. ASIA", "city": "New Delhi",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Congress bets on old guard, AAP",
     "body": "", "source": ""},
    {"id": 43, "kind": "also", "region": "EUROPE", "city": "Kyiv",
     "topic": "", "status": "CLAIM", "scene": "",
     "headline": "Commander torture scandal",
     "body": "", "source": ""},
    {"id": 44, "kind": "also", "region": "OCEANIA", "city": "Sydney",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Australian PGA reaches final round",
     "body": "", "source": ""},
    {"id": 45, "kind": "also", "region": "EUROPE", "city": "Vatican",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Pope leads Sunday Angelus",
     "body": "", "source": ""},
    {"id": 46, "kind": "also", "region": "EUROPE", "city": "Madrid",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "100,727 officers on election duty",
     "body": "", "source": ""},
    {"id": 47, "kind": "also", "region": "EUROPE", "city": "Madrid",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "1.6m Spaniards vote for first time",
     "body": "", "source": ""},
    {"id": 48, "kind": "also", "region": "LATIN AM.", "city": "Piura",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Record rain floods Piura; toll 34",
     "body": "", "source": ""},
    {"id": 49, "kind": "also", "region": "MIDDLE EAST", "city": "Gaza",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "MSF funerals; staff toll reaches 17",
     "body": "", "source": ""},
    {"id": 50, "kind": "also", "region": "OCEANIA", "city": "Wellington",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Luxon talks coalition, one short",
     "body": "", "source": ""},
    {"id": 51, "kind": "also", "region": "EUROPE", "city": "El Hierro",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "14 dead, 90 rescued off Canaries",
     "body": "", "source": ""},
    {"id": 52, "kind": "also", "region": "EUROPE", "city": "Novoshakhtinsk",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Refinery hit again in 5 days",
     "body": "", "source": ""},
    {"id": 53, "kind": "also", "region": "EUROPE", "city": "Nizhyn",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Seven killed as strike hits a firm",
     "body": "", "source": ""},
    {"id": 54, "kind": "also", "region": "LATIN AM.", "city": "Honduras",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Bus plunges into ravine; 9 killed",
     "body": "", "source": ""},
    {"id": 55, "kind": "also", "region": "EUROPE", "city": "London",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "UK migration falls to 77,000 (ONS)",
     "body": "", "source": "ONS"},
    {"id": 56, "kind": "also", "region": "LATIN AM.", "city": "Montevideo",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Palmeiras beat Flamengo 1-0",
     "body": "", "source": ""},
    {"id": 57, "kind": "also", "region": "EUROPE", "city": "Moscow",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Russia says 1,017 drones downed",
     "body": "", "source": "Reuters"},
    {"id": 58, "kind": "also", "region": "EUROPE", "city": "Moscow",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Kremlin: Europe hindering peace",
     "body": "", "source": "Reuters"},
    {"id": 59, "kind": "also", "region": "MIDDLE EAST", "city": "Tehran",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Iran presses Iraq on border security",
     "body": "", "source": "Reuters"},
    {"id": 60, "kind": "also", "region": "N. AMERICA", "city": "Washington",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Iran used Starlink vs US forces",
     "body": "", "source": "WaPo"},
    {"id": 61, "kind": "also", "region": "EUROPE", "city": "Newcastle",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Narrow win over Brighton (Times)",
     "body": "", "source": "Times"},
    {"id": 62, "kind": "also", "region": "EUROPE", "city": "Bournemouth",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "11th win in a row (Times)",
     "body": "", "source": "Times"},
    {"id": 63, "kind": "also", "region": "EUROPE", "city": "Hull",
     "topic": "", "status": "REPORTED", "scene": "",
     "headline": "Three past Crystal Palace (Times)",
     "body": "", "source": "Times"},
]


def region_counts():
    counts = {}
    for s in STORIES:
        counts[s["region"]] = counts.get(s["region"], 0) + 1
    return counts

# ------------------------------------------------------------------ scenes
SCENE_BG = (236, 234, 226)


def _fx(v, w):
    return int(round(v * w))


def _fy(v, h):
    return int(round(v * h))


def draw_scene(cv, name, x, y, w, h):
    """Flat ink-silhouette scene with one accent. Geometry is a fraction of
    (w, h) and fills the band (0.10-0.92 vertically), so the same drawing
    reads at hero (64px) and grid (30px) sizes."""
    cv.fill_rect(x, y, w, h, SCENE_BG)
    cv.hline(x, y + h - 1, w, HAIR)
    X = lambda f: x + _fx(f, w)
    Y = lambda f: y + _fy(f, h)

    def thick(x0, y0, x1, y1, color):
        for dy in (-1, 0, 1):
            cv.line(x0, y0 + dy, x1, y1 + dy, color)

    if name == "ballot":
        cv.fill_rect(X(0.28), Y(0.28), _fx(0.34, w), _fy(0.60, h), INK)
        cv.fill_rect(X(0.36), Y(0.12), _fx(0.18, w), _fy(0.18, h), CARD)
        cv.fill_rect(X(0.38), Y(0.20), _fx(0.14, w), _fy(0.03, h), INK)
        thick(X(0.40), Y(0.10), X(0.47), Y(0.20), TEAL)
        thick(X(0.47), Y(0.20), X(0.60), Y(0.04), TEAL)
        for i, top in enumerate((0.55, 0.40, 0.28)):
            cv.fill_rect(X(0.68 + i * 0.10), Y(top), _fx(0.07, w),
                         _fy(0.88 - top, h), TEAL)
    elif name == "tanker":
        cv.poly([(X(0.06), Y(0.55)), (X(0.94), Y(0.55)), (X(0.86), Y(0.86)),
                 (X(0.14), Y(0.86))], INK)
        cv.fill_rect(X(0.58), Y(0.32), _fx(0.18, w), _fy(0.23, h), INK)
        cv.fill_rect(X(0.62), Y(0.22), _fx(0.04, w), _fy(0.10, h), INK)
        for yy in (0.90,):
            for xx in (0.08, 0.30, 0.52, 0.74):
                cv.line(X(xx), Y(yy), X(xx + 0.12), Y(yy), TEAL)
        cv.disc(X(0.28), Y(0.26), max(2, _fy(0.08, h)), RED)
        cv.disc(X(0.74), Y(0.18), max(2, _fy(0.08, h)), RED)
    elif name == "tower":
        for i, wd in enumerate((0.40, 0.32, 0.24, 0.16)):
            cv.fill_rect(X(0.5 - wd / 2), Y(0.88 - (i + 1) * 0.17),
                         _fx(wd, w), _fy(0.17, h), INK)
        cv.fill_rect(X(0.485), Y(0.04), _fx(0.03, w), _fy(0.08, h), RED)
        for i in range(4):
            cv.fill_rect(X(0.56), Y(0.24 + i * 0.15), _fx(0.12, w),
                         _fy(0.03, h), TEAL)
    elif name == "skyline":
        for bx, bw, bh in ((0.05, 0.19, 0.55), (0.28, 0.20, 0.72),
                           (0.52, 0.18, 0.60), (0.74, 0.21, 0.78)):
            cv.fill_rect(X(bx), Y(0.88 - bh), _fx(bw, w), _fy(bh, h), INK)
        for i in range(5):
            cv.fill_rect(X(0.30 + i * 0.07), Y(0.28), _fx(0.02, w),
                         _fy(0.04, h), AMBER)
    elif name == "dome":
        cv.fill_rect(X(0.18), Y(0.55), _fx(0.64, w), _fy(0.33, h), INK)
        for wd, top in ((0.64, 0.48), (0.56, 0.40), (0.44, 0.32), (0.28, 0.24)):
            cv.fill_rect(X(0.5 - wd / 2), Y(top), _fx(wd, w),
                         _fy(0.08, h), INK)
        cv.fill_rect(X(0.48), Y(0.10), _fx(0.04, w), _fy(0.14, h), RED)
        cv.fill_rect(X(0.46), Y(0.68), _fx(0.08, w), _fy(0.20, h), CARD)
    elif name == "house":
        cv.poly([(X(0.14), Y(0.55)), (X(0.50), Y(0.22)), (X(0.86), Y(0.55))],
                INK)
        cv.fill_rect(X(0.18), Y(0.55), _fx(0.64, w), _fy(0.33, h), INK)
        cv.fill_rect(X(0.44), Y(0.66), _fx(0.12, w), _fy(0.22, h), CARD)
        cv.disc(X(0.80), Y(0.16), max(2, _fy(0.10, h)), RED)
        for dx, dy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
            cv.line(X(0.80), Y(0.16), X(0.80 + dx * 0.10), Y(0.16 + dy * 0.10), RED)
    elif name == "shield":
        cv.poly([(X(0.28), Y(0.12)), (X(0.72), Y(0.12)), (X(0.72), Y(0.55)),
                 (X(0.50), Y(0.88)), (X(0.28), Y(0.55))], INK)
        thick(X(0.38), Y(0.50), X(0.47), Y(0.64), TEAL)
        thick(X(0.47), Y(0.64), X(0.64), Y(0.30), TEAL)
    elif name == "school":
        cv.poly([(X(0.10), Y(0.45)), (X(0.50), Y(0.22)), (X(0.90), Y(0.45))],
                INK)
        cv.fill_rect(X(0.14), Y(0.45), _fx(0.72, w), _fy(0.43, h), INK)
        for i in range(4):
            cv.fill_rect(X(0.20 + i * 0.16), Y(0.55), _fx(0.08, w),
                         _fy(0.12, h), CARD)
        cv.fill_rect(X(0.88), Y(0.10), _fx(0.02, w), _fy(0.35, h), INK)
        cv.fill_rect(X(0.90), Y(0.10), _fx(0.08, w), _fy(0.10, h), RED)
    elif name == "drone":
        cv.fill_rect(X(0.42), Y(0.40), _fx(0.16, w), _fy(0.20, h), INK)
        for bx, by in ((0.14, 0.22), (0.70, 0.22), (0.14, 0.66), (0.70, 0.66)):
            cv.disc(X(bx + 0.08), Y(by + 0.08), max(2, _fy(0.10, h)), INK)
            cv.line(X(0.50), Y(0.50), X(bx + 0.08), Y(by + 0.08), INK)
        cv.fill_rect(X(0.30), Y(0.28), _fx(0.40, w), _fy(0.04, h), TEAL)
    elif name == "quake":
        cv.poly([(X(0.08), Y(0.72)), (X(0.24), Y(0.72)), (X(0.34), Y(0.48)),
                 (X(0.50), Y(0.72)), (X(0.66), Y(0.50)), (X(0.82), Y(0.72)),
                 (X(0.92), Y(0.72)), (X(0.92), Y(0.88)), (X(0.08), Y(0.88))],
                INK)
        thick(X(0.08), Y(0.30), X(0.26), Y(0.30), RED)
        thick(X(0.26), Y(0.30), X(0.38), Y(0.46), RED)
        thick(X(0.38), Y(0.46), X(0.56), Y(0.18), RED)
        thick(X(0.56), Y(0.18), X(0.74), Y(0.38), RED)
        thick(X(0.74), Y(0.38), X(0.92), Y(0.28), RED)
    elif name == "check":
        cv.fill_rect(X(0.12), Y(0.25), _fx(0.76, w), _fy(0.60, h), CARD)
        cv.rect(X(0.12), Y(0.25), _fx(0.76, w), _fy(0.60, h), INK)
        thick(X(0.24), Y(0.55), X(0.40), Y(0.70), TEAL)
        thick(X(0.40), Y(0.70), X(0.74), Y(0.32), TEAL)
        cv.fill_rect(X(0.20), Y(0.36), _fx(0.22, w), _fy(0.04, h), MUTED)
    elif name == "crowd":
        for i, hx in enumerate((0.16, 0.38, 0.60, 0.82)):
            cv.disc(X(hx), Y(0.36), max(2, _fy(0.14, h)), INK)
            cv.fill_rect(X(hx - 0.09), Y(0.54), _fx(0.18, w), _fy(0.34, h), INK)
        cv.fill_rect(X(0.08), Y(0.90), _fx(0.84, w), _fy(0.03, h), RED)
    elif name == "racecar":
        cv.poly([(X(0.08), Y(0.68)), (X(0.20), Y(0.48)), (X(0.55), Y(0.42)),
                 (X(0.80), Y(0.52)), (X(0.92), Y(0.68)), (X(0.08), Y(0.68))],
                INK)
        cv.disc(X(0.28), Y(0.72), max(2, _fy(0.12, h)), INK)
        cv.disc(X(0.72), Y(0.72), max(2, _fy(0.12, h)), INK)
        for i, yy in enumerate((0.28, 0.42, 0.56)):
            cv.line(X(0.04), Y(yy), X(0.04 + 0.14 - i * 0.03), Y(yy), RED)
    elif name == "rocket":
        cv.poly([(X(0.44), Y(0.10)), (X(0.56), Y(0.10)), (X(0.58), Y(0.55)),
                 (X(0.42), Y(0.55))], INK)
        cv.poly([(X(0.42), Y(0.55)), (X(0.28), Y(0.74)), (X(0.42), Y(0.66))],
                INK)
        cv.poly([(X(0.58), Y(0.55)), (X(0.72), Y(0.74)), (X(0.58), Y(0.66))],
                INK)
        cv.poly([(X(0.46), Y(0.60)), (X(0.54), Y(0.60)), (X(0.50), Y(0.88))],
                RED)
        cv.disc(X(0.80), Y(0.20), max(1, _fy(0.05, h)), AMBER)
        cv.disc(X(0.18), Y(0.30), max(1, _fy(0.05, h)), AMBER)
    elif name == "tennis":
        cv.disc(X(0.50), Y(0.45), max(3, _fy(0.35, h)), AMBER)
        cv.line(X(0.34), Y(0.28), X(0.44), Y(0.45), INK)
        cv.line(X(0.44), Y(0.45), X(0.34), Y(0.62), INK)
        cv.line(X(0.66), Y(0.28), X(0.56), Y(0.45), INK)
        cv.line(X(0.56), Y(0.45), X(0.66), Y(0.62), INK)
        for i in range(5):
            cv.vline(X(0.15 + i * 0.17), Y(0.80), _fy(0.10, h), INK)


def draw_seat_bar(cv, x, y, w, seats, colors):
    total = sum(v for _, v in seats)
    cx = x
    for (label, v), color in zip(seats, colors):
        sw = int(round(w * v / total))
        if sw <= 0:
            continue
        cv.fill_rect(cx, y, sw, 12, color)
        if sw >= 42:
            cv.text(cx + 4, y + 10, "%s %d" % (label, v), "sans_b", 9, WHITE)
        cx += sw


# --------------------------------------------------------------------- map
MAP_LAND = (198, 193, 178)
MAP_CONTINENTS = [
    [(18, 20), (55, 10), (92, 14), (88, 30), (68, 38), (54, 54), (40, 48), (24, 36)],
    [(74, 56), (94, 56), (104, 74), (94, 100), (80, 88), (72, 68)],
    [(214, 18), (244, 12), (260, 20), (250, 32), (224, 32), (212, 26)],
    [(214, 38), (254, 36), (270, 50), (254, 78), (232, 72), (218, 55)],
    [(264, 12), (330, 8), (360, 18), (350, 40), (320, 52), (300, 45), (284, 30), (264, 25)],
    [(340, 72), (374, 70), (384, 82), (360, 92), (342, 84)],
]
MAP_PINS = [(222, 26), (292, 42), (348, 38), (372, 88), (268, 38), (318, 48),
            (275, 48), (305, 32), (248, 20), (38, 32), (235, 22), (240, 28),
            (282, 46), (62, 38), (238, 26)]


def draw_map(cv, x, y, w, h):
    cv.fill_rect(x, y, w, h, CARD)
    cv.rect(x, y, w, h, HAIR)
    sx, sy = w / 400.0, h / 108.0
    for poly in MAP_CONTINENTS:
        pts = [(x + int(px * sx), y + int(py * sy)) for px, py in poly]
        cv.poly(pts, MAP_LAND)
    for px, py in MAP_PINS:
        cv.disc(x + int(px * sx), y + int(py * sy), 3, RED)
        cv.ring(x + int(px * sx), y + int(py * sy), 4, WHITE)
    cv.text(x + 8, y + h - 6, "WHERE IT HAPPENED - pins mark stories 1-15",
            "sans_b", 9, MUTED)


# ------------------------------------------------------------------ layout
MARGIN = 22
CW = W - 2 * MARGIN  # 980


def _status_color(status):
    return {"CONFIRMED": TEAL, "OFFICIAL": TEAL, "REPORTED": AMBER,
            "CLAIM": RED, "TODAY": MUTED}[status]


def compute_layout():
    """Measure every text block; raise RuntimeError on any overflow.
    Returns a dict of named boxes (x, y, w, h) inside the 1024 canvas."""
    boxes = {"canvas": (0, 0, W, H)}
    if text_width("serif_b", 44, MASTHEAD) > CW:
        raise RuntimeError("masthead too wide")
    if text_width("serif_i", 15, DECK) > CW:
        raise RuntimeError("deck too wide")
    if text_width("sans_b", 9, UTC_TEXT) > CW:
        raise RuntimeError("UTC strip too wide")
    for big, small in NUMBERS:
        if text_width("sans_b", 19, big) > 158:
            raise RuntimeError("number too wide: %s" % big)
    heroes = [s for s in STORIES if s["kind"] == "hero"]
    for s in heroes:
        if len(wrap(s["headline"], "serif_b", 17, 304)) > 2:
            raise RuntimeError("hero %d headline over 2 lines" % s["id"])
        if len(wrap(s["body"], "sans", 11, 304)) > 3:
            raise RuntimeError("hero %d body over 3 lines" % s["id"])
        if len(wrap(s["why"], "sans", 10, 304)) > 2:
            raise RuntimeError("hero %d why over 2 lines" % s["id"])
    for s in STORIES:
        if s["kind"] != "grid":
            continue
        if len(wrap(s["headline"], "serif_b", 12, 219)) > 2:
            raise RuntimeError("grid %d headline over 2 lines" % s["id"])
        if len(wrap(s["body"], "sans", 10, 219)) > 2:
            raise RuntimeError("grid %d body over 2 lines" % s["id"])
    for s in STORIES:
        if s["kind"] != "also":
            continue
        line = "%d %s: %s" % (s["id"], s["city"], s["headline"])
        if text_width("sans", 10, line) > 238:
            raise RuntimeError("ALSO %d too wide" % s["id"])
    for item in DATECHECK_LEFT + DATECHECK_NOTYET:
        if text_width("sans", 9, item) > 232:
            raise RuntimeError("DATE CHECK item too wide: %s" % item)
    if len(wrap(HOW_SURE, "sans", 9, CW)) > 2:
        raise RuntimeError("HOW SURE over 2 lines")
    if len(wrap(SOURCES_LINE, "sans", 9, CW)) > 2:
        raise RuntimeError("SOURCES over 2 lines")
    boxes.update({
        "kicker": (MARGIN, 12, CW, 14),
        "masthead": (MARGIN, 28, CW, 46),
        "deck": (MARGIN, 76, CW, 18),
        "numbers": (MARGIN, 100, CW, 38),
        "regions": (MARGIN, 142, CW, 18),
        "utc": (MARGIN, 164, CW, 16),
        "heroes": (MARGIN, 184, CW, 208),
        "grid": (MARGIN, 396, CW, 332),
        "also_head": (MARGIN, 732, CW, 14),
        "also": (MARGIN, 748, CW, 132),
        "map": (MARGIN, 886, 470, 110),
        "datecheck": (MARGIN + 486, 886, 494, 110),
        "footer": (MARGIN, 1000, CW, 24),
    })
    for name, (x, y, w, h) in boxes.items():
        if x < 0 or y < 0 or x + w > W or y + h > H:
            raise RuntimeError("box %s outside canvas" % name)
    return boxes


def render():
    if ATLAS is None:
        load_atlas()
    boxes = compute_layout()
    cv = Canvas()
    # kicker + masthead + deck
    cv.text(MARGIN, 24, KICKER, "sans_b", 13, RED)
    cv.text(MARGIN, 70, MASTHEAD, "serif_b", 44, INK)
    cv.text(MARGIN, 92, DECK, "serif_i", 15, MUTED)
    cv.hline(MARGIN, 98, CW, INK)
    # numbers strip
    x, y, w, h = boxes["numbers"]
    cell = w // 6
    for i, (big, small) in enumerate(NUMBERS):
        cx = x + i * cell
        if i:
            cv.vline(cx, y + 2, h - 4, HAIR)
        cv.text(cx + 6, y + 20, big, "sans_b", 19, TEAL)
        cv.text(cx + 6, y + 34, small, "sans", 9, MUTED)
    cv.hline(x, y + h, w, HAIR)
    # region pills
    x, y, w, h = boxes["regions"]
    px = x
    for region in REGION_ORDER:
        n = region_counts().get(region, 0)
        if not n:
            continue
        label = "%s %d" % (region, n)
        tw = text_width("sans_b", 9, label) + 12
        cv.fill_rect(px, y, tw, h, REGION_COLORS[region])
        cv.text(px + 6, y + 13, label, "sans_b", 9, WHITE)
        px += tw + 4
    # UTC strip
    x, y, w, h = boxes["utc"]
    cv.fill_rect(x, y, w, h, INK)
    cv.text(x + 6, y + 12, UTC_TEXT, "sans_b", 9, WHITE)
    # heroes
    x, y, w, h = boxes["heroes"]
    hw, gap = 320, 10
    for i, s in enumerate([s for s in STORIES if s["kind"] == "hero"]):
        hx = x + i * (hw + gap)
        cv.fill_rect(hx, y, hw, h, CARD)
        cv.rect(hx, y, hw, h, HAIR)
        draw_scene(cv, s["scene"], hx + 1, y + 1, hw - 2, 64)
        if s["id"] == 1:
            draw_seat_bar(cv, hx + 1, y + 52, hw - 2, HERO1_SEATS,
                          [TEAL, AMBER, RED, MUTED])
        elif s["id"] == 3:
            draw_seat_bar(cv, hx + 1, y + 52, hw - 2, HERO3_SEATS,
                          [TEAL, RED, MUTED])
        ky = y + 76
        cv.text(hx + 8, ky, "%s - %s" % (s["city"], s["topic"]), "sans_b", 10,
                REGION_COLORS[s["region"]])
        bw = text_width("sans_b", 9, s["status"]) + 10
        cv.fill_rect(hx + hw - 8 - bw, ky - 10, bw, 13, _status_color(s["status"]))
        cv.text(hx + hw - 8 - bw + 5, ky, s["status"], "sans_b", 9, WHITE)
        cv.text_block(hx + 8, y + 80, s["headline"], "serif_b", 17, INK, 304, 19)
        cv.text_block(hx + 8, y + 120, s["body"], "sans", 11, INK, 304, 12)
        cv.text(hx + 8, y + 168, "WHY IT MATTERS", "sans_b", 9, TEAL)
        cv.text_block(hx + 8, y + 172, s["why"], "sans", 10, INK, 304, 11)
        cv.text(hx + 8, y + 204, s["source"], "sans", 9, MUTED)
    # grid
    x, y, w, h = boxes["grid"]
    gw, gh, gap = 237, 108, 10
    for i, s in enumerate([s for s in STORIES if s["kind"] == "grid"]):
        gx = x + (i % 4) * (gw + gap)
        gy = y + (i // 4) * (gh + 4)
        cv.fill_rect(gx, gy, gw, gh, CARD)
        cv.rect(gx, gy, gw, gh, HAIR)
        draw_scene(cv, s["scene"], gx + 1, gy + 1, gw - 2, 30)
        ky = gy + 40
        cv.text(gx + 6, ky, "%s - %s" % (s["city"], s["topic"]), "sans_b", 9,
                REGION_COLORS[s["region"]])
        bw = text_width("sans_b", 9, s["status"]) + 8
        cv.fill_rect(gx + gw - 6 - bw, ky - 9, bw, 12, _status_color(s["status"]))
        cv.text(gx + gw - 6 - bw + 4, ky, s["status"], "sans_b", 9, WHITE)
        cv.text_block(gx + 6, gy + 44, s["headline"], "serif_b", 12, INK, 219, 12)
        cv.text_block(gx + 6, gy + 72, s["body"], "sans", 10, INK, 219, 11)
        cv.text(gx + 6, gy + 103, s["source"], "sans", 9, MUTED)
    # ALSO
    x, y, w, h = boxes["also_head"]
    cv.text(x, y + 11, "ALSO ON SUNDAY 29 NOVEMBER: 48 MORE DATED STORIES",
            "sans_b", 11, INK)
    cv.text(x + w - text_width("sans", 9, "sources: see footer"), y + 11,
            "sources: see footer", "sans", 9, MUTED)
    x, y, w, h = boxes["also"]
    colw = 238
    for i, s in enumerate([s for s in STORIES if s["kind"] == "also"]):
        col, row = i % 4, i // 4
        ax = x + col * (colw + 8)
        ay = y + row * 11
        num = "%d " % s["id"]
        cv.text(ax, ay + 9, num, "sans_b", 10, TEAL)
        nx = ax + text_width("sans_b", 10, num)
        cv.text(nx, ay + 9, "%s: %s" % (s["city"], s["headline"]), "sans", 10,
                INK)
    # map + date check
    x, y, w, h = boxes["map"]
    draw_map(cv, x, y, w, h)
    x, y, w, h = boxes["datecheck"]
    cv.fill_rect(x, y, w, h, CARD)
    cv.rect(x, y, w, h, HAIR)
    cv.text(x + 8, y + 14, DATECHECK_TITLE, "sans_b", 11, RED)
    cv.text(x + 100, y + 14, "Left out, from earlier days:", "sans_b", 9, INK)
    for i, item in enumerate(DATECHECK_LEFT):
        col, row = i % 2, i // 2
        cv.text(x + 8 + col * 244, y + 30 + row * 11, "- " + item, "sans", 9,
                INK)
    cv.text(x + 8, y + 78, "Not yet:", "sans_b", 9, INK)
    for i, item in enumerate(DATECHECK_NOTYET):
        col, row = i % 2, i // 2
        cv.text(x + 8 + col * 244, y + 92 + row * 11, "- " + item, "sans", 9,
                INK)
    # footer
    x, y, w, h = boxes["footer"]
    fy = y
    fy += cv.text_block(x, fy, HOW_SURE, "sans", 9, MUTED, w, 11)
    fy += 2
    fy += cv.text_block(x, fy, SOURCES_LINE, "sans", 9, MUTED, w, 11)
    return cv


def _chunk(typ, data):
    c = struct.pack(">I", len(data)) + typ + data
    return c + struct.pack(">I", zlib.crc32(typ + data) & 0xFFFFFFFF)


def encode_png(cv):
    raw = bytearray()
    for yy in range(cv.h):
        raw.append(0)
        raw.extend(cv.px[yy * cv.w * 3:(yy + 1) * cv.w * 3])
    ihdr = struct.pack(">IIBBBBB", cv.w, cv.h, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr)
            + _chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + _chunk(b"IEND", b""))


def main():
    load_atlas()
    cv = render()
    data = encode_png(cv)
    out = os.environ.get("MAKEFUN_OUTPUT", "/output/entry.png")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "wb") as f:
        f.write(data)
    os.chmod(out, 0o644)
    print("wrote %s (%d bytes)" % (out, len(data)))


if __name__ == "__main__":
    main()
