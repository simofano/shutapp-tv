"""Scritte di pubblicità sui canali TV ("PUBBLICITÀ", "Promo"…).

Alcuni canali scrivono negli angoli dello schermo che è in onda uno spot:
Frisbee mostra "PUBBLICITÀ" in alto a destra all'inizio di ogni spot e
"Promo" durante le autopromozioni. Qui si leggono i quattro angoli dello
screenshot con Tesseract (programma di OCR, pacchetto `tesseract-ocr`).

Per spendere poco sul Raspberry Pi: un solo avvio di Tesseract per
screenshot, con gli angoli messi uno sotto l'altro, e solo gli angoli che
possono contenere una scritta chiara (né troppo scuri né troppo chiari).
"""

from __future__ import annotations

import difflib
import io
import os
import shutil
import subprocess
import unicodedata
from typing import Iterable, List, Optional, Sequence, Tuple

from PIL import Image

# Angoli dello screenshot 960×540: (sinistra, alto, destra, basso).
REGIONS: Tuple[Tuple[int, int, int, int], ...] = (
    (0, 0, 360, 110), (600, 0, 960, 110),        # in alto
    (0, 430, 360, 540), (600, 430, 960, 540),    # in basso
)
SCALE = 2              # ingrandimento: le scritte sono alte solo 10-15 pixel
BRIGHT = 170           # pixel più chiari di così = possibile scritta bianca
MIN_BRIGHT = 0.002     # sotto questa quota l'angolo non ha scritte chiare
MAX_BRIGHT = 0.35      # sopra: sfondo troppo chiaro, una scritta bianca non si distingue
GAP = 40               # spazio bianco tra un angolo e l'altro
TIMEOUT = 10.0

# Parole che indicano pubblicità (senza accenti, minuscole). Vale anche
# l'inizio della parola: "promo" trova "promozione", "pubblicita" trova
# "pubblicitaria".
DEFAULT_WORDS: Tuple[str, ...] = (
    "pubblicita", "promo", "promozionale", "telepromozione",
    "pubbliredazionale", "televendita",
)
SIMILAR = 0.8          # parole lette male: "PUBEBLICULA" vale "pubblicita"

WINDOWS_PATH = r"C:\Program Files\Tesseract-OCR\tesseract.exe"


class TextUnavailable(Exception):
    """Tesseract manca o non funziona."""


def find_tesseract() -> Optional[str]:
    path = shutil.which("tesseract")
    if path:
        return path
    if os.name == "nt" and os.path.exists(WINDOWS_PATH):
        return WINDOWS_PATH
    return None


def _bright_share(gray: Image.Image) -> float:
    hist = gray.histogram()
    return sum(hist[BRIGHT + 1:]) / float(gray.width * gray.height)


def corners_image(img: Image.Image) -> Optional[Image.Image]:
    """Gli angoli che possono avere una scritta, in bianco e nero
    (scritta nera su fondo bianco), uno sotto l'altro. None se nessuno."""
    parts = []
    for box in REGIONS:
        gray = img.crop(box).convert("L")
        share = _bright_share(gray)
        if share < MIN_BRIGHT or share > MAX_BRIGHT:
            continue
        big = gray.resize((gray.width * SCALE, gray.height * SCALE), Image.LANCZOS)
        parts.append(big.point(lambda v: 0 if v > BRIGHT else 255))
    if not parts:
        return None
    width = max(p.width for p in parts)
    height = sum(p.height for p in parts) + GAP * (len(parts) + 1)
    out = Image.new("L", (width, height), 255)
    y = GAP
    for p in parts:
        out.paste(p, (0, y))
        y += p.height + GAP
    return out


def run_tesseract(img: Image.Image, exe: Optional[str] = None) -> str:
    exe = exe or find_tesseract()
    if not exe:
        raise TextUnavailable("Tesseract non installato (sul Pi: sudo apt install tesseract-ocr)")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    env = dict(os.environ, OMP_THREAD_LIMIT="1")   # su immagini piccole più thread rallentano
    try:
        r = subprocess.run([exe, "stdin", "stdout", "--psm", "11", "-l", "eng"],
                           input=buf.getvalue(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=TIMEOUT, env=env)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise TextUnavailable("Tesseract non risponde: %s" % e) from e
    if r.returncode != 0:
        err = r.stderr.decode("utf-8", "replace").strip().splitlines()
        raise TextUnavailable("Tesseract: %s" % (err[-1] if err else "errore %d" % r.returncode))
    return r.stdout.decode("utf-8", "replace")


def tokens(text: str) -> List[str]:
    """Parole in minuscolo, senza accenti e senza simboli."""
    t = unicodedata.normalize("NFKD", text)
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    t = "".join(c if c.isalpha() else " " for c in t)
    return t.split()


def word_matches(token: str, word: str) -> bool:
    if token == word:
        return True
    if len(word) >= 5 and token.startswith(word):
        return True
    if len(word) >= 6 and len(token) >= 5 and abs(len(token) - len(word)) <= 2:
        return difflib.SequenceMatcher(None, token, word).ratio() >= SIMILAR
    return False


def find_words(text: str, words: Iterable[str] = DEFAULT_WORDS) -> List[str]:
    """Le parole dell'elenco trovate nel testo (ognuna una volta)."""
    found: List[str] = []
    wl = [tokens(w)[0] for w in words if tokens(w)]
    for tok in tokens(text):
        for w in wl:
            if word_matches(tok, w):
                if w not in found:
                    found.append(w)
                break
    return found


def ad_words(img: Image.Image, words: Sequence[str] = DEFAULT_WORDS,
             exe: Optional[str] = None) -> List[str]:
    """Parole di pubblicità negli angoli dello screenshot ([] se nessuna)."""
    corners = corners_image(img)
    if corners is None:
        return []
    return find_words(run_tesseract(corners, exe), words)
