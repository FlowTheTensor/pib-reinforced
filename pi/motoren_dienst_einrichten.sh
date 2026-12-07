#!/usr/bin/env bash
# motoren_dienst_einrichten.sh – richtet den Dienst pib-motoren ein: Er läuft nach jedem Hochfahren
# einmal und startet den Motor-Container neu, falls dieser vor der pib-API gestartet ist
# (sonst „Error! SSR could not be set“ in Cerebra). Einmal auf dem Pi ausführen:
#   bash ~/pib-reinforced/pi/motoren_dienst_einrichten.sh
# Protokoll ansehen:  journalctl -u pib-motoren -b
# Entfernen:          sudo systemctl disable --now pib-motoren && sudo rm /etc/systemd/system/pib-motoren.service
set -e
SKRIPT="$(cd "$(dirname "$0")" && pwd)/motoren_nach_start.sh"
chmod +x "$SKRIPT"
sudo tee /etc/systemd/system/pib-motoren.service > /dev/null <<EOT
[Unit]
Description=pib: Motor-Container nach dem Booten neu starten, falls er vor der pib-API lief
After=docker.service network-online.target
Wants=docker.service network-online.target

[Service]
Type=oneshot
ExecStart=$SKRIPT
TimeoutStartSec=420

[Install]
WantedBy=multi-user.target
EOT
sudo systemctl daemon-reload
sudo systemctl enable pib-motoren.service
echo "Dienst pib-motoren eingerichtet. Läuft ab dem nächsten Hochfahren."
echo "Jetzt gleich testen: sudo systemctl start pib-motoren && journalctl -u pib-motoren -b --no-pager"
