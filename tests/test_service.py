"""Test di store.py e service.py: più TV in parallelo. Avvio: python -m unittest discover -s tests"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from mem_tv import MemTv  # noqa: E402
from shutapp_tv import detectors, service, ssap  # noqa: E402
from shutapp_tv.guard import Timing  # noqa: E402
from shutapp_tv.store import Store  # noqa: E402

FAST = Timing(netflix=0.03, live=0.03, idle=0.03, channel_check=0.1,
              blank_delay=0.05, backoff_min=0.05, backoff_max=0.2)


def wait_until(cond, timeout: float = 10.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


class TempStoreCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="shutapp-test-")
        self.cfg = os.path.join(self.dir, "etc", "config.json")
        self.data = os.path.join(self.dir, "lib")
        self.store = Store(self.cfg, self.data)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class StoreTest(TempStoreCase):

    def test_config_vuota_ha_i_valori_predefiniti(self):
        self.assertEqual(self.store.web_port, 8091)
        self.assertEqual(self.store.list_tvs(), [])
        self.assertTrue(self.store.common_options().netflix)

    def test_aggiungi_cerca_togli(self):
        i = self.store.add_tv("192.168.1.222", "k1", uuid="u-1", name="Salotto")
        self.assertEqual(self.store.key(i), "k1")
        self.assertEqual(self.store.get_tv("192.168.1.222")["id"], i)
        self.assertEqual(self.store.get_tv("u-1")["name"], "Salotto")
        # stessa TV con IP nuovo: aggiornata, non duplicata
        j = self.store.add_tv("192.168.1.50", "k2", uuid="u-1")
        self.assertEqual(i, j)
        self.assertEqual(len(self.store.list_tvs()), 1)
        self.assertEqual(self.store.key(i), "k2")
        self.assertEqual(self.store.get_tv(i)["name"], "Salotto")
        self.store.remove_tv("192.168.1.50")
        self.assertEqual(self.store.list_tvs(), [])
        self.assertFalse(os.path.exists(self.store.tv_dir(i)))

    def test_marca_non_supportata(self):
        with self.assertRaises(ValueError):
            self.store.add_tv("1.2.3.4", "k", brand="samsung")

    def test_opzioni_comuni_e_per_tv(self):
        a = self.store.add_tv("10.0.0.1", "k")
        b = self.store.add_tv("10.0.0.2", "k")
        self.store.set_common_options({"blank": True})
        self.store.set_tv_options(b, {"blank": False, "low_volume": True})
        self.assertTrue(self.store.options_for(a).blank)
        self.assertFalse(self.store.options_for(b).blank)
        self.assertTrue(self.store.options_for(b).low_volume)
        self.store.set_tv_options(b, None)
        self.assertTrue(self.store.options_for(b).blank)

    def test_modifiche_da_un_altro_processo(self):
        other = Store(self.cfg, self.data)          # es. il comando da terminale
        other.add_tv("10.0.0.9", "k")
        self.assertTrue(self.store.reload())
        self.assertEqual(len(self.store.list_tvs()), 1)
        self.assertFalse(self.store.reload())        # niente di nuovo

    def test_parole_delle_scritte(self):
        self.assertIn("pubblicita", self.store.ad_words())
        os.makedirs(os.path.dirname(self.cfg), exist_ok=True)
        with open(self.cfg, "w", encoding="utf-8") as f:
            json.dump({"ad_words": ["acquisti", " "]}, f)
        self.store.reload(force=True)
        self.assertEqual(self.store.ad_words(), ["acquisti"])

    def test_config_rovinata(self):
        os.makedirs(os.path.dirname(self.cfg), exist_ok=True)
        with open(self.cfg, "w") as f:
            f.write("{non è json")
        s = Store(self.cfg, self.data)
        self.assertEqual(s.list_tvs(), [])
        self.assertTrue(os.path.exists(self.cfg + ".rotto"))

    def test_loghi_su_file(self):
        i = self.store.add_tv("10.0.0.1", "k")
        ls = self.store.logo_store(i)
        logo = detectors.SavedLogo(bytes([1] * 30 + [0] * (detectors.N - 30)), 10.0, 20.0)
        ls.save("46 Cartoonito HD", [logo])
        again = self.store.logo_store(i)
        self.assertEqual(again.load("46 Cartoonito HD"), [logo])
        self.assertEqual(again.summary(), {"46 Cartoonito HD": [(10.0, 20.0)]})
        again.save("46 Cartoonito HD", [])
        self.assertEqual(self.store.logo_store(i).load("46 Cartoonito HD"), [])

    def test_luce_e_contrasto_su_file(self):
        """Mentre lo schermo è scuro i valori di prima restano anche dopo un riavvio."""
        i = self.store.add_tv("10.0.0.1", "k")
        self.assertIsNone(self.store.picture_memory(i).load())
        self.store.picture_memory(i).save({"backlight": "25", "contrast": "100"})
        again = self.store.picture_memory(i)
        self.assertEqual(again.load(), {"backlight": "25", "contrast": "100"})
        again.clear()
        self.assertIsNone(self.store.picture_memory(i).load())
        again.clear()                       # già tolto: nessun errore

    def test_id_non_valido(self):
        with self.assertRaises(ValueError):
            self.store.tv_dir("../etc")


class ManagerTest(TempStoreCase):

    def setUp(self):
        super().setUp()
        self.mems = {}
        self.old_sync = service.SYNC_EVERY
        service.SYNC_EVERY = 0.05
        self.manager = None

    def tearDown(self):
        if self.manager:
            self.manager.stop()
        service.SYNC_EVERY = self.old_sync
        super().tearDown()

    def add(self, ip: str) -> str:
        self.mems[ip] = MemTv()
        return self.store.add_tv(ip, "k", name="TV " + ip)

    def start(self):
        conn = {"lg": lambda tv, store: self.mems[tv["ip"]].connect}
        self.manager = service.Manager(self.store, timing=FAST, connectors=conn)
        self.manager.start()

    def test_tre_tv_in_parallelo(self):
        for ip in ("10.0.0.1", "10.0.0.2", "10.0.0.3"):
            self.add(ip)
        self.start()
        for m in self.mems.values():
            m.netflix_ad = True
        self.assertTrue(wait_until(lambda: all(m.muted for m in self.mems.values())))
        for m in self.mems.values():
            m.netflix_ad = False
        self.assertTrue(wait_until(lambda: not any(m.muted for m in self.mems.values())))

    def test_errore_su_una_tv_non_ferma_le_altre(self):
        for ip in ("10.0.0.1", "10.0.0.2", "10.0.0.3"):
            self.add(ip)
        self.start()
        broken = self.mems["10.0.0.2"]
        broken.offline = True
        self.assertTrue(wait_until(
            lambda: any(s["status"]["state"] == "unreachable" for s in self.manager.statuses())))
        for ip in ("10.0.0.1", "10.0.0.3"):
            self.mems[ip].netflix_ad = True
        self.assertTrue(wait_until(lambda: self.mems["10.0.0.1"].muted and self.mems["10.0.0.3"].muted))
        self.assertFalse(broken.muted)
        broken.offline = False                    # la TV si riaccende
        broken.netflix_ad = True
        self.assertTrue(wait_until(lambda: broken.muted))

    def test_tv_aggiunta_e_tolta_mentre_gira(self):
        self.add("10.0.0.1")
        self.start()
        other = Store(self.cfg, self.data)        # come il comando da terminale
        self.mems["10.0.0.4"] = MemTv()
        new_id = other.add_tv("10.0.0.4", "k")
        self.assertTrue(wait_until(lambda: self.manager.guard(new_id) is not None))
        self.mems["10.0.0.4"].netflix_ad = True
        self.assertTrue(wait_until(lambda: self.mems["10.0.0.4"].muted))
        other.remove_tv(new_id)                   # tolta durante lo spot
        self.assertTrue(wait_until(lambda: self.manager.guard(new_id) is None))
        self.assertFalse(self.mems["10.0.0.4"].muted)   # ripristinata prima di fermarsi

    def test_spegnimento_ripristina_tutte(self):
        for ip in ("10.0.0.1", "10.0.0.2"):
            self.add(ip)
        self.store.set_common_options({"blank": True, "toasts": False})
        self.start()
        for m in self.mems.values():
            m.netflix_ad = True
        self.assertTrue(wait_until(lambda: all(m.screen_off for m in self.mems.values())))
        self.manager.stop()
        self.manager = None
        for m in self.mems.values():
            self.assertFalse(m.muted)
            self.assertFalse(m.screen_off)

    def test_dimentica_loghi_da_terminale(self):
        i = self.add("10.0.0.1")
        ls = self.store.logo_store(i)
        logo = detectors.SavedLogo(bytes([1] * 30 + [0] * (detectors.N - 30)), 1.0, 1.0)
        ls.save("5 Canale 5", [logo])
        self.start()
        Store(self.cfg, self.data).request_forget_logos(i)
        path = os.path.join(self.store.tv_dir(i), "logos.json")
        def empty():
            with open(path, encoding="utf-8") as f:
                return json.load(f) == {}

        self.assertTrue(wait_until(empty))

    def test_una_tv_che_non_parte_non_blocca_le_altre(self):
        self.store.add_tv("10.0.0.1", "k")       # nessuna TV finta: il collegamento fallisce subito
        ok = self.add("10.0.0.2")

        def conn(tv, store):
            return self.mems[tv["ip"]].connect   # KeyError per 10.0.0.1

        self.manager = service.Manager(self.store, timing=FAST, connectors={"lg": conn})
        with self.assertLogs("shutapp.service", "ERROR"):   # errore provocato apposta
            self.manager.start()
        self.assertIsNotNone(self.manager.guard(ok))

    def test_dimentica_loghi_a_servizio_fermo(self):
        i = self.add("10.0.0.1")
        self.store.logo_store(i).save("5 Canale 5", [
            detectors.SavedLogo(bytes([1] * 30 + [0] * (detectors.N - 30)), 1.0, 1.0)])
        self.store.request_forget_logos()
        self.start()
        self.assertEqual(self.manager.guard(i).logos.load("5 Canale 5"), [])


class RediscoverTest(TempStoreCase):

    def test_ip_cambiato_ritrovato_con_ssdp(self):
        i = self.store.add_tv("10.0.0.1", "k", uuid="uuid-salotto")
        calls = []

        def fake_connect(ip, key, **kw):
            calls.append(ip)
            if ip == "10.0.0.1":
                raise ssap.TvError("non raggiungibile")
            return "tv@" + ip

        found = [ssap.FoundTv("10.0.0.77", "uuid-altra", ""), ssap.FoundTv("10.0.0.99", "uuid-salotto", "")]
        t = [0.0]
        connect = service.lg_connector(self.store.get_tv(i), self.store,
                                       discover=lambda: found, clock=lambda: t[0])
        with mock.patch.object(ssap.LgTv, "connect", side_effect=fake_connect):
            self.assertEqual(connect(), "tv@10.0.0.99")
            self.assertEqual(self.store.get_tv(i)["ip"], "10.0.0.99")
            self.assertEqual(connect(), "tv@10.0.0.99")      # ora usa il nuovo IP
        self.assertEqual(calls, ["10.0.0.1", "10.0.0.99", "10.0.0.99"])

    def test_ricerca_al_massimo_ogni_5_minuti(self):
        i = self.store.add_tv("10.0.0.1", "k", uuid="u")
        searches = []
        t = [0.0]
        connect = service.lg_connector(self.store.get_tv(i), self.store,
                                       discover=lambda: searches.append(1) or [], clock=lambda: t[0])
        with mock.patch.object(ssap.LgTv, "connect", side_effect=ssap.TvError("spenta")):
            for _ in range(3):
                with self.assertRaises(ssap.TvError):
                    connect()
            t[0] += 301
            with self.assertRaises(ssap.TvError):
                connect()
        self.assertEqual(len(searches), 2)

    def test_senza_chiave(self):
        i = self.store.add_tv("10.0.0.1", "k")
        os.remove(os.path.join(self.store.tv_dir(i), "key.json"))
        with self.assertRaises(ssap.PairingError):
            service.lg_connector(self.store.get_tv(i), self.store)()


if __name__ == "__main__":
    unittest.main()
