"""Test dei riconoscitori. Avvio: python -m unittest discover -s tests -v"""

from __future__ import annotations

import os
import random
import sys
import time
import unittest

from PIL import Image, ImageDraw

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shutapp_tv import detectors as d  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def fixture(name: str) -> Image.Image:
    return Image.open(os.path.join(FIX, name)).convert("RGB")


# ---------- fotogrammi sintetici 960×540 ----------

def draw_logo_a(dr: ImageDraw.ImageDraw) -> None:
    """Logo "normale": riquadro con due barre, in alto a destra."""
    dr.rectangle((790, 24, 900, 84), outline=(240, 240, 240), width=4)
    dr.rectangle((810, 40, 830, 70), fill=(240, 240, 240))
    dr.rectangle((850, 40, 880, 50), fill=(240, 240, 240))


def draw_logo_b(dr: ImageDraw.ImageDraw) -> None:
    """Logo "natalizio": forma diversa, più a sinistra nello stesso angolo."""
    dr.ellipse((720, 20, 780, 80), outline=(250, 250, 250), width=5)
    dr.polygon([(740, 30), (760, 30), (750, 70)], fill=(250, 250, 250))


def draw_logo_c(dr: ImageDraw.ImageDraw) -> None:
    """Un terzo logo, nell'angolo sinistro."""
    dr.rectangle((30, 20, 150, 80), outline=(230, 230, 230), width=4)
    dr.line((40, 30, 140, 70), fill=(230, 230, 230), width=5)


def draw_logo_d(dr: ImageDraw.ImageDraw) -> None:
    """Un quarto logo, nell'angolo sinistro ma in un'altra posizione."""
    dr.ellipse((120, 25, 230, 85), outline=(235, 235, 235), width=5)


def draw_scoreboard(dr: ImageDraw.ImageDraw) -> None:
    """Riquadro del tempo di una partita (squadre, risultato), in alto a sinistra."""
    dr.rectangle((20, 18, 230, 60), outline=(245, 245, 245), width=3)
    for x in (32, 70, 120, 160, 200):
        dr.rectangle((x, 30, x + 18, 48), fill=(245, 245, 245))


LOGOS = {"A": draw_logo_a, "B": draw_logo_b, "C": draw_logo_c, "D": draw_logo_d,
         "S": draw_scoreboard}


def frame(n: int, logo: str | None = None, seed: int = 0) -> Image.Image:
    """Scena che cambia a ogni fotogramma (sfondo, macchie mobili) + logo fisso."""
    rnd = random.Random(seed * 1000 + n)
    shade = (30 if n % 2 else 190) + (n * 13) % 40   # la scena cambia a ogni fotogramma
    img = Image.new("RGB", (960, 540), (shade, (shade * 3) % 200, 255 - shade))
    dr = ImageDraw.Draw(img)
    for _ in range(6):  # macchie in posizioni casuali, anche negli angoli
        x, y = rnd.randrange(0, 900), rnd.randrange(0, 500)
        c = tuple(rnd.randrange(0, 256) for _ in range(3))
        dr.rectangle((x, y, x + rnd.randrange(20, 120), y + rnd.randrange(20, 90)), fill=c)
    for name in logo or "":      # es. "AS" = logo A + riquadro del tempo
        LOGOS[name](dr)
    return img


def features(n: int, logo: str | None = None, seed: int = 0):
    return d.frame_features(frame(n, logo, seed))


def learned_mask(logo: str) -> bytes:
    lr = d.LogoLearner()
    for n in range(15):
        lr.add(*features(n, logo))
    m = lr.mask()
    assert m is not None
    return m


