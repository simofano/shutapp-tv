"""Test del guardiano con una TV finta in memoria. Avvio: python -m unittest discover -s tests"""

from __future__ import annotations

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from mem_tv import Clock, MemTv, png  # noqa: E402
from shutapp_tv import guard as g  # noqa: E402
from shutapp_tv import ssap  # noqa: E402
from test_detectors import frame  # noqa: E402


def make(tv: MemTv, **opts):
    clock = Clock()
    options = g.Options.from_dict(opts)
    gd = g.Guard("tv1", tv.connect, lambda: options, clock=clock, wall=clock)
    return gd, clock, options


class NetflixGuardTest(unittest.TestCase):

    def test_muto_a_inizio_spot_e_ripristino(self):
        tv = MemTv()
        gd, clock, _ = make(tv)
        self.assertEqual(gd.tick(), 1.5)
        self.assertFalse(tv.muted)
        tv.netflix_ad = True
        gd.tick()
        self.assertTrue(tv.muted)
        self.assertEqual(tv.toasts, [g.MSG_AD_START])
        self.assertEqual(gd.status()["state"], "streaming_ad")
        self.assertEqual(gd.status()["service"], "Netflix")
        tv.netflix_ad = False
        gd.tick()
        self.assertFalse(tv.muted)
        self.assertEqual(tv.toasts, [g.MSG_AD_START])   # niente messaggio di fine (facoltativo)

    def test_messaggio_di_fine_e_senza_messaggi(self):
        tv = MemTv()
        gd, _, _ = make(tv, toast_end=True)
        tv.netflix_ad = True
        gd.tick()
        tv.netflix_ad = False
        gd.tick()
        self.assertEqual(tv.toasts, [g.MSG_AD_START, g.MSG_AD_END])
        tv2 = MemTv()
        gd2, _, _ = make(tv2, toasts=False)
        tv2.netflix_ad = True
        gd2.tick()
        self.assertTrue(tv2.muted)
        self.assertEqual(tv2.toasts, [])

    def test_muto_dell_utente_non_si_tocca(self):
        tv = MemTv()
        tv.muted = True                     # messo col telecomando
        gd, _, _ = make(tv)
        tv.netflix_ad = True
        gd.tick()
        tv.netflix_ad = False
        gd.tick()
        self.assertTrue(tv.muted)
        self.assertNotIn("set_mute(False)", tv.calls)

    def test_schermo_nero_dopo_il_messaggio(self):
        tv = MemTv()
        gd, clock, _ = make(tv, blank=True)
        tv.netflix_ad = True
        gd.tick()
        self.assertTrue(tv.muted)
        self.assertFalse(tv.screen_off)     # prima si legge il messaggio
        clock.advance(1.5)
        gd.tick()
        self.assertFalse(tv.screen_off)
        clock.advance(1.5)
        gd.tick()                            # 3 s dopo
        self.assertTrue(tv.screen_off)
        tv.netflix_ad = False
        gd.tick()
        self.assertFalse(tv.screen_off)
        self.assertFalse(tv.muted)
        calls = [c for c in tv.calls if c in ("screen_on", "set_mute(False)")]
        self.assertEqual(calls, ["screen_on", "set_mute(False)"])   # prima lo schermo, poi l'audio

    def test_spot_breve_niente_schermo_nero(self):
        tv = MemTv()
        gd, clock, _ = make(tv, blank=True)
        tv.netflix_ad = True
        gd.tick()
        tv.netflix_ad = False
        clock.advance(1.5)
        gd.tick()                            # spot finito prima dei 3 s
        clock.advance(3)
        gd.tick()
        self.assertNotIn("screen_off", tv.calls)

    def test_schermo_nero_subito_senza_messaggi(self):
        tv = MemTv()
        gd, _, _ = make(tv, blank=True, toasts=False)
        tv.netflix_ad = True
        gd.tick()
        self.assertTrue(tv.screen_off)


