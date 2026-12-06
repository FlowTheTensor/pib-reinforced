#!/bin/bash
# kiosk_einrichten.sh – einmal auf pibs Raspberry Pi ausführen (im Repo-Ordner):
#     bash augen/kiosk_einrichten.sh
#
# Danach öffnen sich nach jedem Hochfahren pibs Augen im Vollbild auf seinem Bildschirm.
# Die Augen schauen
#   - während der Kalibrierung auf die Hand mit dem Marker (kalibrierung_aufnehmen.py, Port 8080),
#   - bei laufender Personenerkennung auf die nächste Person (personen_folgen.py, Port 8081),
#   - sonst sehen sie sich in Ruhe um.
# Die Kameraskripte selbst startet man weiter per SSH; die Augen merken von allein, wenn sie laufen.
#
# Voraussetzung: Der Pi meldet sich automatisch am Desktop an (wie beim pib üblich).
# Rückgängig:    rm ~/.config/autostart/pib-augen.desktop
set -e
REPO="$(cd "$(dirname "$0")/.." && pwd)"
BROWSER="$(command -v chromium-browser || command -v chromium || true)"
if [ -z "$BROWSER" ]; then
    echo "Chromium nicht gefunden – bitte installieren: sudo apt install chromium-browser"; exit 1
fi

# 1. Webserver auf Port 8000 als Dienst (liefert Augen und Viewer aus dem Repo-Ordner)
if ! systemctl is-enabled --quiet pib-viewer 2>/dev/null; then
    echo "Richte den Webserver-Dienst pib-viewer ein (braucht sudo) …"
    sudo tee /etc/systemd/system/pib-viewer.service > /dev/null <<EOT
[Unit]
Description=pib Viewer und Augen (Webseite auf Port 8000)
After=network.target

[Service]
User=$USER
WorkingDirectory=$REPO
ExecStart=/usr/bin/python3 -m http.server 8000
Restart=on-failure

[Install]
WantedBy=multi-user.target
EOT
    sudo systemctl daemon-reload
    sudo systemctl enable --now pib-viewer
else
    echo "Webserver-Dienst pib-viewer ist schon eingerichtet."
fi

# 2. Autostart der Augen beim Anmelden am Desktop (wird von Raspberry Pi OS mit X11, Wayfire und labwc gelesen)
ADRESSE="http://localhost:8000/augen/?quelle=http://localhost:8080/gesicht.json,http://localhost:8081/gesicht.json"
mkdir -p ~/.config/autostart
cat > ~/.config/autostart/pib-augen.desktop <<EOT
[Desktop Entry]
Type=Application
Name=pib Augen
Comment=pibs Augen im Vollbild (pib-reinforced/augen)
Exec=sh -c 'until curl -s -o /dev/null http://localhost:8000/augen/; do sleep 2; done; exec $BROWSER --kiosk --noerrdialogs --disable-infobars --disable-features=Translate --lang=de --incognito --password-store=basic --check-for-update-interval=31536000 "$ADRESSE"'
X-GNOME-Autostart-enabled=true
EOT
echo "Autostart eingerichtet: ~/.config/autostart/pib-augen.desktop"
echo "Sofort testen (auf pibs Bildschirm):  DISPLAY=:0 WAYLAND_DISPLAY=wayland-1 $BROWSER --kiosk \"$ADRESSE\" &"
echo "Oder einfach neu starten:  sudo reboot"
