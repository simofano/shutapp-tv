"""Collegamento alle TV LG webOS: WebSocket TLS sulla porta 3001 (protocollo SSAP).

Porting di TvClient.java: abbinamento con PIN, richieste SSAP, trucco "luna",
download degli screenshot, ricerca SSDP. Solo libreria standard (Python 3.9+).
"""

from __future__ import annotations

import base64
import json
import os
import socket
import ssl
import struct
import threading
import time
import urllib.request
import uuid
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

PORT = 3001
CONNECT_TIMEOUT = 6.0
READ_TIMEOUT = 10.0

SSDP_ADDR = ("239.255.255.250", 1900)
SSDP_ST = "urn:lge-com:service:webos-second-screen:1"


class TvError(Exception):
    """TV non raggiungibile o risposta inattesa."""


class TvClosed(TvError):
    """La TV ha chiuso la connessione."""


class PairingError(TvError):
    """Abbinamento rifiutato o chiave non più valida: va rifatto a mano."""


class RequestError(TvError):
    """La TV ha risposto con un errore (es. "500 Application error")."""


class TvTimeout(TvError):
    """La TV non ha risposto in tempo."""


def tls_context() -> ssl.SSLContext:
    """TLS che accetta il certificato autofirmato della TV."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        # Raspbian/Debian alza il livello minimo: le TV usano chiavi più vecchie.
        ctx.set_ciphers("DEFAULT:@SECLEVEL=1")
    except ssl.SSLError:
        pass
    return ctx


# ----------------------------------------------------------------------
# Manifesto di registrazione: copiato tale e quale da TvClient.registrationPayload()
# ----------------------------------------------------------------------

PERMS = ["LAUNCH", "LAUNCH_WEBAPP", "APP_TO_APP", "CLOSE", "TEST_OPEN", "TEST_PROTECTED",
         "CONTROL_AUDIO", "CONTROL_DISPLAY", "CONTROL_INPUT_JOYSTICK", "CONTROL_INPUT_MEDIA_RECORDING",
         "CONTROL_INPUT_MEDIA_PLAYBACK", "CONTROL_INPUT_TV", "CONTROL_POWER", "CONTROL_TV_SCREEN",
         "READ_APP_STATUS", "READ_CURRENT_CHANNEL", "READ_INPUT_DEVICE_LIST", "READ_NETWORK_STATE",
         "READ_RUNNING_APPS", "READ_TV_CHANNEL_LIST", "WRITE_NOTIFICATION_TOAST", "READ_POWER_STATE",
         "READ_COUNTRY_INFO", "CONTROL_INPUT_TEXT", "CONTROL_MOUSE_AND_KEYBOARD", "READ_INSTALLED_APPS",
         "READ_SETTINGS"]

SIGNED_PERMS = ["TEST_SECURE", "CONTROL_INPUT_TEXT", "CONTROL_MOUSE_AND_KEYBOARD",
                "READ_INSTALLED_APPS", "READ_LGE_SDX", "READ_NOTIFICATIONS", "SEARCH", "WRITE_SETTINGS",
                "WRITE_NOTIFICATION_ALERT", "CONTROL_POWER", "READ_CURRENT_CHANNEL", "READ_RUNNING_APPS",
                "READ_UPDATE_INFO", "UPDATE_FROM_REMOTE_APP", "READ_LGE_TV_INPUT_EVENTS", "READ_TV_CURRENT_TIME"]

SIGNATURE = ("eyJhbGdvcml0aG0iOiJSU0EtU0hBMjU2Iiwia2V5SWQiOiJ0ZXN0LXNpZ25pbm"
             "ctY2VydCIsInNpZ25hdHVyZVZlcnNpb24iOjF9.hrVRgjCwXVvE2OOSpDZ58hR"
             "+59aFNwYDyjQgKk3auukd7pcegmE2CzPCa0bJ0ZsRAcKkCTJrWo5iDzNhMBWRy"
             "aMOv5zWSrthlf7G128qvIlpMT0YNY+n/FaOHE73uLrS/g7swl3/qH/BGFG2Hu4"
             "RlL48eb3lLKqTt2xKHdCs6Cd4RMfJPYnzgvI4BNrFUKsjkcu+WD4OO2A27Pq1n"
             "50cMchmcaXadJhGrOqH5YmHdOCj5NSHzJYrsW0HPlpuAx/ECMeIZYDh6RMqaFM"
             "2DXzdKX9NmmyqzJ3o/0lkk/N97gfVRLW5hA29yeAwaCViZNCP8iC9aO0q9fQoj"
             "oa7NQnAtw==")


def registration_payload(client_key: Optional[str], unsigned: bool = True) -> dict:
    """Payload di "register". Sulla TV dell'utente funziona solo unsigned=True
    (il manifesto firmato viene rifiutato con "blacklisted certificate")."""
    manifest: dict = {"appVersion": "1.1", "manifestVersion": 1}
    perms = list(PERMS)
    if unsigned:
        perms += [p for p in SIGNED_PERMS if p not in PERMS]
    else:
        manifest["signatures"] = [{"signature": SIGNATURE, "signatureVersion": 1}]
        manifest["signed"] = {
            "appId": "com.lge.test", "created": "20140509",
            "localizedAppNames": {"": "ADdio"},
            "localizedVendorNames": {"": "LG Electronics"},
            "permissions": list(SIGNED_PERMS),
            "serial": "2f930e2d2cfe083771f68e4fe7bb07",
            "vendorId": "com.lge",
        }
    manifest["permissions"] = perms
    payload = {
        "forcePairing": client_key is None,
        "pairingType": "PIN" if client_key is None else "PROMPT",
        "manifest": manifest,
    }
    if client_key is not None:
        payload["client-key"] = client_key
    return payload


# ----------------------------------------------------------------------
# Client SSAP (WebSocket RFC 6455 minimo)
# ----------------------------------------------------------------------

PinProvider = Callable[[], Optional[str]]


class SsapClient:
    """Una connessione registrata con una TV. Usare `SsapClient.connect(...)`."""

    def __init__(self, sock: ssl.SSLSocket) -> None:
        self._sock = sock
        self._lock = threading.Lock()
        self._send_lock = threading.Lock()
        self.client_key: Optional[str] = None

    # ---------- connessione + abbinamento ----------

    @classmethod
    def connect(cls, ip: str, client_key: Optional[str] = None,
                pin_provider: Optional[PinProvider] = None, unsigned: bool = True,
                port: int = PORT, prompt_timeout: float = 20.0) -> "SsapClient":
        """Si collega e si registra.

        Senza `client_key` avvia l'abbinamento: la TV mostra un PIN e
        `pin_provider()` deve restituirlo. La chiave è poi in `client.client_key`.
        """
        try:
            raw = socket.create_connection((ip, port), timeout=CONNECT_TIMEOUT)
        except OSError as e:
            raise TvError("TV %s non raggiungibile: %s" % (ip, e)) from e
        try:
            raw.settimeout(READ_TIMEOUT)
            sock = tls_context().wrap_socket(raw, server_hostname=None)
        except (OSError, ssl.SSLError) as e:
            raw.close()
            raise TvError("TLS con la TV %s fallito: %s" % (ip, e)) from e
        c = cls(sock)
        try:
            c._handshake("%s:%d" % (ip, port))
            c._register(client_key, unsigned, pin_provider, prompt_timeout)
            return c
        except BaseException:
            c.close()
            raise

    def _handshake(self, host: str) -> None:
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = ("GET / HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n" % (host, key))
        self._sendall(req.encode("ascii"))
        head = b""
        while not head.endswith(b"\r\n\r\n"):
            head += self._recv_exact(1)
            if len(head) > 8192:
                raise TvError("Handshake WebSocket: risposta troppo lunga")
        first = head.split(b"\r\n", 1)[0].decode("latin-1")
        if not first.startswith("HTTP/1.1 101"):
            raise TvError("Handshake WebSocket fallito: " + first)

    def _register(self, client_key: Optional[str], unsigned: bool,
                  pin_provider: Optional[PinProvider], prompt_timeout: float) -> None:
        reg_id = str(uuid.uuid4())
        self._send_json({"type": "register", "id": reg_id,
                         "payload": registration_payload(client_key, unsigned)})
        deadline = time.monotonic() + 15
        pin_id = None
        while time.monotonic() < deadline:
            try:
                r = self._recv_json(deadline)
            except TvTimeout:
                break
            rid = r.get("id")
            if rid != reg_id and rid != pin_id:
                continue
            typ = r.get("type")
            p = r.get("payload") or {}
            if typ == "error":
                err = str(r.get("error", ""))
                raise PairingError("Registrazione rifiutata: " + err)
            if "client-key" in p:
                self.client_key = p["client-key"]
                return
            if typ == "registered":
                self.client_key = client_key
                return
            pt = str(p.get("pairingType", "")).upper()
            if pt == "PIN" and pin_id is None:
                if pin_provider is None:
                    raise PairingError("La TV chiede il PIN: rifai l'abbinamento")
                code = pin_provider()
                if not code:
                    raise PairingError("Abbinamento annullato")
                pin_id = str(uuid.uuid4())
                self._send_json({"type": "request", "id": pin_id, "uri": "ssap://pairing/setPin",
                                 "payload": {"pin": code.strip()}})
                deadline = time.monotonic() + 20
            elif pt == "PROMPT":
                # Con chiave valida la TV conferma subito; altrimenti chiede
                # "Consenti?" sullo schermo. In background non si aspetta a lungo.
                deadline = time.monotonic() + prompt_timeout
        if client_key is not None:
            raise PairingError("La TV non accetta più la chiave: rifai l'abbinamento")
        raise PairingError("La TV non ha completato l'abbinamento")

    # ---------- richieste ----------

    def request(self, uri: str, payload: Optional[dict] = None,
                timeout: float = READ_TIMEOUT) -> dict:
        """Invia una richiesta SSAP e restituisce il payload della risposta."""
        with self._lock:
            rid = str(uuid.uuid4())
            msg: dict = {"type": "request", "id": rid, "uri": uri}
            if payload is not None:
                msg["payload"] = payload
            self._send_json(msg)
            deadline = time.monotonic() + timeout
            while True:
                r = self._recv_json(deadline)
                if r.get("id") != rid:
                    continue
                if r.get("type") == "error":
                    raise RequestError("%s: %s" % (uri, r.get("error", "errore")))
                return r.get("payload") or {}

    def luna(self, uri: str, params: dict) -> bool:
        """Chiama un servizio interno "luna://" con il trucco dell'avviso invisibile:
        solo scrittura, il risultato non torna."""
        alert = {
            "message": " ",
            "buttons": [{"label": "", "onClick": uri, "params": params}],
            "onclose": {"uri": uri, "params": params},
            "onfail": {"uri": uri, "params": params},
        }
        r = self.request("ssap://system.notifications/createAlert", alert)
        alert_id = r.get("alertId")
        if not alert_id:
            return False
        self.request("ssap://system.notifications/closeAlert", {"alertId": alert_id})
        return True

    # ---------- frame WebSocket ----------

    def _sendall(self, data: bytes) -> None:
        try:
            self._sock.sendall(data)
        except OSError as e:
            raise TvError("Invio alla TV fallito: %s" % e) from e

    def _recv_exact(self, n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            try:
                chunk = self._sock.recv(n - len(buf))
            except socket.timeout as e:
                raise TvTimeout("La TV non risponde") from e
            except OSError as e:
                raise TvError("Lettura dalla TV fallita: %s" % e) from e
            if not chunk:
                raise TvClosed("La TV ha chiuso la connessione")
            buf += chunk
        return buf

    def _send_frame(self, opcode: int, data: bytes) -> None:
        n = len(data)
        head = bytes([0x80 | opcode])
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack(">Q", n)
        mask = os.urandom(4)
        body = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
        with self._send_lock:
            self._sendall(head + mask + body)

    def _send_json(self, obj: dict) -> None:
        self._send_frame(0x1, json.dumps(obj).encode("utf-8"))

    def _recv_message(self) -> str:
        parts = []
        while True:
            b0, b1 = self._recv_exact(2)
            fin, op = b0 & 0x80, b0 & 0x0F
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._recv_exact(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._recv_exact(8))[0]
            mask = self._recv_exact(4) if b1 & 0x80 else None
            data = self._recv_exact(n) if n else b""
            if mask:
                data = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
            if op == 0x8:
                raise TvClosed("La TV ha chiuso la connessione")
            if op == 0x9:
                self._send_frame(0xA, data)   # pong
                continue
            if op == 0xA:
                continue
            parts.append(data)
            if fin:
                return b"".join(parts).decode("utf-8")

    def _recv_json(self, deadline: float) -> dict:
        left = deadline - time.monotonic()
        if left <= 0:
            raise TvTimeout("La TV non risponde")
        try:
            self._sock.settimeout(min(READ_TIMEOUT, max(0.05, left)))
        except OSError:
            pass
        try:
            obj = json.loads(self._recv_message())
        except ValueError as e:
            raise TvError("Risposta della TV non valida") from e
        return obj if isinstance(obj, dict) else {}

    def close(self) -> None:
        try:
            self._send_frame(0x8, b"")
        except Exception:
            pass
        try:
            self._sock.close()
        except Exception:
            pass


# ----------------------------------------------------------------------
# Comandi della TV LG usati dal guardiano
# ----------------------------------------------------------------------

APP_NETFLIX = "netflix"
APP_PRIME = "amazon"
APP_DISNEY = "com.disney.disneyplus-prod"
APP_LIVETV = "com.webos.app.livetv"


@dataclass
class Channel:
    number: str
    name: str
    channel_id: str

    @property
    def key(self) -> str:
        """Nome con cui si salvano i loghi (es. "46 Cartoonito HD")."""
        return ("%s %s" % (self.number, self.name)).strip()


class LgTv:
    """Comandi di alto livello su una TV LG già collegata."""

    brand = "lg"

    def __init__(self, client: SsapClient) -> None:
        self.client = client

    @classmethod
    def connect(cls, ip: str, client_key: str, **kw) -> "LgTv":
        return cls(SsapClient.connect(ip, client_key, **kw))

    def foreground_app(self) -> str:
        p = self.client.request("ssap://com.webos.applicationManager/getForegroundAppInfo")
        return str(p.get("appId", ""))

    def current_channel(self) -> Channel:
        p = self.client.request("ssap://tv/getCurrentChannel")
        return Channel(str(p.get("channelNumber", "")), str(p.get("channelName", "")),
                       str(p.get("channelId", "")))

    def screenshot(self) -> bytes:
        p = self.client.request("ssap://tv/executeOneShot")
        uri = p.get("imageUri")
        if not uri:
            raise TvError("Screenshot non disponibile")
        return download(uri)

    def set_mute(self, mute: bool) -> None:
        self.client.request("ssap://audio/setMute", {"mute": bool(mute)})

    def get_mute(self) -> Optional[bool]:
        """True/False se la TV dice se è in muto, None se non lo dice."""
        p = self.client.request("ssap://audio/getVolume")
        status = p.get("volumeStatus")
        if isinstance(status, dict) and "muteStatus" in status:
            return bool(status["muteStatus"])
        if "muted" in p:
            return bool(p["muted"])
        return None

    def get_volume(self) -> int:
        p = self.client.request("ssap://audio/getVolume")
        # webOS vecchi: {"volume": 10}; recenti: {"volumeStatus": {"volume": 10}}
        status = p.get("volumeStatus")
        if isinstance(status, dict) and "volume" in status:
            return int(status["volume"])
        if "volume" in p:
            return int(p["volume"])
        raise TvError("Volume non disponibile")

    def set_volume(self, volume: int) -> None:
        self.client.request("ssap://audio/setVolume", {"volume": int(volume)})

    def screen_off(self) -> None:
        self.client.request("ssap://com.webos.service.tvpower/power/turnOffScreen")

    def screen_on(self) -> None:
        self.client.request("ssap://com.webos.service.tvpower/power/turnOnScreen")

    # ---------- impostazioni dell'immagine (sperimentale) ----------

    def get_picture_settings(self, keys: List[str]) -> dict:
        """Legge impostazioni dell'immagine (es. "backlight"). Le chiavi che la TV
        non conosce vengono saltate; restituisce solo quelle lette."""
        out: dict = {}
        try:
            p = self.client.request("ssap://settings/getSystemSettings",
                                    {"category": "picture", "keys": list(keys)})
            out.update(p.get("settings") or {})
        except RequestError:
            pass
        for k in keys:          # alcune TV rifiutano tutta la richiesta se una chiave manca
            if k in out:
                continue
            try:
                p = self.client.request("ssap://settings/getSystemSettings",
                                        {"category": "picture", "keys": [k]})
                out.update(p.get("settings") or {})
            except RequestError:
                pass
        return out

    def set_picture_settings(self, settings: dict) -> str:
        """Cambia impostazioni dell'immagine. Prova prima il comando diretto, poi
        il trucco "luna". Restituisce il metodo usato ("ssap" o "luna")."""
        payload = {"category": "picture", "settings": settings}
        try:
            self.client.request("ssap://settings/setSystemSettings", payload)
            return "ssap"
        except RequestError:
            pass
        if self.client.luna("luna://com.webos.settingsservice/setSystemSettings", payload):
            return "luna"
        raise TvError("La TV non permette di cambiare l'immagine")

    def toast(self, message: str) -> None:
        self.client.request("ssap://system.notifications/createToast", {"message": message})

    def close(self) -> None:
        self.client.close()


def pair(ip: str, pin_provider: PinProvider, port: int = PORT) -> str:
    """Abbina una TV con il PIN che mostra sullo schermo. Restituisce la chiave."""
    c = SsapClient.connect(ip, None, pin_provider, port=port)
    try:
        if not c.client_key:
            raise PairingError("La TV non ha dato la chiave")
        return c.client_key
    finally:
        c.close()


# ----------------------------------------------------------------------
# Utilità
# ----------------------------------------------------------------------

def download(url: str, timeout: float = 15.0) -> bytes:
    """Scarica uno screenshot dalla TV (http o https autofirmato)."""
    try:
        with urllib.request.urlopen(url, timeout=timeout, context=tls_context()) as r:
            return r.read()
    except OSError as e:
        raise TvError("Download screenshot fallito: %s" % e) from e


@dataclass
class FoundTv:
    ip: str
    uuid: str
    name: str


def parse_ssdp(data: bytes) -> Tuple[str, str]:
    """Da una risposta SSDP ricava (uuid, nome). Stringhe vuote se mancano."""
    headers = {}
    for line in data.decode("utf-8", "replace").split("\r\n")[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    usn = headers.get("usn", "")
    dev_uuid = ""
    if usn.lower().startswith("uuid:"):
        dev_uuid = usn[5:].split("::", 1)[0]
    name = headers.get("dlnadevicename.lge.com", "")
    if name:
        name = urllib.request.unquote(name)
    return dev_uuid, name


def discover(wait: float = 1.5, attempts: int = 3) -> List[FoundTv]:
    """Cerca le TV LG nella rete di casa (SSDP)."""
    msg = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\n"
           "MX: 2\r\nST: %s\r\n\r\n" % SSDP_ST).encode("ascii")
    found: dict = {}
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        s.settimeout(0.5)
        for _ in range(attempts):
            s.sendto(msg, SSDP_ADDR)
            end = time.monotonic() + wait
            while time.monotonic() < end:
                try:
                    data, addr = s.recvfrom(4096)
                except socket.timeout:
                    continue
                dev_uuid, name = parse_ssdp(data)
                ip = addr[0]
                if ip not in found or (dev_uuid and not found[ip].uuid):
                    found[ip] = FoundTv(ip, dev_uuid, name)
    except OSError:
        pass
    finally:
        s.close()
    return list(found.values())
