"""Test della pagina web e dei comandi da terminale. Avvio: python -m unittest discover -s tests"""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from fake_tv import FakeTv  # noqa: E402
from mem_tv import MemTv  # noqa: E402
from shutapp_tv import cli, service, ssap, web  # noqa: E402
from shutapp_tv.store import Store  # noqa: E402
from test_service import FAST, wait_until  # noqa: E402


class WebCase(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="shutapp-web-")
        self.store = Store(os.path.join(self.dir, "config.json"), os.path.join(self.dir, "lib"))
        self.mems = {}
        self.old_sync = service.SYNC_EVERY
        service.SYNC_EVERY = 0.05
        self.fake_tv = FakeTv(pin="12345678", key="chiave-web").start()

        def connector(tv, store):
            return self.mems.setdefault(tv["ip"], MemTv()).connect

        self.manager = service.Manager(self.store, timing=FAST, connectors={"lg": connector})
        self.manager.start()
        discover = lambda: [ssap.FoundTv("127.0.0.1", "uuid-fake", "[LG] webOS TV"),  # noqa: E731
                            ssap.FoundTv("10.0.0.5", "uuid-altra", "")]
        pair = lambda ip, ask: ssap.pair(ip, ask, port=self.fake_tv.port)  # noqa: E731
        self.app = web.App(self.manager, discover=discover, pair=pair)
        self.srv = web.make_server(self.app, 0, host="127.0.0.1")
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = "http://127.0.0.1:%d" % self.srv.server_address[1]

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.manager.stop()
        self.fake_tv.stop()
        service.SYNC_EVERY = self.old_sync
        shutil.rmtree(self.dir, ignore_errors=True)

    def get(self, path, host=None):
        req = urllib.request.Request(self.base + path)
        if host:
            req.add_header("Host", host)
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read()

    def post(self, path, body=None, header=True, host=None):
        req = urllib.request.Request(self.base + path, data=json.dumps(body or {}).encode(),
                                     headers={"Content-Type": "application/json"})
        if header:
            req.add_header("X-ShutApp", "1")
        if host:
            req.add_header("Host", host)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            raw = e.read()
            e.close()
            try:
                return e.code, json.loads(raw or b"{}")
            except ValueError:
                return e.code, {"text": raw.decode("utf-8", "replace")}


