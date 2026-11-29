"""Riconoscitori di pubblicità sugli screenshot 960×540 della TV.

Porting di AdDetectors.java (stesse soglie) più le regole dei loghi decise
il 28/11/2026: fino a 3 loghi per canale, riapprendimento a ogni cambio
canale, muto "armato" solo dopo una conferma e limite di 8 minuti di spot.

Funziona con Python 3.9 e Pillow 8.1 (quelli di Raspbian 11).
"""

from __future__ import annotations

import base64
import io
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from PIL import Image


def open_image(data: bytes) -> Image.Image:
    """Decodifica uno screenshot (JPEG o PNG) in RGB."""
    img = Image.open(io.BytesIO(data))
    return img.convert("RGB")


# ----------------------------------------------------------------------
# Netflix: barretta arancione verticale + testo bianco ("Pubblicità 09")
# in alto a destra. Il resto del video è nero (protetto): segnale pulito.
# ----------------------------------------------------------------------

@dataclass
class NetflixStats:
    orange: int
    white: int
    box_w: int
    box_h: int
    is_ad: bool


def netflix_stats(img: Image.Image) -> NetflixStats:
    w, h = img.size
    # Coordinate riportate alla base 960×540, qualunque sia la risoluzione.
    x0, y0, x1, y1 = w * 680 // 960, 0, w, h * 90 // 540
    data = img.crop((x0, y0, x1, y1)).convert("RGB").tobytes()
    rw = x1 - x0

    orange = white = 0
    min_x = min_y = 1 << 30
    max_x = max_y = -1
    for i in range(0, len(data), 3):
        r, g, b = data[i], data[i + 1], data[i + 2]
        if r > 180 and 120 < g < 215 and b < 140 and r - b > 80:
            orange += 1
            p = i // 3
            x, y = p % rw, p // rw
            if x < min_x:
                min_x = x
            if x > max_x:
                max_x = x
            if y < min_y:
                min_y = y
            if y > max_y:
                max_y = y
        elif r > 190 and g > 190 and b > 190:
            white += 1

    if orange == 0:
        return NetflixStats(0, white, 0, 0, False)
    bw, bh = max_x - min_x + 1, max_y - min_y + 1
    scale = max(1, h // 540)
    # Barretta verticale stretta e piena, non una macchia arancione qualsiasi.
    is_ad = (orange >= 25 and white >= 30
             and bh >= 15 * scale and bw <= 12 * scale
             and orange >= bw * bh * 6 // 10)
    return NetflixStats(orange, white, bw, bh, is_ad)


def netflix_ad(img: Image.Image) -> bool:
    return netflix_stats(img).is_ad


# ----------------------------------------------------------------------
# Prime Video e Disney+ (screenshot reali del 28/11/2026, vedi HANDOFF.md).
# Come su Netflix il video è nero (protetto) e il segno dello spot è in alto
# a destra; durante il film quell'angolo non ha pixel chiari.
# ----------------------------------------------------------------------

def _corner_lit(img: Image.Image) -> int:
    """Pixel non neri nell'angolo alto destro (veloce: fatto da Pillow in C)."""
    w, h = img.size
    reg = img.crop((w * 680 // 960, 0, w, h * 90 // 540)).convert("L")
    return sum(reg.histogram()[31:])


def _corner(img: Image.Image):
    """Angolo alto destro (base 960×540: x 680–960, y 0–90) come righe di pixel RGB."""
    w, h = img.size
    x0, y1 = w * 680 // 960, h * 90 // 540
    reg = img.crop((x0, 0, w, y1)).convert("RGB")
    rw, rh = reg.size
    data = reg.tobytes()
    rows = [[(data[(y * rw + x) * 3], data[(y * rw + x) * 3 + 1], data[(y * rw + x) * 3 + 2])
             for x in range(rw)] for y in range(rh)]
    return rows, max(1.0, h / 540.0)


def _box(points):
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


@dataclass
class StreamStats:
    is_ad: bool
    detail: str


def prime_stats(img: Image.Image) -> StreamStats:
    """Prime Video: "pillola" grigio scuro con "Ad" giallo e conto alla rovescia bianco."""
    lit = _corner_lit(img)
    if lit < 600 * (img.size[1] / 540.0) ** 2:          # angolo nero: film, risposta veloce
        return StreamStats(False, "angolo scuro (%d pixel non neri)" % lit)
    rows, s = _corner(img)
    grey, yellow, white = [], [], []
    for y, row in enumerate(rows):
        for x, (r, g, b) in enumerate(row):
            hi, lo = max(r, g, b), min(r, g, b)
            if 30 <= hi <= 95 and hi - lo <= 18:
                grey.append((x, y))
            elif r > 150 and g > 120 and b < 130 and r - b > 50 and abs(r - g) < 50:
                yellow.append((x, y))
            elif lo > 170:
                white.append((x, y))
    detail = "grigi=%d gialli=%d bianchi=%d" % (len(grey), len(yellow), len(white))
    if len(grey) < 600 * s * s or len(yellow) < 10 * s * s or len(white) < 20 * s * s:
        return StreamStats(False, detail)
    gx0, gy0, gx1, gy1 = _box(grey)
    yx0, yy0, yx1, yy1 = _box(yellow)
    compact = gx1 - gx0 <= 140 * s and gy1 - gy0 <= 45 * s
    inside = gx0 <= yx0 and yx1 <= gx1 and gy0 <= yy0 and yy1 <= gy1
    ad_left = sum(p[0] for p in yellow) / len(yellow) < sum(p[0] for p in white) / len(white)
    return StreamStats(compact and inside and ad_left,
                       detail + " pillola=%dx%d" % (gx1 - gx0 + 1, gy1 - gy0 + 1))


def prime_ad(img: Image.Image) -> bool:
    return prime_stats(img).is_ad


def disney_stats(img: Image.Image) -> StreamStats:
    """Disney+: "Pubblicità | 0:26" bianco e sotto una barretta orizzontale sottile
    (parte dorata che cresce + parte grigia)."""
    lit = _corner_lit(img)
    if lit < 130 * (img.size[1] / 540.0) ** 2:          # angolo nero: film, risposta veloce
        return StreamStats(False, "angolo scuro (%d pixel non neri)" % lit)
    rows, s = _corner(img)
    white = [(x, y) for y, row in enumerate(rows) for x, p in enumerate(row) if min(p) > 170]
    # Barretta: righe con una lunga fila continua di pixel non neri.
    bar_rows = []
    for y, row in enumerate(rows):
        run = best = 0
        for p in row:
            run = run + 1 if max(p) > 35 else 0
            best = max(best, run)
        if best >= 70 * s:
            bar_rows.append(y)
    detail = "bianchi=%d righe_barretta=%s" % (len(white), bar_rows[:6])
    if len(white) < 60 * s * s or not bar_rows:
        return StreamStats(False, detail)
    # La barretta è sottile (al massimo 5 righe di fila) e sta subito sotto la scritta.
    bar_top, bar_bottom = bar_rows[0], bar_rows[-1]
    thin = bar_bottom - bar_top <= 5 * s and len(bar_rows) == bar_bottom - bar_top + 1
    above = [p for p in white if p[1] < bar_top]
    near = bool(above) and 0 < bar_top - max(p[1] for p in above) <= 20 * s
    return StreamStats(thin and near and len(above) >= 60 * s * s, detail)


def disney_ad(img: Image.Image) -> bool:
    return disney_stats(img).is_ad


# ----------------------------------------------------------------------
# Canali TV: il logo nell'angolo sparisce durante gli spot.
# Si lavora sui bordi (non sui colori) perché molti loghi sono semitrasparenti.
# ----------------------------------------------------------------------

SW, SH = 480, 270          # immagine ridotta
RW, RH = 130, 50           # larghezza/altezza di ogni angolo
N = RW * RH * 2            # pixel analizzati (angolo sx + angolo dx)
EDGE_THRESHOLD = 40


def small_frame(img: Image.Image) -> Image.Image:
    """Riduce lo screenshot a 480×270.

    BOX (media dei pixel) è il più vicino a createScaledBitmap di Android su
    960×540 → 480×270: Cartoonito dà 347 pixel di bordo contro 352 in Java
    (BILINEAR di Pillow sfuma di più: 305).
    """
    img = img.convert("RGB")
    if img.size != (SW, SH):
        img = img.resize((SW, SH), Image.BOX)
    return img


def _lum_rows(small: Image.Image, rows: int) -> List[List[int]]:
    data = small.crop((0, 0, SW, rows)).tobytes()
    out = []
    for y in range(rows):
        base = y * SW * 3
        row = data[base:base + SW * 3]
        out.append([(row[k] * 3 + row[k + 1] * 6 + row[k + 2]) // 10
                    for k in range(0, SW * 3, 3)])
    return out


def corner_edges(small: Image.Image) -> bytes:
    """Mappa dei bordi negli angoli alti: N byte, 1 = c'è un bordo."""
    lum = _lum_rows(small, RH + 1)
    e = bytearray(N)
    i = 0
    for side in (0, 1):
        xs = 0 if side == 0 else SW - RW - 1
        for y in range(RH):
            row, below = lum[y], lum[y + 1]
            for x in range(xs, xs + RW):
                l = row[x]
                if abs(l - row[x + 1]) + abs(l - below[x]) > EDGE_THRESHOLD:
                    e[i] = 1
                i += 1
    return bytes(e)


def center_signature(small: Image.Image) -> List[int]:
    """Impronta grossolana della zona centrale, per capire se la scena cambia."""
    px = small.load()
    sig = []
    bx, by = 240 // 8, 120 // 4
    for j in range(4):
        for i in range(8):
            total = n = 0
            for y in range(70 + j * by, 70 + (j + 1) * by, 3):
                for x in range(120 + i * bx, 120 + (i + 1) * bx, 3):
                    r, g, b = px[x, y][:3]
                    total += (r * 3 + g * 6 + b) // 10
                    n += 1
            sig.append(total // max(1, n))
    return sig


def sig_diff(a: Optional[List[int]], b: Optional[List[int]]) -> int:
    if a is None or b is None:
        return 0
    return sum(abs(x - y) for x, y in zip(a, b)) // len(a)


def frame_features(img: Image.Image) -> Tuple[bytes, List[int]]:
    """Bordi degli angoli e impronta del centro di uno screenshot."""
    small = small_frame(img)
    return corner_edges(small), center_signature(small)


def edge_count(edges: bytes, side: Optional[int] = None) -> int:
    """Pixel di bordo: tutti, solo angolo sinistro (0) o destro (1)."""
    half = N // 2
    if side is None:
        return sum(edges)
    return sum(edges[side * half:(side + 1) * half])


class LogoLearner:
    """Apprendimento di una maschera di logo (come LogoLearner.java)."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.count = [0] * N
        self.frames = 0
        self.variety = 0
        self.last_sig: Optional[List[int]] = None

    def add(self, edges: bytes, sig: List[int]) -> None:
        count = self.count
        for i, v in enumerate(edges):
            if v:
                count[i] += 1
        self.frames += 1
        if sig_diff(sig, self.last_sig) > 15:
            self.variety += 1
        self.last_sig = sig

    def enough_data(self) -> bool:
        return self.frames >= 15 and self.variety >= 6

    def mask(self) -> Optional[bytes]:
        """Maschera del logo, o None se non c'è niente di stabile."""
        limit = self.frames * 8 // 10
        m = bytes(1 if c >= limit else 0 for c in self.count)
        n = sum(m)
        # Troppo pochi pixel = nessun logo; troppi = scena statica, inaffidabile.
        if n < 25 or n > N * 15 // 100:
            return None
        return m


def logo_score(mask: bytes, edges: bytes) -> int:
    """Quota (0–100) dei pixel del logo che hanno un bordo in questo fotogramma."""
    tot = hit = 0
    for m, e in zip(mask, edges):
        if m:
            tot += 1
            if e:
                hit += 1
    return hit * 100 // tot if tot else 0


MIN_CORNER_PIXELS = 25     # un angolo conta solo con almeno tanti pixel di maschera


def corner_score(mask: bytes, edges: bytes) -> int:
    """Punteggio di un logo: il migliore tra angolo sinistro e destro.

    Regola del 28/11/2026: se nella maschera è finito anche il riquadro del
    tempo di una partita (di solito a sinistra) e poi sparisce, il logo a
    destra basta a dire "programma". Un angolo conta solo se la maschera ha lì
    almeno 25 pixel; se nessuno li ha, si usa tutta la maschera.
    """
    half = N // 2
    best = -1
    for side in (0, 1):
        m = mask[side * half:(side + 1) * half]
        if sum(m) >= MIN_CORNER_PIXELS:
            best = max(best, logo_score(m, edges[side * half:(side + 1) * half]))
    return best if best >= 0 else logo_score(mask, edges)


def encode_mask(m: bytes) -> str:
    """Stesso formato dell'app Java: bit per pixel, LSB prima, Base64."""
    b = bytearray((N + 7) // 8)
    for i, v in enumerate(m):
        if v:
            b[i >> 3] |= 1 << (i & 7)
    return base64.b64encode(bytes(b)).decode("ascii")


def decode_mask(s: Optional[str]) -> Optional[bytes]:
    if not s:
        return None
    try:
        b = base64.b64decode(s)
    except ValueError:
        return None
    if len(b) != (N + 7) // 8:
        return None
    return bytes(1 if b[i >> 3] & (1 << (i & 7)) else 0 for i in range(N))


# ----------------------------------------------------------------------
# Memoria dei loghi di un canale e regole di decisione.
# ----------------------------------------------------------------------

MAX_LOGOS = 3              # loghi tenuti per canale
PRESENT = 45               # punteggio >= : logo presente
ABSENT = 15                # punteggio <  : logo assente
ABSENT_CHECKS = 2          # controlli di fila senza logo prima del muto
CONFIRM_PCT = 60           # % di fotogrammi in cui un logo salvato deve vedersi
RELEARN_MAX_S = 180        # durata massima del riapprendimento
MAX_AD_S = 8 * 60          # spot più lunghi = il logo è probabilmente cambiato


@dataclass
class SavedLogo:
    mask: bytes
    learned: float
    last_seen: float

    def to_dict(self) -> dict:
        return {"mask": encode_mask(self.mask), "learned": self.learned,
                "last_seen": self.last_seen}

    @classmethod
    def from_dict(cls, d: dict) -> Optional["SavedLogo"]:
        m = decode_mask(d.get("mask"))
        if m is None:
            return None
        learned = float(d.get("learned", 0))
        return cls(m, learned, float(d.get("last_seen", learned)))


@dataclass
class Verdict:
    ad: bool                 # True = la TV deve essere in muto
    score: int               # punteggio del logo migliore (0 se nessun logo)
    learning: bool           # riapprendimento in corso
    armed: bool              # il muto può scattare
    frames: int              # fotogrammi del riapprendimento in corso
    event: Optional[str] = None   # "learned", "confirmed", "timeout", "gave_up"
    save_now: bool = False   # loghi cambiati: salvarli subito


@dataclass
class ChannelWatch:
    """Stato del riconoscimento su un canale, dal cambio canale in poi.

    Non fa rete né file: riceve i bordi e l'impronta di ogni screenshot e
    decide. Il guardiano salva `logos` quando `save_now` è vero o `dirty`.
    """

    logos: List[SavedLogo]
    now: float
    learner: LogoLearner = field(default_factory=LogoLearner)
    learning: bool = True
    learn_start: float = 0.0
    present: List[int] = field(default_factory=list)
    armed: bool = False
    ad: bool = False
    absent: int = 0
    ad_since: Optional[float] = None
    dirty: bool = False

    def __post_init__(self) -> None:
        self.logos = list(self.logos)[:MAX_LOGOS]
        self._start_learning(self.now)

    def _start_learning(self, now: float) -> None:
        self.learning = True
        self.learn_start = now
        self.learner.reset()
        self.present = [0] * len(self.logos)

    def _scores(self, edges: bytes) -> List[int]:
        return [corner_score(lg.mask, edges) for lg in self.logos]

    def _add_logo(self, mask: bytes, now: float) -> None:
        self.logos.append(SavedLogo(mask, now, now))
        while len(self.logos) > MAX_LOGOS:
            # Via quello visto meno di recente, non il più vecchio.
            oldest = min(range(len(self.logos)), key=lambda i: self.logos[i].last_seen)
            del self.logos[oldest]

    def step(self, edges: bytes, sig: List[int], now: float) -> Verdict:
        event = None
        save_now = False
        scores = self._scores(edges)

        # --- riapprendimento (sugli stessi screenshot) ---
        if self.learning:
            self.learner.add(edges, sig)
            for i, s in enumerate(scores):
                if s >= PRESENT:
                    self.present[i] += 1
            if self.logos and now - self.learn_start > RELEARN_MAX_S:
                self.learning = False
                event = "gave_up"
            elif self.learner.enough_data():
                frames = self.learner.frames
                confirmed = [i for i, c in enumerate(self.present)
                             if c * 100 >= frames * CONFIRM_PCT]
                if confirmed:
                    best = max(confirmed, key=lambda i: self.present[i])
                    self.logos[best].last_seen = now
                    self.learning = False
                    self.dirty = True
                    event = "confirmed"
                else:
                    m = self.learner.mask()
                    if m is not None:
                        self._add_logo(m, now)
                        self.learning = False
                        self.armed = True
                        save_now = True
                        event = "learned"
                        scores = self._scores(edges)
                    else:
                        self.learner.reset()
                        self.present = [0] * len(self.logos)

        # --- riconoscimento ---
        best_i = max(range(len(scores)), key=lambda i: scores[i]) if scores else -1
        best = scores[best_i] if scores else 0
        if not self.logos:
            self.ad = False
        elif best >= PRESENT:
            self.logos[best_i].last_seen = now
            self.dirty = True
            self.armed = True
            self.absent = 0
            self.ad = False
            self.ad_since = None
        elif best < ABSENT:
            self.absent += 1
            if self.absent >= ABSENT_CHECKS and self.armed and not self.ad:
                self.ad = True
                self.ad_since = now

        # --- spot troppo lungo: il logo è probabilmente cambiato ---
        if self.ad and self.ad_since is not None and now - self.ad_since > MAX_AD_S:
            self.ad = False
            self.ad_since = None
            self.armed = False
            self.absent = 0
            self._start_learning(now)
            event = "timeout"

        return Verdict(self.ad, best, self.learning, self.armed,
                       self.learner.frames if self.learning else 0, event, save_now)