class StreamingGuardTest(unittest.TestCase):
    """Prime Video e Disney+ con gli screenshot veri della TV dell'utente."""

    def check(self, app, ad_shot, film_shot, label):
        tv = MemTv(app=app)
        gd, _, _ = make(tv)
        tv.stream_shot = film_shot
        gd.tick()
        self.assertFalse(tv.muted)
        self.assertEqual(gd.status()["state"], "streaming")
        self.assertEqual(gd.status()["service"], label)
        tv.stream_shot = ad_shot
        self.assertEqual(gd.tick(), 1.5)
        self.assertTrue(tv.muted)
        self.assertEqual(gd.status()["message"], label + ": PUBBLICITÀ")
        tv.stream_shot = film_shot
        gd.tick()
        self.assertFalse(tv.muted)

    def test_prime_video(self):
        self.check(ssap.APP_PRIME, "prime_ad.jpg", "prime_film.jpg", "Prime Video")

    def test_disney(self):
        self.check(ssap.APP_DISNEY, "disney_ad_inizio.jpg", "disney_film_comandi.jpg", "Disney+")

    def test_opzione_spenta(self):
        tv = MemTv(app=ssap.APP_PRIME)
        tv.stream_shot = "prime_ad.jpg"
        gd, _, _ = make(tv, prime=False)
        self.assertEqual(gd.tick(), 4)
        self.assertFalse(tv.muted)
        self.assertNotIn("screenshot", tv.calls)
        self.assertEqual(gd.status()["state"], "waiting")

    def test_tutto_spento(self):
        tv = MemTv()
        gd, _, _ = make(tv, netflix=False, prime=False, disney=False, live=False)
        gd.tick()
        self.assertEqual(gd.status()["state"], "disabled")


class VolumeGuardTest(unittest.TestCase):

    def test_volume_basso_e_ripristino(self):
        tv = MemTv(volume=20)
        gd, _, _ = make(tv, low_volume=True, low_volume_level=3)
        tv.netflix_ad = True
        gd.tick()
        self.assertEqual(tv.volume, 3)
        self.assertFalse(tv.muted)          # niente muto in questa modalità
        tv.netflix_ad = False
        gd.tick()
        self.assertEqual(tv.volume, 20)

    def test_volume_cambiato_dall_utente_non_si_tocca(self):
        tv = MemTv(volume=20)
        gd, _, _ = make(tv, low_volume=True, low_volume_level=3)
        tv.netflix_ad = True
        gd.tick()
        tv.volume = 10                       # col telecomando durante lo spot
        tv.netflix_ad = False
        gd.tick()
        self.assertEqual(tv.volume, 10)

    def test_volume_gia_basso(self):
        tv = MemTv(volume=2)
        gd, _, _ = make(tv, low_volume=True, low_volume_level=3)
        tv.netflix_ad = True
        gd.tick()
        tv.netflix_ad = False
        gd.tick()
        self.assertEqual(tv.volume, 2)
        self.assertFalse(any(c.startswith("set_volume") for c in tv.calls))


class ErrorGuardTest(unittest.TestCase):

    def test_attesa_crescente_e_ripresa(self):
        tv = MemTv()
        gd, _, _ = make(tv)
        tv.offline = True
        delays = [gd.tick() for _ in range(7)]
        self.assertEqual(delays, [5, 10, 20, 40, 60, 60, 60])
        self.assertEqual(gd.status()["state"], "unreachable")
        tv.offline = False
        self.assertEqual(gd.tick(), 1.5)
        tv.offline = True
        self.assertEqual(gd.tick(), 5)       # l'attesa riparte da 5 s

    def test_tv_spenta_durante_lo_spot_azzera_i_flag(self):
        tv = MemTv()
        gd, _, _ = make(tv)
        tv.netflix_ad = True
        gd.tick()
        self.assertTrue(gd.we_muted)
        tv.offline = True
        gd.tick()
        self.assertFalse(gd.we_muted)        # lo stato della TV non è più noto
        self.assertIsNone(gd.tv)
        tv.offline = False
        tv.netflix_ad = False
        gd.tick()
        self.assertNotIn("set_mute(False)", tv.calls)   # non tocca un muto che non conosce più

    def test_chiave_non_valida(self):
        tv = MemTv()
        tv.pairing_broken = True
        gd, _, _ = make(tv)
        with self.assertLogs("shutapp.guard", "WARNING"):   # messaggio atteso, non a schermo
            self.assertEqual(gd.tick(), 60)
        self.assertEqual(gd.status()["state"], "needs_pairing")

    def test_altra_app_ripristina(self):
        tv = MemTv()
        gd, _, _ = make(tv)
        tv.netflix_ad = True
        gd.tick()
        tv.app = "youtube.leanback.v4"
        self.assertEqual(gd.tick(), 4)
        self.assertFalse(tv.muted)
        self.assertEqual(gd.status()["state"], "waiting")

    def test_opzioni_spente(self):
        tv = MemTv()
        gd, _, opts = make(tv)
        tv.netflix_ad = True
        gd.tick()
        opts.netflix = opts.prime = opts.disney = opts.live = False
        self.assertEqual(gd.tick(), 4)
        self.assertFalse(tv.muted)
        self.assertIsNone(gd.tv)
        self.assertEqual(gd.status()["state"], "disabled")

    def test_netflix_disattivato_non_controlla(self):
        tv = MemTv()
        gd, _, _ = make(tv, netflix=False)
        tv.netflix_ad = True
        gd.tick()
        self.assertFalse(tv.muted)
        self.assertNotIn("screenshot", tv.calls)

    def test_ripristino_allo_spegnimento(self):
        tv = MemTv()
        gd, _, _ = make(tv, blank=True, toasts=False)
        tv.netflix_ad = True
        gd.tick()
        gd.shutdown()
        self.assertFalse(tv.muted)
        self.assertFalse(tv.screen_off)
        self.assertEqual(gd.status()["state"], "stopped")


