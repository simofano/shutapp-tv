"""Test del collegamento alla TV contro una TV finta. Avvio: python -m unittest discover -s tests"""

from __future__ import annotations

import io
import os
import sys
import time
import unittest

from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from fake_tv import FakeTv  # noqa: E402
from shutapp_tv import detectors, ssap  # noqa: E402


def jpeg_fixture(name: str) -> bytes:
    img = Image.open(os.path.join(os.path.dirname(__file__), "fixtures", name)).convert("RGB")
    out = io.BytesIO()
    img.save(out, "JPEG", quality=90)
    return out.getvalue()


class PairingTest(unittest.TestCase):

    def setUp(self):
        self.tv = FakeTv(pin="12345678", key="chiave-segreta").start()

    def tearDown(self):
        self.tv.stop()

    def test_abbinamento_con_pin(self):
        asked = []

        def pin():
            asked.append(1)
            return " 12345678 "      # spazi tolti come in Java

        key = ssap.pair("127.0.0.1", pin, port=self.tv.port)
        self.assertEqual(key, "chiave-segreta")
        self.assertEqual(asked, [1])
        self.assertEqual(self.tv.unmasked_frames, 0)   # frame del client mascherati

    def test_pin_sbagliato(self):
        with self.assertRaises(ssap.PairingError):
            ssap.pair("127.0.0.1", lambda: "00000000", port=self.tv.port)

    def test_pin_annullato(self):
        with self.assertRaises(ssap.PairingError):
            ssap.pair("127.0.0.1", lambda: None, port=self.tv.port)

    def test_connessione_con_chiave(self):
        c = ssap.SsapClient.connect("127.0.0.1", "chiave-segreta", port=self.tv.port)
        self.assertEqual(c.client_key, "chiave-segreta")
        c.close()

    def test_chiave_non_piu_valida(self):
        t = time.monotonic()
        with self.assertRaises(ssap.PairingError) as cm:
            ssap.SsapClient.connect("127.0.0.1", "chiave-vecchia", port=self.tv.port,
                                    prompt_timeout=0.5)
        self.assertIn("rifai l'abbinamento", str(cm.exception))
        self.assertLess(time.monotonic() - t, 5)

    def test_in_background_niente_pin(self):
        # Senza pin_provider non si abbina mai in background.
        with self.assertRaises(ssap.PairingError):
            ssap.SsapClient.connect("127.0.0.1", None, None, port=self.tv.port)

    def test_manifesto_firmato_rifiutato(self):
        with self.assertRaises(ssap.PairingError) as cm:
            ssap.SsapClient.connect("127.0.0.1", None, lambda: "12345678",
                                    unsigned=False, port=self.tv.port)
        self.assertIn("blacklisted", str(cm.exception))

    def test_tv_spenta(self):
        self.tv.stop()
        with self.assertRaises(ssap.TvError):
            ssap.SsapClient.connect("127.0.0.1", "chiave-segreta", port=self.tv.port)
        self.tv = FakeTv().start()   # per tearDown


class ManifestTest(unittest.TestCase):

    def test_manifesto_senza_firma(self):
        p = ssap.registration_payload(None)
        self.assertEqual(p["pairingType"], "PIN")
        self.assertTrue(p["forcePairing"])
        perms = p["manifest"]["permissions"]
        self.assertNotIn("signatures", p["manifest"])
        for needed in ("CONTROL_AUDIO", "WRITE_NOTIFICATION_TOAST", "CONTROL_POWER",
                       "READ_CURRENT_CHANNEL", "WRITE_NOTIFICATION_ALERT", "CONTROL_TV_SCREEN"):
            self.assertIn(needed, perms)
        self.assertEqual(len(perms), len(set(perms)))      # nessun doppione
        self.assertEqual(len(perms), 27 + 10)   # 27 + i 10 della parte firmata non già presenti

    def test_riconnessione(self):
        p = ssap.registration_payload("abc")
        self.assertEqual((p["pairingType"], p["forcePairing"], p["client-key"]),
                         ("PROMPT", False, "abc"))


class CommandsTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tv = FakeTv(key="k", app="netflix", image=jpeg_fixture("netflix_ad.png")).start()
        cls.lg = ssap.LgTv.connect("127.0.0.1", "k", port=cls.tv.port)

    @classmethod
    def tearDownClass(cls):
        cls.lg.close()
        cls.tv.stop()

    def test_app_in_primo_piano(self):
        self.tv.app = "netflix"
        self.assertEqual(self.lg.foreground_app(), ssap.APP_NETFLIX)

    def test_canale(self):
        self.tv.app = ssap.APP_LIVETV
        ch = self.lg.current_channel()
        self.assertEqual(ch.key, "46 Cartoonito HD")
        self.tv.app = "netflix"
        with self.assertRaises(ssap.RequestError) as cm:   # errore 500 fuori da livetv
            self.lg.current_channel()
        self.assertIn("500", str(cm.exception))

    def test_screenshot_e_riconoscitore(self):
        data = self.lg.screenshot()
        img = detectors.open_image(data)
        self.assertEqual(img.size, (960, 540))
        self.assertTrue(detectors.netflix_ad(img))    # anche dopo la compressione JPEG

    def test_muto_volume_schermo_messaggio(self):
        self.lg.set_mute(True)
        self.assertTrue(self.tv.muted)
        self.lg.set_mute(False)
        self.assertFalse(self.tv.muted)
        self.assertEqual(self.lg.get_volume(), 12)
        self.lg.set_volume(3)
        self.assertEqual(self.tv.volume, 3)
        self.lg.set_volume(12)
        self.lg.screen_off()
        self.assertTrue(self.tv.screen_off)
        self.lg.screen_on()
        self.assertFalse(self.tv.screen_off)
        self.lg.toast("🔇 shutApp: pubblicità in muto")
        self.assertEqual(self.tv.toasts[-1], "🔇 shutApp: pubblicità in muto")

    def test_ping_e_messaggi_estranei(self):
        n = len(self.tv.pongs)
        self.lg.foreground_app()
        self.lg.foreground_app()
        self.assertGreaterEqual(len(self.tv.pongs) - n, 1)
        self.assertEqual(self.tv.pongs[-1], b"ping!")

    def test_messaggi_lunghi_e_spezzati(self):
        self.assertEqual(len(self.lg.client.request("ssap://test/big", {"size": 300})["text"]), 300)
        self.assertEqual(len(self.lg.client.request("ssap://test/big", {"size": 70000})["text"]), 70000)
        self.assertEqual(len(self.lg.client.request("ssap://test/fragmented", {"size": 5000})["text"]),
                         5000)

    def test_errore_permesso(self):
        with self.assertRaises(ssap.RequestError) as cm:
            self.lg.client.request("ssap://com.webos.service.update/getCurrentSWInformation")
        self.assertIn("401", str(cm.exception))

    def test_luna(self):
        ok = self.lg.client.luna("luna://com.webos.settingsservice/setSystemSettings",
                                 {"category": "picture", "settings": {"backlight": 0}})
        self.assertTrue(ok)
        alert = self.tv.alerts[-1]
        self.assertEqual(alert["onclose"]["uri"], "luna://com.webos.settingsservice/setSystemSettings")


