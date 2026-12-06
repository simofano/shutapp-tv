"""Servizio: un guardiano per ogni TV abbinata, tutti in parallelo.

Ogni TV ha il suo thread: un errore su una TV non ferma le altre.
Il servizio rilegge config.json ogni pochi secondi, così le TV aggiunte o
tolte da terminale o dalla pagina web partono o si fermano da sole.
"""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Dict, List, Optional

from . import ssap
from .guard import Guard, Timing
from .store import Store

log = logging.getLogger("shutapp.service")

SYNC_EVERY = 3.0
REDISCOVER_EVERY = 300.0   # al massimo una ricerca SSDP ogni 5 minuti per TV

Connector = Callable[[dict, Store], Callable[[], object]]


def lg_connector(tv: dict, store: Store,
                 discover: Callable[[], List[ssap.FoundTv]] = ssap.discover,
                 clock: Callable[[], float] = time.monotonic) -> Callable[[], object]:
    """Funzione di collegamento per una TV LG, con ricerca se l'IP è cambiato."""
    tv_id = tv["id"]
    last_search = [-1e18]

    def connect():
        cur = store.get_tv(tv_id) or tv
        key = store.key(tv_id)
        if not key:
            raise ssap.PairingError("Manca la chiave: abbina la TV")
        try:
            return ssap.LgTv.connect(cur["ip"], key)
        except ssap.PairingError:
            raise
        except ssap.TvError:
            uuid = cur.get("uuid")
            if not uuid or clock() - last_search[0] < REDISCOVER_EVERY:
                raise
            last_search[0] = clock()
            for found in discover():
                if found.uuid == uuid and found.ip != cur["ip"]:
                    log.info("%s: nuovo IP %s (era %s)", tv_id, found.ip, cur["ip"])
                    store.update_tv(tv_id, ip=found.ip)
                    return ssap.LgTv.connect(found.ip, key)
            raise

    return connect


CONNECTORS: Dict[str, Connector] = {"lg": lg_connector}


class Manager:
    def __init__(self, store: Store, timing: Optional[Timing] = None,
                 connectors: Optional[Dict[str, Connector]] = None) -> None:
        self.store = store
        self.timing = timing
        self.connectors = connectors or CONNECTORS
        self.guards: Dict[str, Guard] = {}
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    # ---------- avvio e arresto ----------

    def start(self) -> None:
        self.sync()
        self._thread = threading.Thread(target=self._loop, name="manager", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop.wait(SYNC_EVERY):
            try:
                self.sync()
            except Exception:  # noqa: BLE001
                log.exception("Errore nel controllo della configurazione")

    def stop(self) -> None:
        """Ferma tutti i guardiani in parallelo: ognuno ripristina la sua TV."""
        self._stop.set()
        if self._thread:
            self._thread.join(10)
        with self._lock:
            guards = list(self.guards.values())
            self.guards.clear()
        if guards:
            with ThreadPoolExecutor(max_workers=len(guards)) as ex:
                list(ex.map(lambda gd: gd.stop(), guards))
        log.info("Servizio fermato, TV ripristinate")

    # ---------- allineamento con la configurazione ----------

    def sync(self) -> None:
        """Avvia i guardiani delle TV nuove, ferma quelli delle TV tolte."""
        self.store.reload()
        tvs = {t["id"]: t for t in self.store.list_tvs()}
        with self._lock:
            for tv_id in list(self.guards):
                if tv_id not in tvs:
                    log.info("%s: TV tolta, fermo il guardiano", tv_id)
                    self.guards.pop(tv_id).stop()
            for tv_id, tv in tvs.items():
                if tv_id not in self.guards:
                    try:
                        self._start_guard(tv)
                    except Exception:  # noqa: BLE001 — una TV non deve bloccare le altre
                        log.exception("%s: guardiano non avviato", tv_id)
            for tv_id, gd in self.guards.items():
                if self.store.take_forget_request(tv_id):
                    gd.forget_logos()

    def _start_guard(self, tv: dict) -> None:
        tv_id = tv["id"]
        make = self.connectors.get(tv.get("brand", "lg"))
        if make is None:
            log.warning("%s: marca %s non supportata", tv_id, tv.get("brand"))
            return
        logos = self.store.logo_store(tv_id)
        if self.store.take_forget_request(tv_id):
            logos.clear()
        gd = Guard(tv.get("name") or tv_id, make(tv, self.store),
                   lambda: self.store.options_for(tv_id), logos=logos, timing=self.timing,
                   words=self.store.ad_words, picture=self.store.picture_memory(tv_id))
        self.guards[tv_id] = gd
        gd.start()
        log.info("%s: guardiano avviato (%s, %s)", tv_id, tv.get("name"), tv.get("ip"))

    # ---------- per la pagina web ----------

    def guard(self, tv_id: str) -> Optional[Guard]:
        with self._lock:
            return self.guards.get(tv_id)

    def statuses(self) -> List[dict]:
        out = []
        for tv in self.store.list_tvs():
            gd = self.guard(tv["id"])
            st = gd.status() if gd else {"state": "stopped", "message": "Fermo"}
            out.append({"tv": tv, "status": st})
        return out
