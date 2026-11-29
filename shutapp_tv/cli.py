"""Comandi da terminale: shutapp-tv <comando>.

  run                      avvia il servizio e la pagina web (lo usa systemd)
  discover                 cerca le TV LG nella rete di casa
  pair <ip> [--name NOME]  abbina una TV (chiede il PIN mostrato sulla TV)
  list                     elenca le TV abbinate
  remove <ip|id>           toglie una TV
  status                   stato di ogni TV (chiede al servizio in funzione)
  forget-logos [ip|id]     dimentica i loghi imparati (di una TV o di tutte)
  options [--tv IP] [nome=valore ...]   mostra o cambia le opzioni
  prova-luce <ip> [--livello N] [--secondi S] [--contrasto C]
                           prova: luminosità (e contrasto) al minimo e poi rimessi
  screenshot <ip> [pubblicita|programma|altro]  salva uno screenshot della TV
"""

from __future__ import annotations

import argparse
import json
import logging
import signal
import sys
import threading
import urllib.request
from typing import List, Optional

from . import __version__, ssap
from .guard import INT_OPTIONS, Options
from .store import Store

BOOL_TRUE = ("1", "si", "sì", "s", "yes", "y", "true", "on", "acceso")
BOOL_FALSE = ("0", "no", "n", "false", "off", "spento")


def _print_status_line(name: str, ip: str, st: dict) -> None:
    print("%-20s %-16s %s" % (name[:20], ip, st.get("message", st.get("state", "?"))))


def cmd_run(store: Store, args) -> int:
    from .service import Manager
    from .web import App, make_server

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)s %(name)s: %(message)s", stream=sys.stdout)
    log = logging.getLogger("shutapp")
    manager = Manager(store)
    manager.start()
    try:
        srv = make_server(App(manager), store.web_port)
    except OSError as e:
        log.error("Pagina web non avviata sulla porta %d: %s", store.web_port, e)
        srv = None
    if srv:
        threading.Thread(target=srv.serve_forever, name="web", daemon=True).start()
        log.info("shutApp %s: pagina web su http://<IP-del-Pi>:%d", __version__, store.web_port)

    done = threading.Event()

    def stop(*_):
        done.set()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    while not done.wait(1.0):
        pass
    log.info("Arresto: ripristino le TV…")
    if srv:
        srv.shutdown()
    manager.stop()
    return 0


def cmd_discover(store: Store, args) -> int:
    print("Cerco le TV LG nella rete (circa 5 secondi)…")
    found = ssap.discover()
    if not found:
        print("Nessuna TV trovata. Controlla che sia accesa e nella stessa rete del Pi.")
        return 1
    for f in found:
        paired = store.get_tv(f.uuid) if f.uuid else None
        paired = paired or store.get_tv(f.ip)
        print("%-16s %-30s %s" % (f.ip, f.name or "TV LG", "(già abbinata)" if paired else ""))
    print("\nPer abbinarne una:  shutapp-tv pair <ip>")
    return 0


def cmd_pair(store: Store, args) -> int:
    ip = args.ip
    print("Mi collego alla TV %s… se compare una richiesta sulla TV, accettala." % ip)

    def ask_pin() -> Optional[str]:
        try:
            return input("Scrivi il PIN di 8 cifre che vedi sulla TV: ").strip()
        except EOFError:
            return None

    try:
        key = ssap.pair(ip, ask_pin)
    except ssap.TvError as e:
        print("Abbinamento non riuscito: %s" % e)
        return 1
    uuid = ""
    for f in ssap.discover(attempts=2):
        if f.ip == ip:
            uuid = f.uuid
    tv_id = store.add_tv(ip, key, uuid=uuid, name=args.name or "")
    print("TV abbinata (%s). Il servizio la controllerà entro pochi secondi." % tv_id)
    if not uuid:
        print("Nota: non ho trovato il codice univoco della TV; se cambia IP andrà riabbinata.")
    return 0


def cmd_list(store: Store, args) -> int:
    tvs = store.list_tvs()
    if not tvs:
        print("Nessuna TV abbinata. Usa:  shutapp-tv discover  e poi  shutapp-tv pair <ip>")
        return 0
    for t in tvs:
        own = " (opzioni proprie)" if t.get("options") else ""
        print("%-10s %-20s %-16s %s%s" % (t["id"], t.get("name", "")[:20], t.get("ip", ""),
                                          t.get("brand", "lg"), own))
    return 0


def cmd_remove(store: Store, args) -> int:
    try:
        tv_id = store.remove_tv(args.tv)
    except KeyError as e:
        print(e.args[0])
        return 1
    print("TV %s tolta. Il servizio la rimette com'era e smette di controllarla." % tv_id)
    return 0


def cmd_status(store: Store, args) -> int:
    url = "http://127.0.0.1:%d/api/status" % store.web_port
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            data = json.load(r)
    except OSError:
        print("Il servizio non risponde (è avviato?  sudo systemctl status shutapp-tv)")
        cmd_list(store, args)
        return 1
    if not data["tvs"]:
        print("Nessuna TV abbinata.")
    for t in data["tvs"]:
        _print_status_line(t["name"], t["ip"], t["status"])
    return 0


def cmd_forget(store: Store, args) -> int:
    try:
        ids = store.request_forget_logos(args.tv)
    except KeyError as e:
        print(e.args[0])
        return 1
    print("Loghi da dimenticare per: %s. Il servizio li reimparerà guardando i canali."
          % (", ".join(ids) or "nessuna TV"))
    return 0