class NetflixTest(unittest.TestCase):

    def test_pubblicita_riconosciuta(self):
        s = d.netflix_stats(fixture("netflix_ad.png"))
        self.assertTrue(s.is_ad)
        # Gli stessi numeri misurati dall'app Java.
        self.assertEqual((s.orange, s.white, s.box_w, s.box_h), (116, 232, 4, 30))

    def test_canale_tv_non_e_netflix(self):
        s = d.netflix_stats(fixture("live_cartoonito.png"))
        self.assertFalse(s.is_ad)
        self.assertEqual(s.orange, 0)

    def test_video_nero_non_e_pubblicita(self):
        self.assertFalse(d.netflix_ad(Image.new("RGB", (960, 540))))

    def test_altra_risoluzione(self):
        img = fixture("netflix_ad.png").resize((1920, 1080), Image.NEAREST)
        self.assertTrue(d.netflix_ad(img))


class StreamingTest(unittest.TestCase):
    """Screenshot veri della TV dell'utente (28/11/2026)."""

    CASES = {
        # file: (netflix, prime, disney)
        "netflix_ad.png": (True, False, False),
        "netflix_film.jpg": (False, False, False),
        "prime_ad.jpg": (False, True, False),
        "prime_ad_comandi.jpg": (False, True, False),
        "prime_film.jpg": (False, False, False),
        "disney_ad_inizio.jpg": (False, False, True),
        "disney_ad_fine.jpg": (False, False, True),
        "disney_film.jpg": (False, False, False),
        "disney_film_comandi.jpg": (False, False, False),
        "live_cartoonito.png": (False, False, False),
    }

    def test_ogni_app_solo_il_suo_segno(self):
        for name, want in self.CASES.items():
            img = fixture(name)
            got = (d.netflix_ad(img), d.prime_ad(img), d.disney_ad(img))
            self.assertEqual(got, want, name)

    def test_altra_risoluzione(self):
        for name in ("prime_ad.jpg", "disney_ad_fine.jpg"):
            img = fixture(name).resize((1920, 1080), Image.NEAREST)
            self.assertTrue(d.prime_ad(img) or d.disney_ad(img), name)

    def test_scritta_bianca_senza_barretta_non_e_disney(self):
        img = Image.new("RGB", (960, 540))
        ImageDraw.Draw(img).rectangle((820, 38, 905, 50), fill=(240, 240, 240))
        self.assertFalse(d.disney_ad(img))

    def test_angolo_chiaro_qualsiasi_non_e_prime(self):
        img = Image.new("RGB", (960, 540), (60, 62, 66))     # grigio uniforme ovunque
        ImageDraw.Draw(img).text((860, 45), "Ad", fill=(200, 180, 90))
        self.assertFalse(d.prime_ad(img))


class LogoTest(unittest.TestCase):

    def test_cartoonito_logo_solo_a_destra(self):
        e, _ = d.frame_features(fixture("live_cartoonito.png"))
        self.assertEqual(d.edge_count(e, 0), 0)
        self.assertGreater(d.edge_count(e, 1), 300)   # Java: 352

    def test_maschera_si_forma_e_punteggio(self):
        m = learned_mask("A")
        with_logo, _ = features(100, "A", seed=7)
        without, _ = features(100, None, seed=7)
        self.assertGreaterEqual(d.logo_score(m, with_logo), d.PRESENT)
        self.assertLess(d.logo_score(m, without), d.ABSENT)

    def test_senza_logo_nessuna_maschera(self):
        lr = d.LogoLearner()
        for n in range(15):
            lr.add(*features(n))
        self.assertTrue(lr.enough_data())
        self.assertIsNone(lr.mask())

    def test_scena_ferma_non_basta(self):
        lr = d.LogoLearner()
        f = features(3, "A")
        for _ in range(20):
            lr.add(*f)
        self.assertFalse(lr.enough_data())   # varietà 0

    def test_codifica_maschera(self):
        m = learned_mask("A")
        s = d.encode_mask(m)
        self.assertEqual(d.decode_mask(s), m)
        self.assertEqual(len(s), 2168)        # 13000 bit = 1625 byte, come in Java
        self.assertIsNone(d.decode_mask("abc"))
        self.assertIsNone(d.decode_mask(None))


