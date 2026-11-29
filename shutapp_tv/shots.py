"""Screenshot salvati a mano dalla TV, per studiare nuovi riconoscitori
(Cartoonito, Prime Video, Disney+…). In /var/lib/shutapp-tv/screenshots/.

Nel nome del file ci sono data, TV, app in primo piano, canale ed etichetta
("pubblicita" o "programma"), così si capisce cosa mostrava la TV.
"""

from __future__ import annotations

import io
import os
import re
import threading
import time
import zipfile
from typing import List, Optional

MAX_SHOTS = 300            # oltre si cancellano i più vecchi (scheda SD)
LABELS = ("pubblicita", "programma", "altro")
_SAFE = re.compile(r"[^a-z0-9.-]+")
_NAME = re.compile(r"^[A-Za-z0-9_.-]+\.(jpg|png)$")


def _slug(text: str, limit: int = 40) -> str:
    s = _SAFE.sub("-", (text or "").lower()).strip("-")
    return s[:limit] or "x"


class ShotStore:
    def __init__(self, folder: str) -> None:
        self.folder = folder
        self._lock = threading.Lock()

    def save(self, data: bytes, tv_name: str, app: str, channel: str = "",
             label: str = "altro", now: Optional[float] = None) -> str:
        if label not in LABELS:
            raise ValueError("Etichetta non valida: %s" % label)
        ext = "jpg" if data[:2] == b"\xff\xd8" else "png"
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now or time.time()))
        parts = [stamp, _slug(tv_name, 20), _slug(app or "app"), label]
        if channel:
            parts.insert(3, _slug(channel, 30))
        with self._lock:
            os.makedirs(self.folder, exist_ok=True)
            base = "_".join(parts)
            name, n = base + "." + ext, 1
            while os.path.exists(os.path.join(self.folder, name)):
                n += 1
                name = "%s-%d.%s" % (base, n, ext)
            with open(os.path.join(self.folder, name), "wb") as f:
                f.write(data)
            self._trim()
        return name

    def _trim(self) -> None:
        names = self.list()
        for old in names[MAX_SHOTS:]:
            try:
                os.remove(os.path.join(self.folder, old))
            except OSError:
                pass

    def list(self) -> List[str]:
        """Nomi dei file, dal più recente."""
        try:
            names = [n for n in os.listdir(self.folder) if _NAME.match(n)]
        except FileNotFoundError:
            return []
        return sorted(names, reverse=True)

    def path(self, name: str) -> str:
        if not _NAME.match(name) or name not in self.list():
            raise KeyError("Screenshot non trovato")
        return os.path.join(self.folder, name)

    def zip_bytes(self) -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:   # i JPEG sono già compressi
            for n in self.list():
                z.write(os.path.join(self.folder, n), "shutapp-screenshot/" + n)
        return buf.getvalue()

    def clear(self) -> int:
        names = self.list()
        for n in names:
            try:
                os.remove(os.path.join(self.folder, n))
            except OSError:
                pass
        return len(names)


def capture(connect, shots: ShotStore, tv_name: str, label: str) -> dict:
    """Collega la TV (connessione separata da quella del guardiano), legge app e
    canale, salva lo screenshot. Restituisce nome del file, app e canale."""
    tv = connect()
    try:
        app = tv.foreground_app()
        channel = ""
        if app == "com.webos.app.livetv":
            try:
                channel = tv.current_channel().key
            except Exception:  # noqa: BLE001 — il canale è solo un'informazione in più
                channel = ""
        data = tv.screenshot()
    finally:
        try:
            tv.close()
        except Exception:  # noqa: BLE001
            pass
    name = shots.save(data, tv_name, app, channel, label)
    return {"name": name, "app": app, "channel": channel}
