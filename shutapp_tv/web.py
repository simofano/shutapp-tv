"""Pagina web di stato e comandi (porta 8091), solo rete di casa.

Solo libreria standard. Le richieste che cambiano qualcosa sono POST con JSON
e l'intestazione "X-ShutApp: 1": un sito esterno aperto nel browser non può
inviarle (il browser chiederebbe un permesso che qui non viene mai dato).
Si accettano solo indirizzi IP, "localhost", il nome del Pi e i nomi .local.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, Dict, List, Optional
from urllib.parse import urlparse

from . import __version__, ssap
from .service import Manager
from .shots import ShotStore, capture

log = logging.getLogger("shutapp.web")

STATIC = os.path.join(os.path.dirname(__file__), "static")
PIN_WAIT = 120.0


class PairingSession:
    """Abbinamento in corso dalla pagina web: la TV mostra il PIN, l'utente lo scrive."""

    def __init__(self, ip: str, name: str, uuid: str,
                 on_done: Callable[[str, str, str, str], str],
                 pair: Callable[..., str] = ssap.pair) -> None:
        self.id = secrets.token_hex(8)
        self.ip, self.name, self.uuid = ip, name, uuid
        self.state = "connecting"      # connecting, waiting_pin, checking, done, error
        self.error = ""
        self.tv_id = ""
        self.created = time.monotonic()
        self._pin: Optional[str] = None
        self._got_pin = threading.Event()
        self._on_done = on_done
        self._pair = pair
        threading.Thread(target=self._run, name="pair-" + ip, daemon=True).start()

    def _ask_pin(self) -> Optional[str]:
        self.state = "waiting_pin"
        if not self._got_pin.wait(PIN_WAIT):
            return None
        self.state = "checking"
        return self._pin

    def give_pin(self, pin: str) -> None:
        self._pin = pin
        self._got_pin.set()

    def cancel(self) -> None:
        self._pin = None
        self._got_pin.set()

    def _run(self) -> None:
        try:
            key = self._pair(self.ip, self._ask_pin)
            self.tv_id = self._on_done(self.ip, key, self.uuid, self.name)
            self.state = "done"
        except Exception as e:  # noqa: BLE001
            self.state, self.error = "error", str(e)
            log.info("Abbinamento %s non riuscito: %s", self.ip, e)

    def to_dict(self) -> dict:
        return {"id": self.id, "ip": self.ip, "state": self.state, "error": self.error,
                "tv_id": self.tv_id}


def find_uuid(ip: str, discover: Callable[[], List[ssap.FoundTv]] = ssap.discover) -> str:
    for f in discover():
        if f.ip == ip:
            return f.uuid
    return ""


