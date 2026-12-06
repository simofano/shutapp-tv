"""Scritte di pubblicità sui canali TV ("PUBBLICITÀ", "Promo"…).

Alcuni canali scrivono negli angoli dello schermo che è in onda uno spot:
Frisbee mostra "PUBBLICITÀ" in alto a destra all'inizio di ogni spot e
"Promo" durante le autopromozioni. Qui si leggono i quattro angoli dello
screenshot con Tesseract (programma di OCR, pacchetto `tesseract-ocr`).

Per spendere poco sul Raspberry Pi: gli angoli messi uno sotto l'altro in
una sola immagine, e solo quelli che possono contenere una scritta chiara
(né troppo scuri né troppo chiari).

Tesseract si tiene caricato (la sua libreria C, via ctypes): avviare il
programma a ogni screenshot costa quasi tutto il tempo (sul Pi 3 circa
1,8 s a lettura, 29/11/2026). La libreria si prova prima in un processo a
parte: se lì va in errore grave, si usa il programma `tesseract` come prima,
e il servizio non cade.

Sulle app di streaming si legge anche quanto manca alla fine della
pubblicità ("Ad 0:18"), per lo schermo scuro con il conto alla rovescia
(ad_seconds, aggiunto il 05/12/2026).
"""

from __future__ import annotations

import atexit
import ctypes
import ctypes.util
import difflib
import io
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import unicodedata
from typing import Iterable, List, Optional, Sequence, Tuple

from PIL import Image

log = logging.getLogger("shutapp.adtext")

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

WINDOWS_DIR = r"C:\Program Files\Tesseract-OCR"
WINDOWS_PATH = os.path.join(WINDOWS_DIR, "tesseract.exe")
PSM_SPARSE = 11        # "testo sparso": scritte sparse in un'immagine


class TextUnavailable(Exception):
    """Tesseract manca o non funziona."""


# ----------------------------------------------------------------------
# Tesseract tenuto caricato (libreria C via ctypes)
# ----------------------------------------------------------------------

class TessLib:
    """Una istanza di Tesseract già pronta. Non va usata da due thread insieme."""

    def __init__(self, lib: ctypes.CDLL, api: int) -> None:
        self._lib, self._api = lib, api

    @classmethod
    def open(cls) -> "TessLib":
        lib, datapath = _load_library()
        lib.TessBaseAPICreate.restype = ctypes.c_void_p
        lib.TessBaseAPIInit3.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]
        lib.TessBaseAPISetVariable.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]
        lib.TessBaseAPISetPageSegMode.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.TessBaseAPISetImage.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int,
                                            ctypes.c_int, ctypes.c_int, ctypes.c_int]
        lib.TessBaseAPIGetUTF8Text.argtypes = [ctypes.c_void_p]
        lib.TessBaseAPIGetUTF8Text.restype = ctypes.c_void_p
        lib.TessDeleteText.argtypes = [ctypes.c_void_p]
        lib.TessBaseAPIEnd.argtypes = [ctypes.c_void_p]
        lib.TessBaseAPIDelete.argtypes = [ctypes.c_void_p]
        api = lib.TessBaseAPICreate()
        if not api:
            raise TextUnavailable("Tesseract: libreria non avviata")
        if lib.TessBaseAPIInit3(api, datapath, b"eng") != 0:
            lib.TessBaseAPIDelete(api)
            raise TextUnavailable("Tesseract: lingua inglese (eng) non trovata")
        # niente messaggi "Estimating resolution…" nel registro
        lib.TessBaseAPISetVariable(api, b"debug_file", os.devnull.encode())
        lib.TessBaseAPISetPageSegMode(api, PSM_SPARSE)
        return cls(lib, api)

    def read(self, gray: Image.Image) -> str:
        g = gray.convert("L")
        self._lib.TessBaseAPISetImage(self._api, g.tobytes(), g.width, g.height, 1, g.width)
        p = self._lib.TessBaseAPIGetUTF8Text(self._api)
        if not p:
            return ""
        try:
            return ctypes.string_at(p).decode("utf-8", "replace")
        finally:
            self._lib.TessDeleteText(p)

    def close(self) -> None:
        if self._api:
            self._lib.TessBaseAPIEnd(self._api)
            self._lib.TessBaseAPIDelete(self._api)
            self._api = None


_dll_dirs: list = []