class LightTest(unittest.TestCase):

    def setUp(self):
        self.tv = FakeTv(key="k").start()
        self.lg = ssap.LgTv.connect("127.0.0.1", "k", port=self.tv.port)
        self.lines = []

    def tearDown(self):
        self.lg.close()
        self.tv.stop()

    def test_luminosita_abbassata_e_rimessa(self):
        from shutapp_tv.lab import light_test
        seen = []
        ok = light_test(self.lg, level=0, seconds=2, out=self.lines.append,
                        sleep=lambda s: seen.append(self.tv.picture["backlight"]))
        self.assertTrue(ok)
        self.assertIn("0", seen)                          # durante la prova era a 0
        self.assertEqual(self.tv.picture["backlight"], "80")   # poi rimessa
        self.assertTrue(any("luna" in x for x in self.lines))

    def test_con_contrasto_e_screenshot(self):
        from shutapp_tv.lab import light_test
        import tempfile
        import shutil
        from shutapp_tv.shots import ShotStore
        self.tv.image = jpeg_fixture("live_cartoonito.png")
        d = tempfile.mkdtemp()
        try:
            shots = ShotStore(d)
            ok = light_test(self.lg, level=0, seconds=2, contrast=15, shots=shots,
                            out=self.lines.append, sleep=lambda s: None)
            self.assertTrue(ok)
            self.assertEqual(self.tv.picture["backlight"], "80")
            self.assertEqual(self.tv.picture["contrast"], "85")     # rimesso
            self.assertTrue(any("NON si scuriscono" in x for x in self.lines))
            self.assertEqual(len(shots.list()), 2)
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_confronto_screenshot_scuriti(self):
        from shutapp_tv import lab
        bright = jpeg_fixture("live_cartoonito.png")
        img = Image.open(io.BytesIO(bright)).point(lambda v: v // 5)
        out = io.BytesIO()
        img.save(out, "JPEG")
        lines = []
        lab._compare(bright, out.getvalue(), None, "tv", lines.append)
        self.assertTrue(any("SCURISCONO" in x for x in lines))

    def test_tv_che_non_permette(self):
        from shutapp_tv.lab import light_test
        self.tv.luna_applies = False
        ok = light_test(self.lg, level=0, seconds=0, out=self.lines.append, sleep=lambda s: None)
        self.assertFalse(ok)
        self.assertEqual(self.tv.picture["backlight"], "80")
        self.assertIn("non ho la conferma", self.lines[-1])


class ConnectionLossTest(unittest.TestCase):

    def test_tv_si_spegne_durante_la_connessione(self):
        tv = FakeTv(key="k").start()
        try:
            lg = ssap.LgTv.connect("127.0.0.1", "k", port=tv.port)
            lg.foreground_app()
            tv.drop_connections()
            with self.assertRaises(ssap.TvError):
                lg.foreground_app()
            lg.close()
        finally:
            tv.stop()


class HttpsScreenshotTest(unittest.TestCase):

    def test_screenshot_https_autofirmato(self):
        tv = FakeTv(key="k", image=jpeg_fixture("live_cartoonito.png"), https_image=True).start()
        try:
            lg = ssap.LgTv.connect("127.0.0.1", "k", port=tv.port)
            self.assertTrue(tv.image_url.startswith("https://"))
            self.assertEqual(detectors.open_image(lg.screenshot()).size, (960, 540))
            lg.close()
        finally:
            tv.stop()


class SsdpTest(unittest.TestCase):

    def test_risposta_ssdp(self):
        data = (b"HTTP/1.1 200 OK\r\nCACHE-CONTROL: max-age=1800\r\n"
                b"LOCATION: http://192.168.1.222:1858/\r\n"
                b"ST: urn:lge-com:service:webos-second-screen:1\r\n"
                b"USN: uuid:6b0c9c4f-1a2b-4c3d-9e8f-0123456789ab::urn:lge-com:service:webos-second-screen:1\r\n"
                b"DLNADeviceName.lge.com: %5BLG%5D%20webOS%20TV%20OLED55\r\n\r\n")
        dev_uuid, name = ssap.parse_ssdp(data)
        self.assertEqual(dev_uuid, "6b0c9c4f-1a2b-4c3d-9e8f-0123456789ab")
        self.assertEqual(name, "[LG] webOS TV OLED55")

    def test_risposta_incompleta(self):
        self.assertEqual(ssap.parse_ssdp(b"HTTP/1.1 200 OK\r\n\r\n"), ("", ""))


if __name__ == "__main__":
    unittest.main()
