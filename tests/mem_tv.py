"""TV finta in memoria (senza rete) per provare il guardiano. Solo per i test."""

from __future__ import annotations

import io
import os
import sys
import threading
from typing import Callable, List, Optional

from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shutapp_tv import ssap  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures")
_cache: dict = {}


def png(img: Image.Image) -> bytes:
    out = io.BytesIO()
    img.save(out, "PNG", compress_level=1)
    return out.getvalue()


def fixture_png(name: str) -> bytes:
    if name not in _cache:
        with open(os.path.join(FIX, name), "rb") as f:
            _cache[name] = f.read()
    return _cache[name]


NETFLIX_AD = "netflix_ad.png"
BLACK = None   # video Netflix protetto, senza pubblicità


class Clock:
    def __init__(self, t: float = 1000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, s: float) -> None:
        self.t += s


class MemTv:
    """Stato condiviso di una TV finta; `connect()` restituisce un client."""

    def __init__(self, app: str = ssap.APP_NETFLIX, volume: int = 20) -> None:
        self.app = app
        self.channel = ssap.Channel("46", "Cartoonito HD", "c46")
        self.muted = False
        self.volume = volume
        self.screen_off = False
        self.toasts: List[str] = []
        self.calls: List[str] = []
        self.netflix_ad = False
        self.frame: Optional[Callable[[], bytes]] = None   # screenshot dei canali
        self.stream_shot: Optional[str] = None             # immagine di prova per le app
        self.picture = {"backlight": "25", "brightness": "50", "contrast": "100"}
        self.picture_refused = False  # TV che non lascia cambiare l'immagine
        self.offline = False          # TV spenta / rete giù
        self.pairing_broken = False   # chiave non più valida
        self.connects = 0
        self.lock = threading.Lock()

    def connect(self) -> "MemClient":
        if self.pairing_broken:
            raise ssap.PairingError("La TV non accetta più la chiave: rifai l'abbinamento")
        if self.offline:
            raise ssap.TvError("TV non raggiungibile")
        self.connects += 1
        return MemClient(self)


class MemClient:
    brand = "lg"

    def __init__(self, tv: MemTv) -> None:
        self.tv = tv
        self.closed = False

    def _call(self, name: str) -> None:
        if self.tv.offline or self.closed:
            raise ssap.TvError("La TV non risponde")
        with self.tv.lock:
            self.tv.calls.append(name)

    def foreground_app(self) -> str:
        self._call("foreground_app")
        return self.tv.app

    def current_channel(self) -> ssap.Channel:
        self._call("current_channel")
        if self.tv.app != ssap.APP_LIVETV:
            raise ssap.RequestError("ssap://tv/getCurrentChannel: 500 Application error")
        return self.tv.channel

    def screenshot(self) -> bytes:
        self._call("screenshot")
        if self.tv.app == ssap.APP_LIVETV and self.tv.frame:
            return self.tv.frame()
        if self.tv.stream_shot:
            return fixture_png(self.tv.stream_shot)
        if self.tv.netflix_ad:
            return fixture_png(NETFLIX_AD)
        if "black" not in _cache:
            _cache["black"] = png(Image.new("RGB", (960, 540)))
        return _cache["black"]

    def set_mute(self, mute: bool) -> None:
        self._call("set_mute(%s)" % mute)
        self.tv.muted = mute

    def get_mute(self) -> Optional[bool]:
        self._call("get_mute")
        return self.tv.muted

    def get_volume(self) -> int:
        self._call("get_volume")
        return self.tv.volume

    def set_volume(self, v: int) -> None:
        self._call("set_volume(%d)" % v)
        self.tv.volume = v

    def screen_off(self) -> None:
        self._call("screen_off")
        self.tv.screen_off = True

    def screen_on(self) -> None:
        self._call("screen_on")
        self.tv.screen_off = False

    def get_picture_settings(self, keys: List[str]) -> dict:
        self._call("get_picture")
        return {k: v for k, v in self.tv.picture.items() if k in keys}

    def set_picture_settings(self, settings: dict) -> str:
        self._call("set_picture(%s)" % ",".join("%s=%s" % kv for kv in sorted(settings.items())))
        if self.tv.picture_refused:
            raise ssap.TvError("La TV non permette di cambiare l'immagine")
        self.tv.picture.update({k: str(v) for k, v in settings.items()})
        return "luna"

    def toast(self, msg: str) -> None:
        self._call("toast")
        self.tv.toasts.append(msg)

    def close(self) -> None:
        self.closed = True