def _load_library() -> Tuple[ctypes.CDLL, Optional[bytes]]:
    """Carica libtesseract. Restituisce la libreria e la cartella dei dati
    (None = quella predefinita, es. /usr/share/tesseract-ocr/…/tessdata)."""
    if os.name == "nt":
        if not os.path.isdir(WINDOWS_DIR):
            raise TextUnavailable("Tesseract non installato")
        if hasattr(os, "add_dll_directory") and not _dll_dirs:
            _dll_dirs.append(os.add_dll_directory(WINDOWS_DIR))
        for name in sorted(os.listdir(WINDOWS_DIR), reverse=True):
            if name.startswith("libtesseract") and name.endswith(".dll"):
                lib = ctypes.CDLL(os.path.join(WINDOWS_DIR, name))
                return lib, os.path.join(WINDOWS_DIR, "tessdata").encode()
        raise TextUnavailable("libreria di Tesseract non trovata")
    names = [ctypes.util.find_library("tesseract"), "libtesseract.so.5", "libtesseract.so.4"]
    for name in names:
        if not name:
            continue
        try:
            return ctypes.CDLL(name), None
        except OSError:
            continue
    raise TextUnavailable("libreria di Tesseract non trovata")


def _probe() -> None:
    """Eseguita in un processo a parte da `_library_is_safe`."""
    t = TessLib.open()
    t.read(Image.new("L", (64, 32), 255))
    t.close()
    print("OK")


def _library_is_safe() -> bool:
    """Prova la libreria in un processo separato: alcune versioni 4.x di
    Tesseract chiudono di colpo il programma se la lingua di sistema non è "C"."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    code = "import sys; sys.path.insert(0, %r); from shutapp_tv import adtext; adtext._probe()" % root
    try:
        r = subprocess.run([sys.executable, "-c", code], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        log.info("libreria di Tesseract non provata: %s", e)
        return False
    if r.returncode == 0 and b"OK" in r.stdout:
        return True
    err = r.stderr.decode("utf-8", "replace").strip().splitlines()
    log.info("libreria di Tesseract non usabile (%s): uso il programma tesseract",
             err[-1] if err else "codice %d" % r.returncode)
    return False


_engine_lock = threading.Lock()
_engine: object = None      # None = da decidere, False = programma, TessLib = libreria
USE_LIBRARY = True


def _get_engine() -> Optional[TessLib]:
    """La libreria già caricata, oppure None (si usa il programma). Chiamare col lock."""
    global _engine
    if _engine is None:
        _engine = False
        if USE_LIBRARY:
            try:
                if _library_is_safe():
                    _engine = TessLib.open()
                    atexit.register(_engine.close)
                    log.info("Tesseract caricato una volta sola (libreria)")
            except (OSError, AttributeError, TextUnavailable) as e:
                log.info("libreria di Tesseract non usabile (%s): uso il programma tesseract", e)
                _engine = False
    return _engine or None


def engine_name() -> str:
    """Come si legge: "libreria" o "programma" (per i test e la diagnosi)."""
    with _engine_lock:
        return "libreria" if _get_engine() else "programma"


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
    return find_words(read_text(corners, exe), words)


def read_text(img: Image.Image, exe: Optional[str] = None) -> str:
    """Testo dell'immagine: con la libreria già caricata se si può,
    altrimenti avviando il programma (o sempre il programma se c'è `exe`)."""
    if exe is None:
        with _engine_lock:
            engine = _get_engine()
            if engine is not None:
                return engine.read(img)
    return run_tesseract(img, exe)


# ---------- tempo che manca alla fine della pubblicità (app di streaming) ----------

# Netflix, Prime Video e Disney+ mostrano in alto a destra quanto manca:
# "Pubblicità 09", "Ad 0:18", "Pubblicità | 0:26" (screenshot 960×540).
TIMER_BOX = (720, 0, 960, 90)
TIMER_SCALE = 3
TIMER_BRIGHT = 130
_MIN_SEC = re.compile(r"(\d{1,2})\s*[:.]\s*([0-5]\d)")
_NUMBER = re.compile(r"(?<!\d)(\d{1,3})(?!\d)")


def timer_image(img: Image.Image) -> Image.Image:
    """Angolo in alto a destra, ingrandito, scritta nera su fondo bianco."""
    gray = img.crop(TIMER_BOX).convert("L")
    big = gray.resize((gray.width * TIMER_SCALE, gray.height * TIMER_SCALE), Image.LANCZOS)
    return big.point(lambda v: 0 if v > TIMER_BRIGHT else 255)


def parse_seconds(text: str) -> Optional[int]:
    """Secondi da "0:18", "1:05" o, come su Netflix, "09". None se non c'è un tempo."""
    m = _MIN_SEC.search(text)
    if m:
        return int(m.group(1)) * 60 + int(m.group(2))
    numbers = _NUMBER.findall(text)
    return int(numbers[-1]) if numbers else None   # "1 di 2 · 45": conta l'ultimo


def ad_seconds(img: Image.Image, exe: Optional[str] = None) -> Optional[int]:
    """Quanti secondi di pubblicità mancano secondo la scritta in alto a destra.
    None se non si legge. TextUnavailable se Tesseract non c'è."""
    return parse_seconds(read_text(timer_image(img), exe))