class App:
    """Le azioni della pagina web, separate dal server HTTP per poterle provare."""

    def __init__(self, manager: Manager,
                 discover: Callable[[], List[ssap.FoundTv]] = ssap.discover,
                 pair: Callable[..., str] = ssap.pair) -> None:
        self.manager = manager
        self.store = manager.store
        self.discover = discover
        self.pair = pair
        self.sessions: Dict[str, PairingSession] = {}
        self._lock = threading.Lock()

    # ---------- lettura ----------

    def status(self) -> dict:
        tvs = []
        for item in self.manager.statuses():
            tv = item["tv"]
            gd = self.manager.guard(tv["id"])
            logos = {}
            if gd is not None and hasattr(gd.logos, "summary"):
                logos = gd.logos.summary()
            tvs.append({
                "id": tv["id"], "name": tv.get("name", ""), "ip": tv.get("ip", ""),
                "brand": tv.get("brand", "lg"), "status": item["status"],
                "options": self.store.options_for(tv["id"]).to_dict(),
                "own_options": tv.get("options"),
                "logos": [{"channel": ch, "logos": [{"learned": a, "last_seen": b} for a, b in items]}
                          for ch, items in logos.items()],
            })
        return {"version": __version__, "options": self.store.common_options().to_dict(),
                "tvs": tvs, "now": time.time()}

    # ---------- azioni ----------

    def set_options(self, values: dict, tv_id: Optional[str] = None, own: Optional[bool] = None) -> None:
        if tv_id:
            if own is False:
                self.store.set_tv_options(tv_id, None)
            else:
                self.store.set_tv_options(tv_id, values or {})
        else:
            self.store.set_common_options(values or {})

    def find_tvs(self) -> List[dict]:
        known = {t.get("uuid") for t in self.store.list_tvs()} | {t.get("ip") for t in self.store.list_tvs()}
        return [{"ip": f.ip, "uuid": f.uuid, "name": f.name,
                 "paired": f.ip in known or (bool(f.uuid) and f.uuid in known)}
                for f in self.discover()]

    def start_pairing(self, ip: str, name: str = "", uuid: str = "") -> dict:
        ipaddress.ip_address(ip)          # solo indirizzi IP veri
        with self._lock:
            for s in list(self.sessions.values()):
                if time.monotonic() - s.created > 600:
                    del self.sessions[s.id]
            s = PairingSession(ip, name, uuid, self._paired, pair=self.pair)
            self.sessions[s.id] = s
        return s.to_dict()

    def _paired(self, ip: str, key: str, uuid: str, name: str) -> str:
        if not uuid:
            uuid = find_uuid(ip, self.discover)
        tv_id = self.store.add_tv(ip, key, uuid=uuid, name=name)
        self.manager.sync()
        return tv_id

    def session(self, sid: str) -> PairingSession:
        s = self.sessions.get(sid)
        if s is None:
            raise KeyError("Abbinamento non trovato")
        return s

    def remove_tv(self, tv_id: str) -> None:
        self.store.remove_tv(tv_id)
        self.manager.sync()

    def rename_tv(self, tv_id: str, name: str) -> None:
        name = name.strip()[:60]
        if not name:
            raise ValueError("Il nome non può essere vuoto")
        self.store.update_tv(tv_id, name=name)
        gd = self.manager.guard(tv_id)
        if gd is not None:
            gd.name = name

    def forget_logos(self, tv_id: Optional[str] = None) -> None:
        ids = [tv_id] if tv_id else [t["id"] for t in self.store.list_tvs()]
        for i in ids:
            gd = self.manager.guard(i)
            if gd is not None:
                gd.forget_logos()
            else:
                self.store.request_forget_logos(i)

    def relearn_channel(self, tv_id: str) -> None:
        gd = self.manager.guard(tv_id)
        if gd is None:
            raise KeyError("TV non attiva")
        gd.relearn_channel()

    # ---------- screenshot per studiare nuovi riconoscitori ----------

    @property
    def shots(self) -> ShotStore:
        return ShotStore(self.store.screenshots_dir)

    def take_screenshot(self, tv_id: str, label: str) -> dict:
        tv = self.store.get_tv(tv_id)
        if tv is None:
            raise KeyError("TV non trovata")
        make = self.manager.connectors.get(tv.get("brand", "lg"))
        if make is None:
            raise ValueError("Marca non supportata")
        try:
            return capture(make(tv, self.store), self.shots, tv.get("name") or tv_id, label)
        except ssap.TvError as e:
            raise RuntimeError("Screenshot non riuscito: %s" % e) from e

    def list_screenshots(self) -> List[dict]:
        out = []
        for name in self.shots.list():
            try:
                size = os.path.getsize(os.path.join(self.shots.folder, name))
            except OSError:
                continue
            out.append({"name": name, "size": size})
        return out


# ----------------------------------------------------------------------
# Server HTTP
# ----------------------------------------------------------------------

def host_allowed(host_header: str) -> bool:
    """Protezione dal "DNS rebinding": solo IP, localhost, nome del Pi o *.local."""
    if not host_header:
        return False
    host = urlparse("//" + host_header).hostname or ""
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    host = host.lower().rstrip(".")
    me = socket.gethostname().lower()
    return host in ("localhost", me, me + ".local") or host.endswith(".local")


