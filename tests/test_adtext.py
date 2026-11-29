"""Test delle scritte di pubblicità sui canali. Avvio: python -m unittest discover -s tests

I test che leggono davvero gli screenshot vogliono Tesseract: se manca
(es. sul PC) vengono saltati.
"""

from __future__ import annotations

import os
import sys
import time
import unittest

from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shutapp_tv import adtext  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def shot(name: str) -> Image.Image:
    return Image.open(os.path.join(FIX, name)).convert("RGB")


class WordsTest(unittest.TestCase):

    def test_parole(self):
        self.assertEqual(adtext.find_words("FRISBEE PUBBLICITÀ #pinkitnice"), ["pubblicita"])
        self.assertEqual(adtext.find_words("FRISBEE Promo \\ | A,"), ["promo"])
        self.assertEqual(adtext.find_words("Messaggio promozionale"), ["promo"])
        self.assertEqual(adtext.find_words("Informazione pubblicitaria"), ["pubblicita"])
        self.assertEqual(adtext.find_words("TELEPROMOZIONE"), ["telepromozione"])

    def test_parole_lette_male(self):
        self.assertEqual(adtext.find_words("PUBULICHTA"), ["pubblicita"])
        self.assertEqual(adtext.find_words("PUBLICITA"), ["pubblicita"])

    def test_niente_falsi_allarmi(self):
        for text in ("FRISBEE", "PUB", "pubb", "Nei migliori negozi di giocattoli", "Prom", "pronto",
                     "Clementoni", "2026 Just Play, LLC", "PRIMA VISIONE", "HD", "servizio pubblico",
                     "pubblicazione"):
            self.assertEqual(adtext.find_words(text), [], text)

    def test_elenco_personale(self):
        self.assertEqual(adtext.find_words("Consigli per gli acquisti", ["acquisti"]), ["acquisti"])
        self.assertEqual(adtext.find_words("PUBBLICITÀ", ["acquisti"]), [])


class CornersTest(unittest.TestCase):

    def test_angoli_buio_e_chiaro_saltati(self):
        self.assertIsNone(adtext.corners_image(Image.new("RGB", (960, 540))))
        self.assertIsNone(adtext.corners_image(Image.new("RGB", (960, 540), (240, 230, 200))))
        # sfondo color crema del cartone: troppo chiaro, Tesseract non parte
        self.assertIsNone(adtext.corners_image(shot("frisbee_cartone_chiaro.jpg")))

    def test_angolo_con_scritta(self):
        c = adtext.corners_image(shot("frisbee_pubblicita_scuro.jpg"))
        self.assertIsNotNone(c)
        self.assertEqual(c.mode, "L")

    def test_senza_tesseract(self):
        with self.assertRaises(adtext.TextUnavailable):
            adtext.run_tesseract(Image.new("L", (10, 10), 255), exe=os.path.join(FIX, "non-esiste"))


@unittest.skipUnless(adtext.find_tesseract(), "Tesseract non installato")
class RealShotsTest(unittest.TestCase):
    """Screenshot veri di Frisbee (canale 44), 29/11/2026."""

    def test_pubblicita(self):
        self.assertEqual(adtext.ad_words(shot("frisbee_pubblicita.jpg")), ["pubblicita"])
        self.assertEqual(adtext.ad_words(shot("frisbee_pubblicita_scuro.jpg")), ["pubblicita"])

    def test_promo(self):
        self.assertEqual(adtext.ad_words(shot("frisbee_promo.jpg")), ["promo"])

    def test_cartone_e_spot_senza_scritta(self):
        for name in ("frisbee_cartone.jpg", "frisbee_cartone_chiaro.jpg", "frisbee_spot.jpg",
                     "live_cartoonito.png"):
            self.assertEqual(adtext.ad_words(shot(name)), [], name)

    def test_libreria_come_programma(self):
        """Tesseract tenuto caricato legge come il programma avviato ogni volta."""
        for name in ("frisbee_pubblicita.jpg", "frisbee_pubblicita_scuro.jpg", "frisbee_promo.jpg",
                     "frisbee_cartone.jpg", "frisbee_spot.jpg"):
            corners = adtext.corners_image(shot(name))
            self.assertEqual(adtext.find_words(adtext.read_text(corners)),
                             adtext.find_words(adtext.run_tesseract(corners)), name)

    def test_velocita(self):
        img = shot("frisbee_cartone.jpg")
        adtext.ad_words(img)                     # la prima volta carica Tesseract
        n = 5
        t = time.perf_counter()
        for _ in range(n):
            adtext.ad_words(img)
        ms = (time.perf_counter() - t) * 1000 / n
        print("\n  lettura delle scritte: %.0f ms su questo computer (Tesseract: %s)"
              % (ms, adtext.engine_name()))
        self.assertLess(ms, 8000)


if __name__ == "__main__":
    unittest.main()