class LiveGuardTest(unittest.TestCase):

    def setUp(self):
        self.tv = MemTv(app=ssap.APP_LIVETV)
        self.n = 0
        self.logo = "A"
        self.tv.frame = self._frame
        self.gd, self.clock, _ = make(self.tv)

    def _frame(self) -> bytes:
        self.n += 1
        return png(frame(self.n, self.logo, seed=11))

    def run_ticks(self, k: int):
        for _ in range(k):
            d = self.gd.tick()
            self.clock.advance(d)

    def test_impara_poi_muto_durante_lo_spot(self):
        self.run_ticks(15)
        st = self.gd.status()
        self.assertEqual(st["channel"], "46 Cartoonito HD")
        self.assertEqual(st["logos"], 1)
        self.assertFalse(self.tv.muted)
        self.assertEqual(len(self.gd.logos.load("46 Cartoonito HD")), 1)   # salvato subito
        self.logo = None                      # spot
        self.run_ticks(2)
        self.assertTrue(self.tv.muted)
        self.assertEqual(self.gd.status()["state"], "live_ad")
        self.logo = "A"
        self.run_ticks(1)
        self.assertFalse(self.tv.muted)

    def test_cambio_canale(self):
        self.run_ticks(15)
        self.logo = None
        self.run_ticks(2)
        self.assertTrue(self.tv.muted)
        self.tv.channel = ssap.Channel("5", "Canale 5", "c5")
        self.run_ticks(1)                     # durante lo spot il canale si controlla a ogni giro
        self.assertFalse(self.tv.muted)       # ripristino al cambio canale
        st = self.gd.status()
        self.assertEqual(st["channel"], "5 Canale 5")
        self.assertEqual(st["logos"], 0)
        self.assertEqual(st["state"], "learning")
        # tornando su Cartoonito il logo è già noto
        self.tv.channel = ssap.Channel("46", "Cartoonito HD", "c46")
        self.logo = "A"
        self.run_ticks(4)
        self.assertEqual(self.gd.status()["logos"], 1)

    def test_reimpara_canale(self):
        self.run_ticks(15)
        self.gd.relearn_channel()
        self.run_ticks(1)
        self.assertEqual(self.gd.status()["logos"], 0)
        self.assertEqual(self.gd.logos.load("46 Cartoonito HD"), [])


class ThreadGuardTest(unittest.TestCase):

    def test_thread_si_ferma_e_ripristina(self):
        tv = MemTv()
        timing = g.Timing(netflix=0.05, idle=0.05, backoff_min=0.05, backoff_max=0.1)
        opts = g.Options()
        gd = g.Guard("tv1", tv.connect, lambda: opts, timing=timing)
        tv.netflix_ad = True
        gd.start()
        deadline = time.monotonic() + 10
        while not tv.muted and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(tv.muted)
        gd.stop()
        self.assertFalse(tv.muted)


class OptionsTest(unittest.TestCase):

    def test_livelli(self):
        o = g.Options.from_dict({"blank": True, "low_volume_level": "5"}, {"blank": False, "zzz": 1})
        self.assertFalse(o.blank)
        self.assertEqual(o.low_volume_level, 5)
        self.assertTrue(o.netflix)

    def test_scritte(self):
        o = g.Options.from_dict({"live": False, "netflix": False, "prime": False, "disney": False})
        self.assertFalse(o.anything_on())
        o = g.Options.from_dict({"live": False, "netflix": False, "prime": False, "disney": False,
                                 "live_text": True, "text_hold": "30"})
        self.assertTrue(o.anything_on())
        self.assertEqual(o.text_hold, 30)

    def test_schermo_scuro(self):
        o = g.Options.from_dict({"dim": 1, "dim_level": "20", "dim_brightness": "10"})
        self.assertTrue(o.dim)
        self.assertEqual(o.dim_level, 20)
        self.assertEqual(o.dim_brightness, 10)
        self.assertEqual(g.Options().dim_level, 15)
        self.assertEqual(g.Options().dim_brightness, 25)