class Handler(BaseHTTPRequestHandler):
    app: App
    server_version = "shutApp"

    def log_message(self, fmt, *args):
        log.debug("%s %s", self.address_string(), fmt % args)

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def do_GET(self):  # noqa: N802
        if not host_allowed(self.headers.get("Host", "")):
            return self._send(403, b"Host non permesso", "text/plain")
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            with open(os.path.join(STATIC, "index.html"), "rb") as f:
                return self._send(200, f.read(), "text/html; charset=utf-8")
        if path == "/api/status":
            return self._json(200, self.app.status())
        if path == "/api/screenshots":
            return self._json(200, {"shots": self.app.list_screenshots()})
        if path == "/screenshots.zip":
            data = self.app.shots.zip_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Disposition",
                             'attachment; filename="shutapp-screenshot-%s.zip"' % time.strftime("%Y%m%d-%H%M"))
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if path.startswith("/screenshots/"):
            try:
                p = self.app.shots.path(path.rsplit("/", 1)[1])
            except KeyError:
                return self._send(404, b"Non trovato", "text/plain")
            with open(p, "rb") as f:
                body = f.read()
            return self._send(200, body, "image/jpeg" if p.endswith(".jpg") else "image/png")
        if path.startswith("/api/pair/"):
            try:
                return self._json(200, self.app.session(path.rsplit("/", 1)[1]).to_dict())
            except KeyError as e:
                return self._json(404, {"error": str(e.args[0])})
        self._send(404, b"Non trovato", "text/plain")

    def do_POST(self):  # noqa: N802
        if not host_allowed(self.headers.get("Host", "")):
            return self._send(403, b"Host non permesso", "text/plain")
        if self.headers.get("X-ShutApp") != "1":
            return self._json(403, {"error": "Richiesta non permessa"})
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if n > 65536:
                return self._json(413, {"error": "Richiesta troppo grande"})
            body = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("JSON non valido")
        except ValueError:
            return self._json(400, {"error": "JSON non valido"})
        path = urlparse(self.path).path
        a = self.app
        try:
            if path == "/api/options":
                a.set_options(body.get("values") or {}, body.get("tv_id"), body.get("own"))
                return self._json(200, {"ok": True})
            if path == "/api/discover":
                return self._json(200, {"tvs": a.find_tvs()})
            if path == "/api/pair":
                return self._json(200, a.start_pairing(str(body.get("ip", "")),
                                                       str(body.get("name", "")), str(body.get("uuid", ""))))
            if path == "/api/pair/pin":
                a.session(str(body.get("id", ""))).give_pin(str(body.get("pin", "")))
                return self._json(200, {"ok": True})
            if path == "/api/pair/cancel":
                a.session(str(body.get("id", ""))).cancel()
                return self._json(200, {"ok": True})
            if path == "/api/tv/remove":
                a.remove_tv(str(body.get("tv_id", "")))
                return self._json(200, {"ok": True})
            if path == "/api/tv/rename":
                a.rename_tv(str(body.get("tv_id", "")), str(body.get("name", "")))
                return self._json(200, {"ok": True})
            if path == "/api/logos/forget":
                a.forget_logos(body.get("tv_id") or None)
                return self._json(200, {"ok": True})
            if path == "/api/logos/relearn":
                a.relearn_channel(str(body.get("tv_id", "")))
                return self._json(200, {"ok": True})
            if path == "/api/screenshot":
                return self._json(200, a.take_screenshot(str(body.get("tv_id", "")),
                                                         str(body.get("label", "altro"))))
            if path == "/api/screenshots/clear":
                return self._json(200, {"deleted": a.shots.clear()})
        except KeyError as e:
            return self._json(404, {"error": str(e.args[0]) if e.args else "Non trovato"})
        except ValueError as e:
            return self._json(400, {"error": str(e)})
        except RuntimeError as e:
            return self._json(502, {"error": str(e)})
        except Exception as e:  # noqa: BLE001
            log.exception("Errore nella richiesta %s", path)
            return self._json(500, {"error": str(e)})
        self._json(404, {"error": "Non trovato"})


def make_server(app: App, port: int, host: str = "0.0.0.0") -> ThreadingHTTPServer:
    handler = type("BoundHandler", (Handler,), {"app": app})
    srv = ThreadingHTTPServer((host, port), handler)
    srv.daemon_threads = True
    return srv
