#!/bin/bash
# Disinstalla shutApp.  Uso:  sudo bash uninstall.sh            (tiene TV abbinate e loghi)
#                             sudo bash uninstall.sh --tutto    (cancella anche quelli)
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "Lancia lo script con sudo:  sudo bash uninstall.sh"; exit 1; }

if systemctl list-unit-files shutapp-tv.service >/dev/null 2>&1; then
  echo "Fermo il servizio (rimette a posto le TV)…"
  systemctl disable --now shutapp-tv 2>/dev/null || true
fi
rm -f /etc/systemd/system/shutapp-tv.service /usr/local/bin/shutapp-tv
systemctl daemon-reload
rm -rf /opt/shutapp-tv

if [ "${1:-}" = "--tutto" ]; then
  rm -rf /etc/shutapp-tv /var/lib/shutapp-tv
  userdel shutapp 2>/dev/null || true
  echo "shutApp rimosso del tutto, comprese TV abbinate e loghi."
else
  echo "shutApp rimosso. Configurazione e dati restano in /etc/shutapp-tv e /var/lib/shutapp-tv"
  echo "(per cancellare anche quelli:  sudo bash uninstall.sh --tutto)"
fi
