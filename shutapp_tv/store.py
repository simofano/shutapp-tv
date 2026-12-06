"""Configurazione e dati per TV.

- /etc/shutapp-tv/config.json: porta web, opzioni comuni, lista delle TV
  (ognuna con marca, IP, UUID, nome ed eventuali opzioni proprie) e, se si
  vuole cambiarlo, l'elenco "ad_words" delle scritte di pubblicità.
- /var/lib/shutapp-tv/<id-tv>/: chiave di abbinamento, loghi imparati e,
  solo mentre lo schermo è scuro, luce e contrasto di prima (picture.json).

Le cartelle si possono cambiare con le variabili SHUTAPP_CONFIG e SHUTAPP_DATA
(usate nei test e per provare sul PC). Scritture atomiche (file temporaneo +
rinomina), così uno spegnimento improvviso non lascia file a metà.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import threading
from typing import List, Optional

from .adtext import DEFAULT_WORDS
from .detectors import SavedLogo
from .guard import LogoStore, Options, PictureMemory

DEFAULT_CONFIG = "/etc/shutapp-tv/config.json"
DEFAULT_DATA = "/var/lib/shutapp-tv"
DEFAULT_PORT = 8091
BRANDS = ("lg",)
FORGET_MARKER = "forget-logos.request"


def _atomic_write(path: str, text: str, private: bool = False) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    if private:
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
    os.replace(tmp, path)


def _read_json(path: str, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except ValueError:
        # File rovinato: lo mettiamo da parte e ripartiamo puliti.
        try:
            os.replace(path, path + ".rotto")
        except OSError:
            pass
        return default


class Store:
    def __init__(self, config_path: Optional[str] = None, data_dir: Optional[str] = None) -> None:
        self.config_path = config_path or os.environ.get("SHUTAPP_CONFIG", DEFAULT_CONFIG)
        self.data_dir = data_dir or os.environ.get("SHUTAPP_DATA", DEFAULT_DATA)
        self._lock = threading.RLock()
        self._cfg: dict = {}
        self._mtime: Optional[float] = None
        self.reload(force=True)

    # ---------- config ----------

    def reload(self, force: bool = False) -> bool:
        """Rilegge config.json se è cambiato (es. da un comando da terminale)."""
        with self._lock:
            try:
                m = os.path.getmtime(self.config_path)
            except OSError:
                m = None
            if not force and m == self._mtime:
                return False
            cfg = _read_json(self.config_path, {})
            if not isinstance(cfg, dict):
                cfg = {}
            cfg.setdefault("web_port", DEFAULT_PORT)
            cfg.setdefault("options", Options().to_dict())
            cfg.setdefault("tvs", [])
            self._cfg, self._mtime = cfg, m
            return True

    def _save(self) -> None:
        _atomic_write(self.config_path, json.dumps(self._cfg, indent=2, ensure_ascii=False) + "\n")
        try:
            self._mtime = os.path.getmtime(self.config_path)
        except OSError:
            self._mtime = None

    @property
    def web_port(self) -> int:
        return int(self._cfg.get("web_port", DEFAULT_PORT))

    def ad_words(self) -> List[str]:
        """Parole delle scritte di pubblicità: "ad_words" in config.json, se c'è."""
        with self._lock:
            words = self._cfg.get("ad_words")
        if isinstance(words, list):
            words = [str(w) for w in words if str(w).strip()]
            if words:
                return words
        return list(DEFAULT_WORDS)

    def common_options(self) -> Options:
        with self._lock:
            return Options.from_dict(self._cfg.get("options"))

    def options_for(self, tv_id: str) -> Options:
        with self._lock:
            tv = self._find(tv_id)
            return Options.from_dict(self._cfg.get("options"), tv.get("options") if tv else None)

    def set_common_options(self, values: dict) -> None:
        with self._lock:
            merged = Options.from_dict(self._cfg.get("options"), values)
            self._cfg["options"] = merged.to_dict()
            self._save()

    def set_tv_options(self, tv_id: str, values: Optional[dict]) -> None:
        """Opzioni proprie di una TV; None le toglie (torna a quelle comuni)."""
        with self._lock:
            tv = self._require(tv_id)
            if values is None:
                tv.pop("options", None)
            else:
                names = set(Options().to_dict())
                own = dict(tv.get("options") or {})
                own.update({k: v for k, v in values.items() if k in names})
                tv["options"] = own
            self._save()

    # ---------- TV ----------

    def list_tvs(self) -> List[dict]:
        with self._lock:
            return [dict(t) for t in self._cfg["tvs"]]

    def _find(self, ref: str) -> Optional[dict]:
        for t in self._cfg["tvs"]:
            if ref in (t.get("id"), t.get("ip"), t.get("uuid")):
                return t
        return None

    def _require(self, ref: str) -> dict:
        t = self._find(ref)
        if t is None:
            raise KeyError("TV non trovata: %s" % ref)
        return t

    def get_tv(self, ref: str) -> Optional[dict]:
        with self._lock:
            t = self._find(ref)
            return dict(t) if t else None

    def add_tv(self, ip: str, key: str, brand: str = "lg", uuid: str = "", name: str = "") -> str:
        """Aggiunge (o aggiorna, se già presente) una TV abbinata. Restituisce il suo id."""
        if brand not in BRANDS:
            raise ValueError("Marca non supportata: %s" % brand)
        with self._lock:
            t = (self._find(uuid) if uuid else None) or self._find(ip)
            if t is None:
                t = {"id": self._new_id(), "brand": brand}
                self._cfg["tvs"].append(t)
            t.update({"ip": ip, "brand": brand})
            if uuid:
                t["uuid"] = uuid
            t["name"] = name or t.get("name") or "TV %s" % ip
            self.set_key(t["id"], key)
            self._save()
            return t["id"]

    def _new_id(self) -> str:
        used = {t.get("id") for t in self._cfg["tvs"]}
        while True:
            i = "tv-" + secrets.token_hex(3)
            if i not in used:
                return i

    def update_tv(self, tv_id: str, **values) -> None:
        with self._lock:
            t = self._require(tv_id)
            for k in ("ip", "uuid", "name"):
                if k in values and values[k] is not None:
                    t[k] = values[k]
            self._save()

    def remove_tv(self, ref: str) -> str:
        with self._lock:
            t = self._require(ref)
            self._cfg["tvs"].remove(t)
            self._save()
        shutil.rmtree(self.tv_dir(t["id"]), ignore_errors=True)
        return t["id"]

    # ---------- dati per TV ----------

    def tv_dir(self, tv_id: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", tv_id):
            raise ValueError("id TV non valido")
        return os.path.join(self.data_dir, tv_id)

    def key(self, tv_id: str) -> Optional[str]:
        d = _read_json(os.path.join(self.tv_dir(tv_id), "key.json"), {})
        return d.get("client-key") if isinstance(d, dict) else None

    def set_key(self, tv_id: str, key: str) -> None:
        _atomic_write(os.path.join(self.tv_dir(tv_id), "key.json"),
                      json.dumps({"client-key": key}), private=True)

    @property
    def screenshots_dir(self) -> str:
        return os.path.join(self.data_dir, "screenshots")

    def logo_store(self, tv_id: str) -> "FileLogoStore":
        return FileLogoStore(os.path.join(self.tv_dir(tv_id), "logos.json"))

    def picture_memory(self, tv_id: str) -> "FilePictureMemory":
        return FilePictureMemory(os.path.join(self.tv_dir(tv_id), "picture.json"))

    def request_forget_logos(self, tv_id: Optional[str] = None) -> List[str]:
        """Chiede al servizio di dimenticare i loghi (di una TV o di tutte).

        Si lascia un file "richiesta": il servizio lo vede entro pochi secondi,
        oppure al prossimo avvio se è fermo.
        """
        if tv_id:
            with self._lock:
                ids = [self._require(tv_id)["id"]]
        else:
            ids = [t["id"] for t in self.list_tvs()]
        for i in ids:
            _atomic_write(os.path.join(self.tv_dir(i), FORGET_MARKER), "1")
        return ids

    def take_forget_request(self, tv_id: str) -> bool:
        p = os.path.join(self.tv_dir(tv_id), FORGET_MARKER)
        try:
            os.remove(p)
            return True
        except FileNotFoundError:
            return False


class FileLogoStore(LogoStore):
    """Loghi di una TV su file: {"46 Cartoonito HD": [logo, logo, ...], ...}."""

    def __init__(self, path: str) -> None:
        super().__init__()
        self.path = path
        self._lock = threading.Lock()
        raw = _read_json(path, {})
        if isinstance(raw, dict):
            for ch, items in raw.items():
                logos = [SavedLogo.from_dict(d) for d in items if isinstance(d, dict)]
                self.data[ch] = [lg for lg in logos if lg is not None]

    def save(self, channel: str, logos: List[SavedLogo]) -> None:
        with self._lock:
            if logos:
                self.data[channel] = list(logos)
            else:
                self.data.pop(channel, None)
            self._write()

    def clear(self) -> None:
        with self._lock:
            self.data.clear()
            self._write()

    def summary(self) -> dict:
        """Per la pagina web: canale → [(appreso, ultima volta visto), ...]."""
        with self._lock:
            return {ch: [(lg.learned, lg.last_seen) for lg in logos]
                    for ch, logos in sorted(self.data.items())}

    def _write(self) -> None:
        out = {ch: [lg.to_dict() for lg in logos] for ch, logos in self.data.items()}
        _atomic_write(self.path, json.dumps(out))


class FilePictureMemory(PictureMemory):
    """Luce e contrasto di prima dello schermo scuro, su file: {"backlight": "25", ...}.
    Il file c'è solo mentre lo schermo è scuro (o se rimetterli non è riuscito)."""

    def __init__(self, path: str) -> None:
        super().__init__()
        self.path = path
        raw = _read_json(path, None)
        if isinstance(raw, dict) and raw:
            self.data = raw

    def save(self, values: dict) -> None:
        _atomic_write(self.path, json.dumps(values))
        super().save(values)

    def clear(self) -> None:
        super().clear()
        try:
            os.remove(self.path)
        except FileNotFoundError:
            pass