class DimGuardTest(unittest.TestCase):
    """Schermo scuro con il conto alla rovescia, con un lettore del tempo finto."""

    def setUp(self):
        self.tv = MemTv()
        self.secs = None        # quello che "c'è scritto" in alto a destra
        self.clock = Clock()
        self.picture = g.PictureMemory()

    def guard(self, **opts):
        opts.setdefault("dim", True)
        options = g.Options.from_dict(opts)
        return g.Guard("tv1", self.tv.connect, lambda: options, clock=self.clock, wall=self.clock,
                       read_timer=lambda img: self.secs, picture=self.picture)

    def shots(self):
        return self.tv.calls.count("screenshot")

    def start_dim(self, gd, secs=30):
        """Inizio spot con due letture che tornano: la seconda accende lo schermo scuro."""
        self.tv.netflix_ad = True
        self.secs = secs
        gd.tick()
        self.assertTrue(self.tv.muted)
        self.assertEqual(self.tv.picture["backlight"], "25")    # una lettura sola: non basta
        self.clock.advance(1.5)
        self.secs = secs - 1
        gd.tick()
        self.assertEqual(self.tv.picture["backlight"], "0")
        self.assertEqual(self.tv.picture["contrast"], "15")
        self.assertEqual(self.tv.picture["brightness"], "25")

    def test_scuro_conto_alla_rovescia_e_ripristino(self):
        gd = self.guard()
        self.start_dim(gd, 30)                    # 29 s dalle 1001,5 → fino alle 1030,5
        self.assertTrue(gd.status()["we_dimmed"])
        self.assertIn("schermo scuro per 29 s", gd.status()["message"])
        self.assertEqual(self.picture.load(), {"backlight": "25", "brightness": "50", "contrast": "100"})
        n = self.shots()
        for _ in range(13):                       # 26 s di controlli leggeri
            self.clock.advance(2)
            self.assertLessEqual(gd.tick(), 2)
        self.assertEqual(self.shots(), n)         # nessuno screenshot durante il conto
        self.assertIn("ancora 3 s", gd.status()["message"])
        self.assertTrue(self.tv.muted)
        self.clock.advance(3)
        self.assertEqual(gd.tick(), 1.5)          # luce rimessa, si aspetta prima di guardare
        self.assertEqual(self.tv.picture, {"backlight": "25", "brightness": "50", "contrast": "100"})
        self.assertIsNone(self.picture.load())
        self.assertTrue(self.tv.muted)            # il muto resta fino al controllo
        self.tv.netflix_ad = False
        gd.tick()
        self.assertFalse(self.tv.muted)
        self.assertGreater(self.shots(), n)

    def test_altro_spot_dopo_il_conto(self):
        gd = self.guard()
        self.start_dim(gd, 10)
        self.clock.advance(10)
        gd.tick()                                 # fine conto: luce rimessa
        self.assertEqual(self.tv.picture["backlight"], "25")
        self.secs = 20
        gd.tick()                                 # c'è ancora pubblicità: si rilegge
        self.assertTrue(self.tv.muted)
        self.clock.advance(1.5)
        self.secs = 19
        gd.tick()
        self.assertEqual(self.tv.picture["backlight"], "0")

    def test_letture_che_non_tornano(self):
        gd = self.guard()
        self.tv.netflix_ad = True
        self.secs = 30
        gd.tick()
        self.clock.advance(1.5)
        self.secs = 80                            # cifra letta male
        gd.tick()
        self.assertEqual(self.tv.picture["backlight"], "25")
        self.clock.advance(1.5)
        self.secs = 78                            # da qui tornano
        gd.tick()
        self.assertEqual(self.tv.picture["backlight"], "0")

    def test_tempo_non_letto_o_troppo_corto_solo_muto(self):
        for secs in (None, 3, 900):
            self.setUp()
            gd = self.guard()
            self.tv.netflix_ad = True
            self.secs = secs
            for _ in range(3):
                gd.tick()
                self.clock.advance(1.5)
            self.assertTrue(self.tv.muted, secs)
            self.assertEqual(self.tv.picture["backlight"], "25", secs)
            self.assertNotIn("get_picture", self.tv.calls)

    def test_uscita_dall_app_rimette_tutto(self):
        gd = self.guard()
        self.start_dim(gd)
        self.tv.app = "com.webos.app.home"
        self.clock.advance(2)
        gd.tick()
        self.assertEqual(self.tv.picture["backlight"], "25")
        self.assertEqual(self.tv.picture["contrast"], "100")
        self.assertFalse(self.tv.muted)

    def test_opzione_spenta_durante_il_conto(self):
        options = {"dim": True}
        gd = g.Guard("tv1", self.tv.connect, lambda: g.Options.from_dict(options), clock=self.clock,
                     wall=self.clock, read_timer=lambda img: self.secs, picture=self.picture)
        self.start_dim(gd)
        options["dim"] = False
        self.clock.advance(2)
        gd.tick()
        self.assertEqual(self.tv.picture["backlight"], "25")
        self.assertTrue(self.tv.muted)            # lo spot c'è ancora: il muto resta

    def test_luce_rimessa_dopo_un_riavvio(self):
        """Pi spento durante lo schermo scuro: i valori salvati si rimettono al collegamento."""
        self.picture.save({"backlight": "25", "contrast": "100"})
        self.tv.picture.update(backlight="0", contrast="15")
        self.tv.app = "com.webos.app.home"
        gd = self.guard()
        gd.tick()
        self.assertEqual(self.tv.picture["backlight"], "25")
        self.assertEqual(self.tv.picture["contrast"], "100")
        self.assertIsNone(self.picture.load())

    def test_originali_salvati_non_si_perdono(self):
        """Se rimettere la luce non era riuscito, al nuovo spot non si salvano i valori scuri."""
        self.picture.save({"backlight": "25", "contrast": "100"})
        self.tv.picture_refused = True
        gd = self.guard()
        gd.tick()                                 # al collegamento non riesce a rimetterli
        self.assertIsNotNone(self.picture.load())
        self.tv.picture_refused = False
        self.tv.picture.update(backlight="0", contrast="15")    # la TV è rimasta scura
        self.tv.netflix_ad = True
        self.secs = 11
        gd.tick()
        self.clock.advance(1.5)
        self.secs = 10
        gd.tick()                                 # schermo scuro: non rilegge i valori scuri
        self.assertTrue(gd.we_dimmed)
        self.assertEqual(self.picture.load(), {"backlight": "25", "contrast": "100"})
        self.clock.advance(10)
        gd.tick()
        self.assertEqual(self.tv.picture["backlight"], "25")
        self.assertEqual(self.tv.picture["contrast"], "100")
        self.assertNotIn("get_picture", self.tv.calls)

    def test_tv_che_non_lascia_scurire(self):
        self.tv.picture_refused = True
        gd = self.guard()
        self.tv.netflix_ad = True
        for s in (30, 29, 27, 26):
            self.secs = s
            gd.tick()
            self.clock.advance(1.5)
        self.assertTrue(self.tv.muted)
        self.assertEqual(len([c for c in self.tv.calls if c.startswith("set_picture")]), 1)  # un tentativo
        self.assertEqual(gd.status()["message"], "Netflix: PUBBLICITÀ")

    def test_livelli_scelti(self):
        gd = self.guard(dim_level=5, dim_brightness=10)
        self.tv.netflix_ad = True
        self.secs = 30
        gd.tick()
        self.clock.advance(1.5)
        self.secs = 29
        gd.tick()
        self.assertEqual(self.tv.picture, {"backlight": "0", "brightness": "10", "contrast": "5"})

    def test_tv_senza_luminosita(self):
        """Se la TV non dice la luminosità, si abbassano solo luce e contrasto."""
        del self.tv.picture["brightness"]
        gd = self.guard()
        self.tv.netflix_ad = True
        self.secs = 30
        gd.tick()
        self.clock.advance(1.5)
        self.secs = 29
        gd.tick()
        self.assertEqual(self.tv.picture, {"backlight": "0", "contrast": "15"})

    def test_scuro_al_posto_del_nero(self):
        gd = self.guard(blank=True, toasts=False)
        self.start_dim(gd)
        self.assertNotIn("screen_off", self.tv.calls)

    def test_spegnimento_del_servizio(self):
        gd = self.guard()
        self.start_dim(gd)
        gd.shutdown()
        self.assertEqual(self.tv.picture["backlight"], "25")
        self.assertFalse(self.tv.muted)