def cmd_light_test(store: Store, args) -> int:
    from .lab import light_test
    from .shots import ShotStore

    tv = store.get_tv(args.tv)
    if tv is None:
        print("TV non trovata: %s (abbinala prima)" % args.tv)
        return 1
    key = store.key(tv["id"])
    print("Prova della luminosità su %s (%s). Il servizio continua a girare: "
          "se parte uno spot durante la prova, ignora il muto." % (tv.get("name"), tv["ip"]))
    try:
        lg = ssap.LgTv.connect(tv["ip"], key)
    except ssap.TvError as e:
        print("Non riesco a collegarmi alla TV: %s" % e)
        return 1
    try:
        ok = light_test(lg, level=args.livello, seconds=args.secondi, contrast=args.contrasto,
                        shots=ShotStore(store.screenshots_dir), tv_name=tv.get("name") or tv["id"])
        return 0 if ok else 1
    finally:
        lg.close()


def cmd_screenshot(store: Store, args) -> int:
    from .service import CONNECTORS
    from .shots import ShotStore, capture

    tv = store.get_tv(args.tv)
    if tv is None:
        print("TV non trovata: %s (abbinala prima)" % args.tv)
        return 1
    connect = CONNECTORS[tv.get("brand", "lg")](tv, store)
    try:
        r = capture(connect, ShotStore(store.screenshots_dir), tv.get("name", tv["id"]), args.etichetta)
    except Exception as e:  # noqa: BLE001
        print("Screenshot non riuscito: %s" % e)
        return 1
    print("Salvato %s (app: %s%s)" % (r["name"], r["app"], ", canale " + r["channel"] if r["channel"] else ""))
    print("Cartella: %s" % store.screenshots_dir)
    return 0


def _parse_value(name: str, value: str):
    if name in INT_OPTIONS:
        return int(value)
    v = value.strip().lower()
    if v in BOOL_TRUE:
        return True
    if v in BOOL_FALSE:
        return False
    raise ValueError("Valore non valido per %s: %s (usa sì/no)" % (name, value))


def cmd_options(store: Store, args) -> int:
    names = list(Options().to_dict())
    tv = store.get_tv(args.tv) if args.tv else None
    if args.tv and tv is None:
        print("TV non trovata: %s" % args.tv)
        return 1
    if args.values:
        values = {}
        for item in args.values:
            if "=" not in item:
                print("Scrivi nome=valore, es. blank=sì")
                return 1
            k, v = item.split("=", 1)
            if k not in names:
                print("Opzione sconosciuta: %s. Opzioni: %s" % (k, ", ".join(names)))
                return 1
            try:
                values[k] = _parse_value(k, v)
            except ValueError as e:
                print(e)
                return 1
        if tv:
            store.set_tv_options(tv["id"], values)
        else:
            store.set_common_options(values)
    opts = store.options_for(tv["id"]) if tv else store.common_options()
    print("Opzioni %s:" % ("di " + tv.get("name", tv["id"]) if tv else "comuni"))
    for k, v in opts.to_dict().items():
        print("  %-18s %s" % (k, ("sì" if v else "no") if isinstance(v, bool) else v))
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="shutapp-tv", description="shutApp: muto automatico durante la pubblicità")
    p.add_argument("--version", action="version", version="shutApp " + __version__)
    sub = p.add_subparsers(dest="cmd")
    r = sub.add_parser("run", help="avvia il servizio")
    r.add_argument("-v", "--verbose", action="store_true")
    sub.add_parser("discover", help="cerca le TV")
    pp = sub.add_parser("pair", help="abbina una TV")
    pp.add_argument("ip")
    pp.add_argument("--name", default="")
    sub.add_parser("list", help="elenca le TV")
    rm = sub.add_parser("remove", help="toglie una TV")
    rm.add_argument("tv")
    sub.add_parser("status", help="stato delle TV")
    fg = sub.add_parser("forget-logos", help="dimentica i loghi")
    fg.add_argument("tv", nargs="?")
    op = sub.add_parser("options", help="mostra o cambia le opzioni")
    op.add_argument("--tv")
    op.add_argument("values", nargs="*")
    pl = sub.add_parser("prova-luce", help="prova: abbassa la luminosità per qualche secondo")
    pl.add_argument("tv", help="IP o id della TV abbinata")
    pl.add_argument("--livello", type=int, default=0)
    pl.add_argument("--secondi", type=float, default=10.0)
    pl.add_argument("--contrasto", type=int, default=None,
                    help="abbassa anche il contrasto e confronta gli screenshot")
    sc = sub.add_parser("screenshot", help="salva uno screenshot della TV")
    sc.add_argument("tv", help="IP o id della TV abbinata")
    sc.add_argument("etichetta", nargs="?", default="altro", choices=["pubblicita", "programma", "altro"])
    args = p.parse_args(argv)
    if not args.cmd:
        p.print_help()
        return 2
    store = Store()
    handlers = {"run": cmd_run, "discover": cmd_discover, "pair": cmd_pair, "list": cmd_list,
                "remove": cmd_remove, "status": cmd_status, "forget-logos": cmd_forget,
                "options": cmd_options, "prova-luce": cmd_light_test, "screenshot": cmd_screenshot}
    try:
        return handlers[args.cmd](store, args)
    except PermissionError as e:
        print("Permesso negato (%s). Usa il comando shutapp-tv installato, che gira come utente shutapp."
              % e.filename)
        return 1
    except KeyboardInterrupt:
        return 130
