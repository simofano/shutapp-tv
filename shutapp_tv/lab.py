"""Prove sulla TV vera, fuori dal servizio. Non cambiano niente nella configurazione.

prova-luce: legge la luminosità del pannello (e, se richiesto, il contrasto), la
abbassa per qualche secondo e la rimette com'era. Con il contrasto fa anche uno
screenshot prima e uno durante, per capire se lo "schermo scuro" scurisce anche
gli screenshot (che servono ai riconoscitori).
"""

from __future__ import annotations

import time
from typing import Callable, Optional

from . import detectors, ssap

# Nomi possibili della luminosità del pannello secondo modello e versione di webOS.
LIGHT_KEYS = ["backlight", "oledLight", "brightness", "contrast", "pictureMode", "energySaving"]
SETTABLE = ["backlight", "oledLight"]
DARKER_RATIO = 0.6   # screenshot "durante" sotto il 60% della luminosità di "prima" = scurito


def mean_luma(data: bytes) -> float:
    """Luminosità media (0–255) di uno screenshot."""
    img = detectors.open_image(data).convert("L").resize((96, 54))
    px = list(img.getdata())
    return sum(px) / len(px)


def light_test(tv: ssap.LgTv, level: int = 0, seconds: float = 10.0,
               contrast: Optional[int] = None, shots=None, tv_name: str = "tv",
               out: Callable[[str], None] = print,
               sleep: Callable[[float], None] = time.sleep) -> bool:
    """Restituisce True se le impostazioni sono cambiate davvero e sono state rimesse."""
    out("1. Leggo le impostazioni dell'immagine…")
    before = tv.get_picture_settings(LIGHT_KEYS)
    if not before:
        out("   La TV non dice niente sulle impostazioni dell'immagine (nessuna chiave letta).")
    for k, v in before.items():
        out("   %-14s %s" % (k, v))
    keys = [k for k in SETTABLE if k in before]
    if not keys:
        out("   Non trovo né 'backlight' né 'oledLight': provo comunque con 'backlight'.")
        keys = ["backlight"]
    target = {keys[0]: level}
    if contrast is not None:
        target["contrast"] = contrast
    original = {k: before[k] for k in target if k in before}

    shot_before = shot_during = None
    if contrast is not None:
        out("   screenshot di partenza…")
        shot_before = _grab(tv, out)

    out("2. Porto %s per %d secondi: guarda la TV…"
        % (", ".join("'%s' a %s" % kv for kv in target.items()), seconds))
    changed = False
    try:
        method = tv.set_picture_settings(target)
        out("   comando accettato (metodo: %s)" % method)
        sleep(1.5)
        now = tv.get_picture_settings(list(target))
        for k, v in target.items():
            out("   %-14s adesso %s" % (k, now.get(k, "?")))
        changed = bool(now) and all(str(now.get(k)) == str(v) for k, v in target.items())
        if contrast is not None:
            out("   screenshot durante la prova…")
            shot_during = _grab(tv, out)
        sleep(max(0.0, seconds - 1.5))
    except ssap.TvError as e:
        out("   NON riuscito: %s" % e)
    finally:
        restored = _restore(tv, original, target, out, sleep)

    if shot_before and shot_during:
        _compare(shot_before, shot_during, shots, tv_name, out)
    out("Risultato: " + ("le impostazioni si possono cambiare" if changed
                         else "non ho la conferma che siano cambiate: dimmi cosa hai visto sulla TV"))
    return changed and restored


def _grab(tv, out) -> Optional[bytes]:
    try:
        return tv.screenshot()
    except ssap.TvError as e:
        out("   screenshot non riuscito: %s" % e)
        return None


def _restore(tv, original: dict, target: dict, out, sleep) -> bool:
    unknown = [k for k in target if k not in original]
    if unknown:
        out("3. Non conoscevo il valore di partenza di %s: se lo schermo è rimasto scuro, "
            "rimettilo dal menu della TV." % ", ".join(unknown))
    if not original:
        return False
    out("3. Rimetto %s…" % ", ".join("'%s' a %s" % kv for kv in original.items()))
    try:
        tv.set_picture_settings(original)
        sleep(1.5)
        back = tv.get_picture_settings(list(original))
        wrong = {k: back.get(k) for k, v in original.items()
                 if back.get(k) is not None and str(back.get(k)) != str(v)}
        if wrong:
            out("   ATTENZIONE: valori ancora diversi %s. Rimettili dal menu della TV." % wrong)
            return False
        out("   rimesso")
        return not unknown
    except ssap.TvError as e:
        out("   ATTENZIONE: non sono riuscito a rimetterli (%s). Rimettili dal menu della TV." % e)
        return False


def _compare(before: bytes, during: bytes, shots, tv_name: str, out) -> None:
    try:
        a, b = mean_luma(before), mean_luma(during)
    except Exception as e:  # noqa: BLE001
        out("4. Non riesco a leggere gli screenshot: %s" % e)
        return
    out("4. Luminosità media degli screenshot: prima %.0f, durante %.0f (su 255)" % (a, b))
    if a < 15:
        out("   Lo screenshot di partenza è quasi nero (es. Netflix protetto o schermo nero): "
            "rifai la prova su un canale TV con un'immagine chiara.")
    elif b < a * DARKER_RATIO:
        out("   Gli screenshot si SCURISCONO: con questo contrasto i riconoscitori vedrebbero male.")
    else:
        out("   Gli screenshot NON si scuriscono: il contrasto basso tocca solo lo schermo.")
    if shots is not None:
        try:
            n1 = shots.save(before, tv_name, "prova-luce-prima", "", "altro")
            n2 = shots.save(during, tv_name, "prova-luce-durante", "", "altro")
            out("   Salvati nella pagina web, sezione Screenshot: %s, %s" % (n1, n2))
        except OSError as e:
            out("   Non ho potuto salvarli: %s" % e)
