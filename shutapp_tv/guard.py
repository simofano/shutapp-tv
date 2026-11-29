"""Guardiano di una TV: guarda gli screenshot e mette in muto durante gli spot.

Porting di TvGuard.java più le regole decise il 28/11/2026 (vedi HANDOFF.md):
messaggio sulla TV, schermo nero ritardato, volume basso invece del muto,
3 loghi per canale. Ogni TV ha il suo Guard in un thread separato.
Sui canali, oltre al logo, si possono cercare le scritte "PUBBLICITÀ" o
"Promo" negli angoli (adtext.py, aggiunto il 29/11/2026).
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import asdict, dataclass, fields
from typing import Callable, Dict, List, Optional, Sequence

from . import adtext, detectors
from .ssap import APP_DISNEY, APP_LIVETV, APP_NETFLIX, APP_PRIME, PairingError

log = logging.getLogger("shutapp.guard")

MSG_AD_START = "🔇 shutApp: pubblicità in muto"
MSG_AD_END = "🔊 shutApp: fine pubblicità"

# App di streaming: appId → (opzione che le attiva, nome da mostrare, riconoscitore).
STREAMING = {
    APP_NETFLIX: ("netflix", "Netflix", detectors.netflix_ad),
    APP_PRIME: ("prime", "Prime Video", detectors.prime_ad),
    APP_DISNEY: ("disney", "Disney+", detectors.disney_ad),
}


@dataclass
class Options:
    """Opzioni di una TV (valori comuni, sovrascrivibili per TV)."""
    netflix: bool = True
    prime: bool = True
    disney: bool = True
    live: bool = True               # canali: logo che sparisce
    live_text: bool = False         # canali: scritte "PUBBLICITÀ", "Promo"…
    text_hold: int = 25             # secondi di muto dopo l'ultima scritta vista
    blank: bool = False             # schermo nero durante gli spot
    toasts: bool = True             # messaggio a comparsa a inizio spot
    toast_end: bool = False         # messaggio anche a fine spot
    low_volume: bool = False        # volume basso invece del muto
    low_volume_level: int = 3

    @classmethod
    def from_dict(cls, *layers: Optional[dict]) -> "Options":
        """Unisce i livelli: i successivi sovrascrivono i precedenti."""
        o = cls()
        names = {f.name for f in fields(cls)}
        for layer in layers:
            for k, v in (layer or {}).items():
                if k in names:
                    setattr(o, k, int(v) if k in INT_OPTIONS else bool(v))
        return o

    def to_dict(self) -> dict:
        return asdict(self)

    def any_live(self) -> bool:
        return self.live or self.live_text

    def anything_on(self) -> bool:
        return self.any_live() or any(getattr(self, opt) for opt, _, _ in STREAMING.values())


INT_OPTIONS = ("low_volume_level", "text_hold")


@dataclass
class Timing:
    netflix: float = 1.5
    live: float = 2.5               # canali: controllo del logo
    live_text: float = 0.5          # canali con le scritte: pausa tra i controlli
    idle: float = 4.0
    channel_check: float = 8.0
    blank_delay: float = 3.0        # dopo il messaggio, poi schermo nero
    backoff_min: float = 5.0
    backoff_max: float = 60.0
    logo_flush: float = 600.0       # salva "ultima volta visto" ogni 10 minuti


class LogoStore:
    """Dove si tengono i loghi di una TV. In memoria; store.py lo salva su file."""

    def __init__(self) -> None:
        self.data: Dict[str, List[detectors.SavedLogo]] = {}

    def load(self, channel: str) -> List[detectors.SavedLogo]:
        return list(self.data.get(channel, []))

    def save(self, channel: str, logos: List[detectors.SavedLogo]) -> None:
        self.data[channel] = list(logos)

    def clear(self) -> None:
        self.data.clear()


class Guard:
    """Guardiano di una TV.

    connect(): restituisce un oggetto TV collegato (es. ssap.LgTv) con i
    metodi foreground_app, current_channel, screenshot, set_mute, get_mute,
    get_volume, set_volume, screen_off, screen_on, toast, close.
    options(): opzioni correnti, rilette a ogni giro.
    words(): parole delle scritte di pubblicità (elenco modificabile).
    read_text(img, words): parole trovate nello screenshot (di base adtext.ad_words).
    """

    def __init__(self, name: str, connect: Callable[[], object],
                 options: Callable[[], Options], logos: Optional[LogoStore] = None,
                 timing: Optional[Timing] = None,
                 clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time,
                 words: Callable[[], Sequence[str]] = lambda: adtext.DEFAULT_WORDS,
                 read_text: Callable[..., List[str]] = adtext.ad_words) -> None:
        self.name = name
        self._connect = connect
        self._options = options
        self._words = words
        self._read_text = read_text
        self.logos = logos or LogoStore()
        self.t = timing or Timing()
        self.clock, self.wall = clock, wall

        self.tv = None
        self.backoff = self.t.backoff_min
        # cosa abbiamo fatto noi: si ripristina solo questo
        self.in_ad = False
        self.we_muted = False
        self.we_blanked = False
        self.we_lowered = False
        self.saved_volume: Optional[int] = None
        self.lowered_to: Optional[int] = None
        self.blank_at: Optional[float] = None
        # canali
        self.channel: Optional[str] = None
        self.watch: Optional[detectors.ChannelWatch] = None
        self.last_channel_check = -1e18
        self.last_flush = 0.0
        self.last_logo_step = -1e18
        self.last_verdict: Optional[detectors.Verdict] = None
        # scritte di pubblicità
        self.text_seen_at: Optional[float] = None
        self.text_words: List[str] = []
        self._relearn = False
        self._forget = False

        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._status_lock = threading.Lock()
        self._status: dict = {"state": "starting", "message": "Avvio…", "connected": False}

    # ---------- thread ----------

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self.run, name="guard-" + self.name, daemon=True)
        self._thread.start()

    def stop(self, wait: float = 15.0) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(wait)

    def run(self) -> None:
        while not self._stop.is_set():
            delay = self.tick()
            self._stop.wait(delay)
        self.shutdown()

    def shutdown(self) -> None:
        """Ripristina la TV e chiude (allo spegnimento del servizio)."""
        try:
            self._restore(self._options(), end_toast=False)
        except Exception as e:  # noqa: BLE001
            log.warning("%s: ripristino all'uscita fallito: %s", self.name, e)
        self._flush_logos(force=True)
        self._disconnect()
        self._set_status("stopped", "Fermo", connected=False)

    # ---------- comandi da fuori (pagina web, CLI) ----------

    def relearn_channel(self) -> None:
        """Dimentica i loghi del canale attuale e li reimpara."""
        self._relearn = True

    def forget_logos(self) -> None:
        """Dimentica tutti i loghi di questa TV (eseguito dal thread del guardiano)."""
        self._forget = True

    def status(self) -> dict:
        with self._status_lock:
            return dict(self._status)

    # ---------- un giro ----------

    def tick(self) -> float:
        """Un giro di controllo. Restituisce quanti secondi aspettare."""
        try:
            opts = self._options()
            if self._forget:
                self._forget = False
                if self.watch is not None:
                    self._restore(opts, end_toast=False)
                    self.watch = detectors.ChannelWatch([], now=self.wall())
                self.logos.clear()
                log.info("%s: loghi dimenticati", self.name)
            if not opts.anything_on():
                self._restore(opts, end_toast=False)
                self._flush_logos(force=True)
                self._disconnect()
                self._set_status("disabled", "Spento (tutte le app e i canali disattivati)", connected=False)
                return self.t.idle
            if self.tv is None:
                self.tv = self._connect()
                log.info("%s: collegata", self.name)
            delay = self._cycle(opts)
            self.backoff = self.t.backoff_min
            return delay
        except PairingError as e:
            self._lost()
            self._set_status("needs_pairing", "Abbinamento da rifare: %s" % e,
                             connected=False, error=str(e))
            log.warning("%s: %s", self.name, e)
            return self.t.backoff_max
        except Exception as e:  # noqa: BLE001 — un errore non deve fermare il servizio
            self._lost()
            delay = self.backoff
            self.backoff = min(self.backoff * 2, self.t.backoff_max)
            self._set_status("unreachable", "TV non raggiungibile, riprovo tra %d s" % delay,
                             connected=False, error=str(e))
            log.info("%s: non raggiungibile (%s), riprovo tra %d s", self.name, e, delay)
            return delay

    def _cycle(self, opts: Options) -> float:
        tv = self.tv
        if self.blank_at is not None and self.clock() >= self.blank_at:
            self.blank_at = None
            self._screen_off()

        app = tv.foreground_app()
        stream = STREAMING.get(app)
        if stream is not None and getattr(opts, stream[0]):
            option, label, detect = stream
            self._leave_live()
            img = detectors.open_image(tv.screenshot())
            ad = detect(img)
            self._set_ad(ad, opts)
            self._set_status("streaming_ad" if ad else "streaming",
                             "%s: %s" % (label, "PUBBLICITÀ" if ad else "contenuto"),
                             app=app, service=label)
            return self.t.netflix

        if app == APP_LIVETV and opts.any_live():
            return self._live(opts)

        self._leave_live()
        self._restore(opts, end_toast=False)
        self._set_status("waiting", "In attesa (app: %s)" % (app or "?"), app=app)
        return self.t.idle

    def _live(self, opts: Options) -> float:
        tv = self.tv
        now = self.clock()
        # Durante uno spot il canale si ricontrolla a ogni giro: se l'utente
        # cambia canale, il nuovo non deve restare muto fino a 8 s.
        if (self.watch is None or self.in_ad
                or now - self.last_channel_check >= self.t.channel_check):
            self.last_channel_check = now
            ch = tv.current_channel().key
            if ch != self.channel:
                self._restore(opts, end_toast=False)
                self._flush_logos(force=True)
                self.channel = ch
                self.watch = detectors.ChannelWatch(self.logos.load(ch), now=self.wall())
                self.text_seen_at, self.text_words = None, []
                self.last_logo_step, self.last_verdict = -1e18, None
                log.info("%s: canale %s, %d loghi salvati", self.name, ch, len(self.watch.logos))

        if self._relearn:
            self._relearn = False
            self._restore(opts, end_toast=False)
            self.logos.save(self.channel, [])
            self.watch = detectors.ChannelWatch([], now=self.wall())
            self.last_logo_step, self.last_verdict = -1e18, None
        img = detectors.open_image(tv.screenshot())

        # Con le scritte i controlli sono più fitti (una scritta può durare
        # 2 s), ma il logo si guarda sempre ogni `t.live` secondi: le sue
        # regole (fotogrammi da imparare, controlli senza logo) restano uguali.
        v = None
        if not opts.live:
            self.last_verdict = None
        elif now - self.last_logo_step < self.t.live and self.last_verdict is not None:
            v = self.last_verdict
        else:
            self.last_logo_step = now
            edges, sig = detectors.frame_features(img)
            v = self.last_verdict = self.watch.step(edges, sig, self.wall())
            if v.event:
                log.info("%s: canale %s, evento logo: %s", self.name, self.channel, v.event)
            if v.save_now or v.event in ("confirmed", "timeout"):
                self._flush_logos(force=True)
            else:
                self._flush_logos()
        text_ad, text_error = False, None
        if opts.live_text:
            text_ad, text_error = self._text_check(img, opts)
        logo_ad = bool(v and v.ad)
        self._set_ad(logo_ad or text_ad, opts)

        extra = {"app": APP_LIVETV, "channel": self.channel}
        if text_ad:
            state, msg = "live_ad", "PUBBLICITÀ (scritta «%s»)" % ", ".join(self.text_words)
        elif v is not None and v.learning and not self.watch.logos:
            state, msg = "learning", "imparo il logo (%d fotogrammi)" % v.frames
        elif logo_ad:
            state, msg = "live_ad", "PUBBLICITÀ"
        else:
            state, msg = "live", "programma"
            if v is not None and v.learning:
                msg += ", ricontrollo il logo"
        if v is not None:
            msg += " (logo %d%%)" % v.score
            extra.update(score=v.score, logos=len(self.watch.logos), learning=v.learning, armed=v.armed)
        if text_error:
            msg += " · scritte: %s" % text_error
            extra["text_error"] = text_error
        self._set_status(state, "Canale %s: %s" % (self.channel, msg), **extra)
        return self.t.live_text if opts.live_text else self.t.live

    def _text_check(self, img, opts: Options):
        """Cerca le scritte di pubblicità. Il muto resta per `text_hold` secondi
        dopo l'ultima scritta vista: su Frisbee la scritta compare solo
        all'inizio di ogni spot. Restituisce (pubblicità?, errore)."""
        now = self.clock()
        error = None
        try:
            found = self._read_text(img, self._words())
        except adtext.TextUnavailable as e:
            found, error = [], str(e)
        if found:
            if self.text_seen_at is None:
                log.info("%s: canale %s, scritta di pubblicità: %s", self.name, self.channel, ", ".join(found))
            self.text_seen_at, self.text_words = now, found
        active = self.text_seen_at is not None and now - self.text_seen_at < max(0, opts.text_hold)
        if not active:
            self.text_seen_at, self.text_words = None, []
        return active, error

    def _leave_live(self) -> None:
        if self.watch is not None:
            self._flush_logos(force=True)
        self.channel = None
        self.watch = None
        self.text_seen_at, self.text_words = None, []

    # ---------- azioni sulla TV ----------

    def _set_ad(self, ad: bool, opts: Options) -> None:
        if ad and not self.in_ad:
            self._start_ad(opts)
        elif not ad and self.in_ad:
            self._restore(opts, end_toast=True)

    def _start_ad(self, opts: Options) -> None:
        tv = self.tv
        self.in_ad = True
        log.info("%s: inizio pubblicità", self.name)
        if opts.toasts:
            self._toast(MSG_AD_START)
        if opts.low_volume:
            vol = tv.get_volume()
            level = max(0, opts.low_volume_level)
            if vol > level:
                tv.set_volume(level)
                self.we_lowered = True
                self.saved_volume, self.lowered_to = vol, level
        else:
            # Se l'utente l'aveva già messa in muto, il muto non è "nostro".
            if tv.get_mute() is not True:
                tv.set_mute(True)
                self.we_muted = True
        if opts.blank:
            if opts.toasts:
                self.blank_at = self.clock() + self.t.blank_delay   # prima si legge il messaggio
            else:
                self._screen_off()

    def _restore(self, opts: Options, end_toast: bool) -> None:
        """Toglie muto, volume basso e schermo nero, ma solo se li abbiamo messi noi."""
        was_ad = self.in_ad
        self.blank_at = None
        tv = self.tv
        if tv is None:
            self._forget_flags()
            return
        if self.we_blanked:
            tv.screen_on()
            self.we_blanked = False
        if self.we_lowered:
            # Se l'utente ha cambiato volume col telecomando, non lo tocchiamo.
            if tv.get_volume() == self.lowered_to:
                tv.set_volume(self.saved_volume)
            self.we_lowered = False
            self.saved_volume = self.lowered_to = None
        if self.we_muted:
            tv.set_mute(False)
            self.we_muted = False
        self.in_ad = False
        if was_ad:
            log.info("%s: fine pubblicità", self.name)
            if end_toast and opts.toasts and opts.toast_end:
                self._toast(MSG_AD_END)

    def _screen_off(self) -> None:
        try:
            self.tv.screen_off()
            self.we_blanked = True
        except Exception as e:  # noqa: BLE001 — come in Java: lo schermo nero è facoltativo
            log.info("%s: schermo nero non riuscito: %s", self.name, e)

    def _toast(self, msg: str) -> None:
        try:
            self.tv.toast(msg)
        except Exception as e:  # noqa: BLE001 — il messaggio non è essenziale
            log.info("%s: messaggio sulla TV non riuscito: %s", self.name, e)

    def _forget_flags(self) -> None:
        self.in_ad = self.we_muted = self.we_blanked = self.we_lowered = False
        self.saved_volume = self.lowered_to = self.blank_at = None

    # ---------- connessione e loghi ----------

    def _lost(self) -> None:
        """Errore di rete o TV spenta: lo stato della TV non è più noto."""
        self._flush_logos(force=True)
        self._disconnect()
        self._forget_flags()
        self.channel = None
        self.watch = None
        self.text_seen_at, self.text_words = None, []

    def _disconnect(self) -> None:
        if self.tv is not None:
            try:
                self.tv.close()
            except Exception:  # noqa: BLE001
                pass
            self.tv = None

    def _flush_logos(self, force: bool = False) -> None:
        w = self.watch
        if w is None or self.channel is None:
            return
        now = self.clock()
        if force or (w.dirty and now - self.last_flush >= self.t.logo_flush):
            try:
                self.logos.save(self.channel, w.logos)
                w.dirty = False
                self.last_flush = now
            except Exception as e:  # noqa: BLE001
                log.warning("%s: salvataggio loghi fallito: %s", self.name, e)

    def _set_status(self, state: str, message: str, **extra) -> None:
        st = {"state": state, "message": message, "connected": self.tv is not None,
              "in_ad": self.in_ad, "we_muted": self.we_muted, "we_blanked": self.we_blanked,
              "we_lowered": self.we_lowered, "updated": self.wall()}
        st.update(extra)
        with self._status_lock:
            if st.get("state") != self._status.get("state") or st.get("message") != self._status.get("message"):
                log.debug("%s: %s", self.name, message)
            self._status = st