class TextGuardTest(unittest.TestCase):
    """Scritte "PUBBLICITÀ"/"Promo" sui canali, con un lettore di scritte finto."""

    def setUp(self):
        self.tv = MemTv(app=ssap.APP_LIVETV)
        self.n = 0
        self.tv.frame = self._frame
        self.text: list = []
        self.calls = 0
        self.words_seen = None
        self.clock = Clock()

    def _frame(self) -> bytes:
        self.n += 1
        return png(frame(self.n, "A", seed=11))

    def _read(self, img, words):
        self.calls += 1
        self.words_seen = list(words)
        if self.text is None:
            raise g.adtext.TextUnavailable("Tesseract non installato")
        return list(self.text)

    def make(self, **opts):
        options = g.Options.from_dict(opts)
        self.gd = g.Guard("tv1", self.tv.connect, lambda: options, clock=self.clock, wall=self.clock,
                          words=lambda: ["pubblicita", "promo"], read_text=self._read)

    def tick(self):
        self.clock.advance(self.gd.tick())

    def test_muto_con_la_scritta_e_tenuta(self):
        self.make(live=False, live_text=True, text_hold=25)
        self.tick()
        self.assertFalse(self.tv.muted)
        self.assertEqual(self.gd.status()["state"], "live")
        self.assertEqual(self.words_seen, ["pubblicita", "promo"])
        self.text = ["pubblicita"]
        self.tick()
        self.assertTrue(self.tv.muted)
        st = self.gd.status()
        self.assertEqual(st["state"], "live_ad")
        self.assertIn("«pubblicita»", st["message"])
        self.assertNotIn("score", st)                  # logo spento
        seen = self.clock()
        self.text = []                                  # la scritta sparisce: il muto resta
        while self.clock() - seen < 20:
            self.tick()
            self.assertTrue(self.tv.muted)
        self.text = ["promo"]                           # nuovo spot: la tenuta riparte
        self.tick()
        seen = self.clock() - 0.5                       # vista nel giro appena fatto
        self.text = []
        while self.clock() - seen < 24.5:
            self.tick()
            self.assertTrue(self.tv.muted)
        self.tick()
        self.tick()                                     # passati 25 s senza scritte
        self.assertFalse(self.tv.muted)
        self.assertEqual(self.gd.status()["state"], "live")

    def test_controlli_fitti_ma_logo_ogni_2_5_s(self):
        self.make(live=True, live_text=True)
        self.assertEqual(self.gd.tick(), 0.5)           # pausa breve con le scritte
        start = self.clock()
        while self.clock() - start < 10:
            self.tick()
        self.assertGreaterEqual(self.calls, 20)          # scritte lette a ogni giro
        self.assertLessEqual(self.gd.last_verdict.frames, 6)   # logo: circa 10 s / 2,5 s
        self.make(live=True, live_text=False)
        self.assertEqual(self.gd.tick(), 2.5)            # senza scritte, come prima

    def test_cambio_canale_toglie_il_muto(self):
        self.make(live=False, live_text=True)
        self.text = ["pubblicita"]
        self.tick()
        self.assertTrue(self.tv.muted)
        self.text = []
        self.tv.channel = ssap.Channel("5", "Canale 5", "c5")
        self.tick()
        self.assertFalse(self.tv.muted)

    def test_opzione_spenta(self):
        self.make(live=True, live_text=False)
        self.text = ["pubblicita"]
        for _ in range(3):
            self.tick()
        self.assertEqual(self.calls, 0)
        self.assertFalse(self.tv.muted)

    def test_con_il_logo(self):
        self.make(live=True, live_text=True)
        self.tick()
        st = self.gd.status()
        self.assertEqual(st["state"], "learning")
        self.assertIn("score", st)
        self.text = ["promo"]                           # la scritta vince anche mentre impara il logo
        self.tick()
        self.assertTrue(self.tv.muted)
        self.assertEqual(self.gd.status()["state"], "live_ad")

    def test_tesseract_mancante(self):
        self.make(live=False, live_text=True)
        self.text = None
        self.tick()
        st = self.gd.status()
        self.assertFalse(self.tv.muted)
        self.assertEqual(st["state"], "live")
        self.assertIn("Tesseract non installato", st["message"])
        self.assertEqual(st["text_error"], "Tesseract non installato")


if __name__ == "__main__":
    unittest.main()