class WebTest(WebCase):

    def test_pagina_e_stato(self):
        code, html = self.get("/")
        self.assertEqual(code, 200)
        self.assertIn(b"<title>shutApp</title>", html)
        self.store.add_tv("10.0.0.1", "k", name="Salotto")
        self.manager.sync()
        code, body = self.get("/api/status")
        data = json.loads(body)
        self.assertEqual([t["name"] for t in data["tvs"]], ["Salotto"])
        self.assertIn("netflix", data["options"])

    def test_protezioni(self):
        code, _ = self.post("/api/options", {"values": {"blank": True}}, header=False)
        self.assertEqual(code, 403)                       # senza intestazione
        code, _ = self.post("/api/options", {"values": {"blank": True}}, host="sito-cattivo.com")
        self.assertEqual(code, 403)                       # DNS rebinding
        self.assertFalse(self.store.common_options().blank)
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.get("/api/status", host="sito-cattivo.com")
        cm.exception.close()
        self.assertTrue(web.host_allowed("192.168.1.10:8091"))
        self.assertTrue(web.host_allowed("rpi.local:8091"))
        self.assertFalse(web.host_allowed("rpi.example.com"))

    def test_opzioni(self):
        i = self.store.add_tv("10.0.0.1", "k")
        self.assertEqual(self.post("/api/options", {"values": {"blank": True}})[0], 200)
        self.assertTrue(self.store.common_options().blank)
        self.post("/api/options", {"tv_id": i, "own": True, "values": {"blank": False}})
        self.assertFalse(self.store.options_for(i).blank)
        self.post("/api/options", {"tv_id": i, "own": False})
        self.assertTrue(self.store.options_for(i).blank)

    def test_abbinamento_dalla_pagina(self):
        code, found = self.post("/api/discover")
        self.assertEqual([f["paired"] for f in found["tvs"]], [False, False])
        code, s = self.post("/api/pair", {"ip": "127.0.0.1", "name": "Camera", "uuid": "uuid-fake"})
        self.assertEqual(code, 200)
        sid = s["id"]
        self.assertTrue(wait_until(lambda: json.loads(self.get("/api/pair/" + sid)[1])["state"] == "waiting_pin"))
        self.post("/api/pair/pin", {"id": sid, "pin": "12345678"})
        self.assertTrue(wait_until(lambda: json.loads(self.get("/api/pair/" + sid)[1])["state"] == "done"))
        tv = self.store.get_tv("uuid-fake")
        self.assertEqual(tv["name"], "Camera")
        self.assertEqual(self.store.key(tv["id"]), "chiave-web")
        self.assertIsNotNone(self.manager.guard(tv["id"]))   # il guardiano parte subito
        self.assertTrue(self.post("/api/discover")[1]["tvs"][0]["paired"])

    def test_pin_sbagliato_e_annulla(self):
        s = self.post("/api/pair", {"ip": "127.0.0.1"})[1]
        wait_until(lambda: json.loads(self.get("/api/pair/" + s["id"])[1])["state"] == "waiting_pin")
        self.post("/api/pair/pin", {"id": s["id"], "pin": "11111111"})
        self.assertTrue(wait_until(lambda: json.loads(self.get("/api/pair/" + s["id"])[1])["state"] == "error"))
        self.assertEqual(self.store.list_tvs(), [])
        s = self.post("/api/pair", {"ip": "127.0.0.1"})[1]
        wait_until(lambda: json.loads(self.get("/api/pair/" + s["id"])[1])["state"] == "waiting_pin")
        self.post("/api/pair/cancel", {"id": s["id"]})
        self.assertTrue(wait_until(lambda: json.loads(self.get("/api/pair/" + s["id"])[1])["state"] == "error"))

    def test_ip_non_valido(self):
        code, body = self.post("/api/pair", {"ip": "localhost; rm -rf /"})
        self.assertEqual(code, 400)

    def test_rinomina_togli_loghi(self):
        i = self.store.add_tv("10.0.0.1", "k", name="Vecchio")
        self.manager.sync()
        self.assertEqual(self.post("/api/tv/rename", {"tv_id": i, "name": "Salotto"})[0], 200)
        self.assertEqual(self.store.get_tv(i)["name"], "Salotto")
        self.assertEqual(self.post("/api/tv/rename", {"tv_id": i, "name": "  "})[0], 400)
        self.assertEqual(self.post("/api/logos/forget", {"tv_id": i})[0], 200)
        self.assertEqual(self.post("/api/logos/forget", {})[0], 200)
        self.assertEqual(self.post("/api/logos/relearn", {"tv_id": i})[0], 200)
        self.assertEqual(self.post("/api/tv/remove", {"tv_id": i})[0], 200)
        self.assertEqual(self.store.list_tvs(), [])
        self.assertIsNone(self.manager.guard(i))
        self.assertEqual(self.post("/api/tv/remove", {"tv_id": i})[0], 404)

    def test_screenshot_dalla_pagina(self):
        i = self.store.add_tv("10.0.0.1", "k", name="Salotto Grande")
        self.manager.sync()
        self.mems["10.0.0.1"].app = "com.disney.disneyplus-prod"
        code, r = self.post("/api/screenshot", {"tv_id": i, "label": "pubblicita"})
        self.assertEqual(code, 200)
        self.assertEqual(r["app"], "com.disney.disneyplus-prod")
        self.assertIn("_salotto-grande_com.disney.disneyplus-prod_pubblicita.png", r["name"])
        self.mems["10.0.0.1"].app = ssap.APP_LIVETV
        code, r2 = self.post("/api/screenshot", {"tv_id": i, "label": "programma"})
        self.assertIn("46-cartoonito-hd", r2["name"])
        shots = json.loads(self.get("/api/screenshots")[1])["shots"]
        self.assertEqual(len(shots), 2)
        code, img = self.get("/screenshots/" + r["name"])
        self.assertTrue(img.startswith(b"\x89PNG"))
        code, z = self.get("/screenshots.zip")
        import zipfile
        with zipfile.ZipFile(io.BytesIO(z)) as zf:
            self.assertEqual(len(zf.namelist()), 2)
        self.assertEqual(self.post("/api/screenshot", {"tv_id": i, "label": "boh"})[0], 400)
        self.assertEqual(self.post("/api/screenshots/clear")[1], {"deleted": 2})
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.get("/screenshots/..%2Fconfig.json")
        cm.exception.close()

    def test_screenshot_tv_spenta(self):
        i = self.store.add_tv("10.0.0.1", "k")
        self.manager.sync()
        self.mems["10.0.0.1"].offline = True
        code, r = self.post("/api/screenshot", {"tv_id": i, "label": "programma"})
        self.assertEqual(code, 502)
        self.assertIn("non riuscito", r["error"])

    def test_json_rotto(self):
        req = urllib.request.Request(self.base + "/api/options", data=b"{rotto",
                                     headers={"X-ShutApp": "1"})
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(cm.exception.code, 400)
        cm.exception.close()


