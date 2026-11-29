#!/bin/bash
# Installa (o aggiorna) shutApp sul Raspberry Pi.  Uso:  sudo bash install.sh
# La configurazione, le TV abbinate e i loghi imparati restano com'erano.
set -euo pipefail

APP=/opt/shutapp-tv
ETC=/etc/shutapp-tv
DATA=/var/lib/shutapp-tv
USER_NAME=shutapp
UNIT=/etc/systemd/system/shutapp-tv.service
BIN=/usr/local/bin/shutapp-tv
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

say()  { printf '\n\033[1m%s\033[0m\n' "$*"; }
fail() { printf '\n\033[31mERRORE: %s\033[0m\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || fail "lancia lo script con sudo:  sudo bash install.sh"
[ -f "$SRC/shutapp_tv/cli.py" ] || fail "non trovo la cartella shutapp_tv accanto a install.sh"

say "1/7 Controllo Python"
command -v python3 >/dev/null || fail "python3 non è installato"
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' \
  || fail "serve Python 3.9 o più recente (trovato: $(python3 --version 2>&1))"
echo "   $(python3 --version)"

say "2/7 Controllo Pillow (immagini) e Tesseract (lettura delle scritte)"
MISSING=""
if python3 -c 'import PIL' 2>/dev/null; then
  echo "   Pillow già presente"
else
  MISSING="python3-pil"
fi
if command -v tesseract >/dev/null; then
  echo "   Tesseract già presente"
else
  MISSING="$MISSING tesseract-ocr"
fi
if [ -n "$MISSING" ]; then
  echo "   Installo con apt:$MISSING…"
  apt-get update -q
  # shellcheck disable=SC2086
  apt-get install -y -q $MISSING
fi

say "3/7 Controllo la porta della pagina web"
PORT=8091
if [ -f "$ETC/config.json" ]; then
  PORT="$(python3 -c 'import json,sys; print(int(json.load(open(sys.argv[1])).get("web_port", 8091)))' "$ETC/config.json" 2>/dev/null || echo 8091)"
fi
USED="$(ss -tlnpH "sport = :$PORT" 2>/dev/null || true)"
if [ -n "$USED" ] && ! grep -q "shutapp\|run.py" <<<"$USED" && ! systemctl is-active -q shutapp-tv 2>/dev/null; then
  echo "$USED"
  fail "la porta $PORT è già usata da un altro programma. Cambia \"web_port\" in $ETC/config.json e rilancia."
fi
echo "   porta $PORT libera"

say "4/7 Utente di sistema \"$USER_NAME\""
if id "$USER_NAME" >/dev/null 2>&1; then
  echo "   esiste già"
else
  useradd --system --home-dir "$DATA" --no-create-home --shell /usr/sbin/nologin "$USER_NAME"
  echo "   creato"
fi

say "5/7 Copio i file in $APP"
if systemctl is-active -q shutapp-tv 2>/dev/null; then
  echo "   fermo il servizio in funzione (rimette a posto le TV)…"
  systemctl stop shutapp-tv
fi
rm -rf "$APP.new"
mkdir -p "$APP.new"
cp -r "$SRC/shutapp_tv" "$SRC/run.py" "$APP.new/"
find "$APP.new" -name '__pycache__' -prune -exec rm -rf {} +
rm -rf "$APP"
mv "$APP.new" "$APP"
chown -R root:root "$APP"
chmod -R u=rwX,go=rX "$APP"

install -d -o "$USER_NAME" -g "$USER_NAME" -m 750 "$ETC"
install -d -o "$USER_NAME" -g "$USER_NAME" -m 700 "$DATA"
if [ ! -f "$ETC/config.json" ]; then
  cat > "$ETC/config.json" <<'EOF'
{
  "web_port": 8091,
  "options": {
    "netflix": true,
    "prime": true,
    "disney": true,
    "live": true,
    "blank": false,
    "toasts": true,
    "toast_end": false,
    "low_volume": false,
    "low_volume_level": 3
  },
  "tvs": []
}
EOF
  echo "   creata la configurazione $ETC/config.json"
else
  echo "   configurazione esistente conservata"
fi
chown -R "$USER_NAME:$USER_NAME" "$ETC" "$DATA"

# Il comando shutapp-tv gira sempre come utente shutapp, così i file restano suoi.
cat > "$BIN" <<EOF
#!/bin/sh
if [ "\$(id -un)" = "$USER_NAME" ]; then
  exec /usr/bin/python3 $APP/run.py "\$@"
fi
exec sudo -u $USER_NAME /usr/bin/python3 $APP/run.py "\$@"
EOF
chmod 755 "$BIN"

say "6/7 Servizio di avvio automatico"
install -m 644 "$SRC/shutapp-tv.service" "$UNIT"
systemctl daemon-reload
systemctl enable shutapp-tv >/dev/null 2>&1
systemctl restart shutapp-tv

say "7/7 Controllo che sia partito"
sleep 4
if systemctl is-active -q shutapp-tv; then
  IP="$(hostname -I | awk '{print $1}')"
  printf '\n\033[32mshutApp è in funzione.\033[0m\n'
  echo "   Pagina web:   http://$IP:$PORT"
  echo "   Stato:        shutapp-tv status"
  echo "   Registro:     journalctl -u shutapp-tv -f"
else
  journalctl -u shutapp-tv -n 30 --no-pager || true
  fail "il servizio non è partito: guarda le righe qui sopra"
fi
