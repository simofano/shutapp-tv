"""TV LG finta per i test: WebSocket TLS con il protocollo SSAP + server degli screenshot.

Imita le risposte viste sulla TV dell'utente (vedi HANDOFF.md). Solo per i test.
"""

from __future__ import annotations

import base64
import hashlib
import http.server
import json
import os
import socket
import ssl
import struct
import threading
from typing import List, Optional

FIX = os.path.join(os.path.dirname(__file__), "fixtures")
CERT = os.path.join(FIX, "fake_tv_cert.pem")
KEY = os.path.join(FIX, "fake_tv_key.pem")
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def server_context() -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(CERT, KEY)
    return ctx


class FakeTv:
    def __init__(self, pin: str = "12345678", key: str = "chiave-finta",
                 app: str = "netflix", image: bytes = b"", https_image: bool = False,
                 send_pings: bool = True) -> None:
        self.pin, self.key, self.app = pin, key, app
        self.image = image
        self.https_image = https_image
        self.send_pings = send_pings
        # stato della TV
        self.muted = False
        self.volume = 12
        self.screen_off = False
        self.toasts: List[str] = []
        self.alerts: List[dict] = []
        self.requests: List[str] = []
        self.pongs: List[bytes] = []
        self.unmasked_frames = 0
        self.fail_uris: set = set()     # uri a cui rispondere con errore
        self.picture = {"backlight": "80", "contrast": "85", "pictureMode": "standard"}
        self.luna_applies = True        # il trucco "luna" cambia davvero le impostazioni
        self._conns: List[socket.socket] = []
        self._stop = threading.Event()
        self.lock = threading.Lock()

    # ---------- avvio ----------

    def start(self) -> "FakeTv":
        self._srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._srv.bind(("127.0.0.1", 0))
        self._srv.listen(8)
        self.port = self._srv.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

        tv = self

        class Img(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(tv.image)))
                self.end_headers()
                self.wfile.write(tv.image)

            def log_message(self, *a):
                pass

        self._http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Img)
        if self.https_image:
            self._http.socket = server_context().wrap_socket(self._http.socket, server_side=True)
        threading.Thread(target=self._http.serve_forever, daemon=True).start()
        scheme = "https" if self.https_image else "http"
        self.image_url = "%s://127.0.0.1:%d/screenshot.jpg" % (scheme, self._http.server_address[1])
        return self

    def stop(self) -> None:
        self._stop.set()
        self.drop_connections()
        try:
            self._srv.close()
        except OSError:
            pass
        self._http.shutdown()
        self._http.server_close()

    def drop_connections(self) -> None:
        """Simula la TV che si spegne: chiude tutte le connessioni."""
        with self.lock:
            conns, self._conns = self._conns, []
        for c in conns:
            try:
                c.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                c.close()
            except OSError:
                pass

    def _accept(self) -> None:
        ctx = server_context()
        while not self._stop.is_set():
            try:
                raw, _ = self._srv.accept()
            except OSError:
                return
            try:
                conn = ctx.wrap_socket(raw, server_side=True)
            except (OSError, ssl.SSLError):
                raw.close()
                continue
            with self.lock:
                self._conns.append(conn)
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    # ---------- WebSocket lato server ----------

    def _serve(self, conn: socket.socket) -> None:
        try:
            head = b""
            while not head.endswith(b"\r\n\r\n"):
                ch = conn.recv(1)
                if not ch:
                    return
                head += ch
            key = ""
            for line in head.decode("latin-1").split("\r\n"):
                if line.lower().startswith("sec-websocket-key:"):
                    key = line.split(":", 1)[1].strip()
            accept = base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest()).decode()
            conn.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                          "Connection: Upgrade\r\nSec-WebSocket-Accept: %s\r\n\r\n" % accept).encode())
            while not self._stop.is_set():
                msg = self._read_message(conn)
                if msg is None:
                    return
                self._handle(conn, json.loads(msg))
        except (OSError, ValueError, ssl.SSLError):
            return

    def _recv_exact(self, conn, n: int) -> Optional[bytes]:
        buf = b""
        while len(buf) < n:
            ch = conn.recv(n - len(buf))
            if not ch:
                return None
            buf += ch
        return buf

    def _read_message(self, conn) -> Optional[str]:
        while True:
            h = self._recv_exact(conn, 2)
            if h is None:
                return None
            op, n = h[0] & 0x0F, h[1] & 0x7F
            if not h[1] & 0x80:
                self.unmasked_frames += 1
            if n == 126:
                n = struct.unpack(">H", self._recv_exact(conn, 2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._recv_exact(conn, 8))[0]
            mask = self._recv_exact(conn, 4) if h[1] & 0x80 else b"\0\0\0\0"
            data = self._recv_exact(conn, n) if n else b""
            data = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
            if op == 0x8:
                return None
            if op == 0xA:
                self.pongs.append(data)
                continue
            return data.decode("utf-8")

    @staticmethod
    def _frame(op: int, data: bytes, fin: bool = True) -> bytes:
        n = len(data)
        head = bytes([(0x80 if fin else 0) | op])
        if n < 126:
            head += bytes([n])
        elif n < 65536:
            head += bytes([126]) + struct.pack(">H", n)
        else:
            head += bytes([127]) + struct.pack(">Q", n)
        return head + data

    def _send(self, conn, obj: dict) -> None:
        conn.sendall(self._frame(0x1, json.dumps(obj).encode("utf-8")))

    # ---------- logica SSAP ----------

    def _handle(self, conn, m: dict) -> None:
        typ, mid = m.get("type"), m.get("id")
        p = m.get("payload") or {}
        if typ == "register":
            self._register(conn, mid, p)
            return
        if typ != "request":
            return
        uri = m.get("uri", "")
        self.requests.append(uri)
        if uri == "ssap://pairing/setPin":
            if p.get("pin") == self.pin:
                self._send(conn, {"type": "response", "id": mid, "payload": {"returnValue": True}})
                self._send(conn, {"type": "registered", "id": self._reg_id,
                                  "payload": {"client-key": self.key}})
            else:
                self._send(conn, {"type": "error", "id": mid, "error": "500 PIN errato"})
            return

        if self.send_pings:
            conn.sendall(self._frame(0x9, b"ping!"))
            self._send(conn, {"type": "response", "id": "altro-id", "payload": {"x": 1}})

        if uri in self.fail_uris:
            self._send(conn, {"type": "error", "id": mid, "error": "500 Errore finto"})
            return
        try:
            out = self._answer(uri, p)
        except LookupError as e:
            self._send(conn, {"type": "error", "id": mid, "error": str(e)})
            return
        if uri == "ssap://test/fragmented":
            data = json.dumps({"type": "response", "id": mid, "payload": out}).encode()
            half = len(data) // 2
            conn.sendall(self._frame(0x1, data[:half], fin=False) + self._frame(0x0, data[half:]))
            return
        self._send(conn, {"type": "response", "id": mid, "payload": out})

    def _register(self, conn, mid: str, p: dict) -> None:
        self._reg_id = mid
        manifest = p.get("manifest", {})
        if "signatures" in manifest:
            self._send(conn, {"type": "error", "id": mid,
                              "error": "403 Error!! blacklisted certificate"})
            return
        if p.get("client-key") == self.key:
            self._send(conn, {"type": "response", "id": mid,
                              "payload": {"pairingType": "PROMPT", "returnValue": True}})
            self._send(conn, {"type": "registered", "id": mid, "payload": {"client-key": self.key}})
            return
        if p.get("pairingType") == "PIN":
            self._send(conn, {"type": "response", "id": mid,
                              "payload": {"pairingType": "PIN", "returnValue": True}})
            return
        # chiave sconosciuta: la TV chiede "Consenti?" sullo schermo e aspetta
        self._send(conn, {"type": "response", "id": mid,
                          "payload": {"pairingType": "PROMPT", "returnValue": True}})

    def _answer(self, uri: str, p: dict) -> dict:
        ok = {"returnValue": True}
        if uri == "ssap://com.webos.applicationManager/getForegroundAppInfo":
            return {"appId": self.app, "returnValue": True}
        if uri == "ssap://tv/getCurrentChannel":
            if self.app != "com.webos.app.livetv":
                raise LookupError("500 Application error")
            return {"channelNumber": "46", "channelName": "Cartoonito HD",
                    "channelId": "3_46_46_0_0_0", "returnValue": True}
        if uri == "ssap://tv/executeOneShot":
            return {"imageUri": self.image_url, "returnValue": True}
        if uri == "ssap://audio/setMute":
            self.muted = bool(p.get("mute"))
            return ok
        if uri == "ssap://audio/getVolume":
            return {"volumeStatus": {"volume": self.volume, "muteStatus": self.muted},
                    "returnValue": True}
        if uri == "ssap://audio/setVolume":
            self.volume = int(p["volume"])
            return ok
        if uri == "ssap://com.webos.service.tvpower/power/turnOffScreen":
            self.screen_off = True
            return ok
        if uri == "ssap://com.webos.service.tvpower/power/turnOnScreen":
            self.screen_off = False
            return ok
        if uri == "ssap://system.notifications/createToast":
            self.toasts.append(p.get("message", ""))
            return {"toastId": "t1", "returnValue": True}
        if uri == "ssap://settings/getSystemSettings":
            keys = p.get("keys") or []
            missing = [k for k in keys if k not in self.picture]
            if missing and len(keys) > 1:
                raise LookupError("500 Some keys are not allowed")
            return {"settings": {k: self.picture[k] for k in keys if k in self.picture},
                    "returnValue": True}
        if uri == "ssap://settings/setSystemSettings":
            raise LookupError("401 insufficient permissions")    # come molte TV recenti
        if uri == "ssap://system.notifications/createAlert":
            self.alerts.append(p)
            onclose = p.get("onclose") or {}
            if (self.luna_applies and onclose.get("uri") == "luna://com.webos.settingsservice/setSystemSettings"):
                for k, v in (onclose.get("params") or {}).get("settings", {}).items():
                    self.picture[k] = str(v)
            return {"alertId": "a1", "returnValue": True}
        if uri == "ssap://system.notifications/closeAlert":
            return ok
        if uri == "ssap://com.webos.service.update/getCurrentSWInformation":
            raise LookupError("401 insufficient permissions")
        if uri in ("ssap://test/big", "ssap://test/fragmented"):
            return {"text": "x" * int(p.get("size", 70000))}
        raise LookupError("404 no such service or method")