class CliTest(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="shutapp-cli-")
        self.env = {"SHUTAPP_CONFIG": os.path.join(self.dir, "config.json"),
                    "SHUTAPP_DATA": os.path.join(self.dir, "lib")}
        self.old = {k: os.environ.get(k) for k in self.env}
        os.environ.update(self.env)

    def tearDown(self):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.dir, ignore_errors=True)

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(list(argv))
        return code, out.getvalue()

    def test_elenco_opzioni_togli(self):
        code, out = self.run_cli("list")
        self.assertIn("Nessuna TV", out)
        i = Store().add_tv("10.0.0.1", "k", name="Salotto")
        code, out = self.run_cli("list")
        self.assertIn("Salotto", out)
        code, out = self.run_cli("options", "blank=sì", "low_volume_level=4")
        self.assertEqual(code, 0)
        self.assertTrue(Store().common_options().blank)
        self.assertEqual(Store().common_options().low_volume_level, 4)
        code, out = self.run_cli("options", "live_text=sì", "text_hold=40")
        self.assertEqual(code, 0)
        self.assertTrue(Store().common_options().live_text)
        self.assertEqual(Store().common_options().text_hold, 40)
        code, out = self.run_cli("options", "--tv", "10.0.0.1", "blank=no")
        self.assertFalse(Store().options_for(i).blank)
        code, out = self.run_cli("options", "blank=forse")
        self.assertEqual(code, 1)
        code, out = self.run_cli("options", "sconosciuta=1")
        self.assertEqual(code, 1)
        code, out = self.run_cli("forget-logos", "10.0.0.1")
        self.assertEqual(code, 0)
        code, out = self.run_cli("remove", "10.0.0.1")
        self.assertEqual(code, 0)
        self.assertEqual(Store().list_tvs(), [])
        code, out = self.run_cli("remove", "10.0.0.1")
        self.assertEqual(code, 1)

    def test_stato_senza_servizio(self):
        Store().set_common_options({})
        with open(self.env["SHUTAPP_CONFIG"], encoding="utf-8") as f:
            cfg = json.load(f)
        cfg["web_port"] = 1          # nessun servizio in ascolto
        with open(self.env["SHUTAPP_CONFIG"], "w") as f:
            json.dump(cfg, f)
        code, out = self.run_cli("status")
        self.assertEqual(code, 1)
        self.assertIn("non risponde", out)


if __name__ == "__main__":
    unittest.main()