class ChannelWatchTest(unittest.TestCase):
    """Regole dei loghi decise il 28/11/2026. Un fotogramma ogni 2,5 s."""

    def run_frames(self, w: d.ChannelWatch, logos, t0: float = 0.0, seed: int = 1):
        """Passa una sequenza di fotogrammi; restituisce i verdetti."""
        out = []
        t = t0
        for n, logo in enumerate(logos):
            out.append(w.step(*features(n, logo, seed), now=t))
            t += 2.5
        return out, t

    def saved(self, *names, t=0.0):
        return [d.SavedLogo(learned_mask(n), t, t) for n in names]

    def test_canale_nuovo_niente_muto_finche_non_impara(self):
        w = d.ChannelWatch([], now=0)
        v, t = self.run_frames(w, ["A"] * 15)
        self.assertFalse(any(x.ad for x in v))
        self.assertEqual(v[-1].event, "learned")
        self.assertTrue(v[-1].save_now)
        self.assertEqual(len(w.logos), 1)
        # Spot: 2 controlli senza logo → muto; logo di nuovo → fine muto.
        v, t = self.run_frames(w, [None, None, None, "A"], t, seed=2)
        self.assertEqual([x.ad for x in v], [False, True, True, False])

    def test_logo_salvato_usato_subito_e_confermato(self):
        w = d.ChannelWatch(self.saved("A"), now=0)
        # Fotogramma 0: sfondo chiaro, logo bianco poco visibile (punteggio 34):
        # zona di mezzo, non si decide niente. Dal fotogramma 1 il logo si vede.
        v, t = self.run_frames(w, ["A", "A", None, None])
        self.assertFalse(v[0].armed)
        self.assertTrue(v[1].armed)
        self.assertTrue(v[3].ad)               # muto già durante il riapprendimento
        w2 = d.ChannelWatch(self.saved("A"), now=0)
        v, _ = self.run_frames(w2, ["A"] * 15)
        self.assertEqual(v[-1].event, "confirmed")
        self.assertFalse(v[-1].learning)
        self.assertEqual(len(w2.logos), 1)     # nessun logo nuovo

    def test_logo_natalizio_si_aggiunge_senza_muto_sbagliato(self):
        w = d.ChannelWatch(self.saved("A"), now=0)
        v, t = self.run_frames(w, ["B"] * 15)
        self.assertFalse(any(x.ad for x in v))  # non armato: niente muto sbagliato
        self.assertEqual(v[-1].event, "learned")
        self.assertEqual(len(w.logos), 2)       # A resta, B si aggiunge
        v, t = self.run_frames(w, [None, None, "B", "A"], t, seed=3)
        self.assertEqual([x.ad for x in v], [False, True, False, False])

    def test_cambio_canale_durante_gli_spot(self):
        w = d.ChannelWatch(self.saved("A"), now=0)
        v, t = self.run_frames(w, [None] * 10 + ["A", None, None])
        self.assertFalse(any(x.ad for x in v[:10]))   # si sente lo spot
        self.assertTrue(v[10].armed)
        self.assertTrue(v[12].ad)

    def test_massimo_tre_loghi_via_il_meno_recente(self):
        logos = self.saved("A", "B", "C")
        logos[0].last_seen = 300   # A visto di recente
        logos[1].last_seen = 100   # B visto da più tempo
        logos[2].last_seen = 200
        w = d.ChannelWatch(logos, now=400)
        v, _ = self.run_frames(w, ["D"] * 15, 400)
        self.assertEqual(v[-1].event, "learned")
        self.assertEqual(len(w.logos), 3)
        seen = sorted(lg.last_seen for lg in w.logos)
        self.assertNotIn(100, seen)        # B è uscito
        self.assertIn(300, seen)

    def test_punteggio_migliore_tra_i_loghi(self):
        w = d.ChannelWatch(self.saved("A", "B"), now=0)
        v, _ = self.run_frames(w, ["B", None, None, "B"])
        self.assertGreaterEqual(v[0].score, d.PRESENT)
        self.assertEqual([x.ad for x in v], [False, False, True, False])

    def test_spot_troppo_lungo_toglie_il_muto(self):
        w = d.ChannelWatch(self.saved("A"), now=0)
        self.run_frames(w, ["A"] * 15)        # confermato
        t = 100.0
        verdicts = []
        while t < 100 + d.MAX_AD_S + 10:
            verdicts.append(w.step(*features(int(t), None, 4), now=t))
            t += 2.5
        self.assertTrue(any(x.ad for x in verdicts))
        last = verdicts[-1]
        self.assertFalse(last.ad)
        self.assertFalse(last.armed)
        self.assertTrue(last.learning)
        self.assertIn("timeout", [x.event for x in verdicts])
        self.assertEqual(len(w.logos), 1)     # il logo vecchio resta

    def test_riapprendimento_si_ferma_dopo_tre_minuti(self):
        w = d.ChannelWatch(self.saved("A"), now=0)
        # Scena senza logo stabile: la maschera non si forma mai.
        v, _ = self.run_frames(w, [None] * 80)
        events = [x.event for x in v]
        self.assertIn("gave_up", events)
        self.assertFalse(v[-1].learning)
        self.assertEqual(len(w.logos), 1)

    def test_riquadro_del_tempo_sparisce_il_muto_si_toglie(self):
        """Logo a destra + riquadro della partita a sinistra imparati insieme."""
        mask = learned_mask("AS")
        only_logo, _ = features(50, "A", seed=3)
        # Il problema: su tutta la maschera il punteggio resta nella zona di mezzo.
        self.assertTrue(d.ABSENT <= d.logo_score(mask, only_logo) < d.PRESENT)
        # Con il punteggio per angolo il logo basta.
        self.assertGreaterEqual(d.corner_score(mask, only_logo), d.PRESENT)
        none, _ = features(50, None, seed=3)
        self.assertLess(d.corner_score(mask, none), d.ABSENT)

        w = d.ChannelWatch([d.SavedLogo(mask, 0, 0)], now=0)
        v, _ = self.run_frames(w, ["AS", "AS", None, None, "A", None, None, "A"])
        self.assertEqual([x.ad for x in v], [False, False, False, True, False, False, True, False])

    def test_angolo_con_pochi_pixel_non_conta(self):
        h = d.N // 2
        mask = bytearray(d.N)
        for i in range(10):              # 10 pixel a sinistra: troppo pochi
            mask[i] = 1
        for i in range(h, h + 100):      # 100 a destra
            mask[i] = 1
        edges = bytearray(d.N)
        for i in range(10):              # a sinistra tutti presenti (sarebbe 100%)
            edges[i] = 1
        self.assertEqual(d.corner_score(bytes(mask), bytes(edges)), 0)
        small = bytearray(d.N)
        for i in (0, 1, h, h + 1):       # nessun angolo valido: tutta la maschera
            small[i] = 1
        self.assertEqual(d.corner_score(bytes(small), bytes(small)), 100)

    def test_salvataggio_loghi(self):
        lg = self.saved("A", t=5)[0]
        back = d.SavedLogo.from_dict(lg.to_dict())
        self.assertEqual(back, lg)
        self.assertIsNone(d.SavedLogo.from_dict({"mask": "rotto"}))


class SpeedTest(unittest.TestCase):

    def test_tempi(self):
        img = fixture("live_cartoonito.png")
        t = time.perf_counter()
        for _ in range(5):
            d.netflix_ad(img)
            d.frame_features(img)
        ms = (time.perf_counter() - t) * 1000 / 5
        print("\n  analisi di uno screenshot (Netflix + canali): %.1f ms su questo computer" % ms)
        # Raspberry Pi 3: circa 225 ms. Con 2 TV sui canali (uno screenshot ogni
        # 2,5 s) è circa il 18% di un solo processore: ben sotto il limite del 30%.
        self.assertLess(ms, 500)


if __name__ == "__main__":
    unittest.main()
