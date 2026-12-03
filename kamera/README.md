# Kamera (OAK-D Lite) – eigene Pipeline

Erster Schritt: die ArUco-Marker auf pibs Handrücken erkennen und ihre Lage messen.
Später kommen Würfel (Farbflächen + Tiefe) und die Kalibrierung dazu.

| Datei | Zweck |
| --- | --- |
| `marker_live.py` | Marker erkennen, Lage relativ zur Kamera, Livebild im Browser |
| `kalibrierung_aufnehmen.py` | rechten Arm automatisch durch 15 Haltungen fahren und den Marker messen |
| `personen_folgen.py` | Personen erkennen (Netz läuft auf der OAK), Kopf der nächsten Person für die Augen melden |

## Einmalig auf dem Raspberry Pi einrichten

Per SSH auf den Pi (`ssh pib@pib.local`, Passwort wie bei der isento-Installation).

1. **Ordner und Python-Umgebung** (auf dem Pi ist eine eigene Umgebung nötig, Raspberry Pi OS
   lässt `pip` sonst nicht zu):
   ```bash
   mkdir -p ~/pib-kamera && cd ~/pib-kamera
   python3 -m venv venv
   source venv/bin/activate
   pip install depthai opencv-python-headless numpy roslibpy
   ```
2. **USB-Rechte für die OAK** (sonst findet ein normaler Benutzer die Kamera nicht):
   ```bash
   echo 'SUBSYSTEM=="usb", ATTRS{idVendor}=="03e7", MODE="0666"' | sudo tee /etc/udev/rules.d/80-movidius.rules
   sudo udevadm control --reload-rules && sudo udevadm trigger
   ```
   Danach die Kamera einmal kurz ab- und wieder anstecken (oder den Pi neu starten).
3. **Skript auf den Pi kopieren** – vom PC aus im Repo-Ordner:
   ```powershell
   scp kamera\marker_live.py kamera\kalibrierung_aufnehmen.py kalibrierung\posen_rechts.json pib@pib.local:~/pib-kamera/
   ```

## Starten

1. **isento-Kamera-Container anhalten** – er belegt die Kamera, und die OAK kann nur von einem
   Programm gleichzeitig benutzt werden:
   ```bash
   docker ps --format '{{.Names}}' | grep -i camera      # Namen herausfinden, z. B. multirepo-ros-camera-1
   docker stop <name>
   ```
   Nach einem Neustart des Pi läuft der Container wieder. Zurück ohne Neustart: `docker start <name>`.
   (Dauerhaft abschalten ginge mit `docker update --restart=no <name>` – erst machen, wenn wir
   die isento-Kamera gar nicht mehr brauchen.)
2. **Skript starten:**
   ```bash
   cd ~/pib-kamera && source venv/bin/activate
   python marker_live.py
   ```
3. Im Browser am PC: `http://pib.local:8080` – Livebild mit eingezeichneten Markern, darunter die
   gemessenen Werte. Im Terminal stehen sie zweimal pro Sekunde.

Ohne Kamera ausprobieren (auch am PC): `python marker_live.py --test` zeigt einen künstlichen
Marker in 50 cm Entfernung.

## Was die Zahlen bedeuten

- Koordinaten relativ zur Kamera, in cm: **x** nach rechts, **y** nach unten, **z** nach vorn.
- **Entfernung** = Abstand Kamera–Markermitte.
- **normale** = Richtung, in die der Marker zeigt (aus dem Handrücken heraus).
- Die Kamera rechnet mit ihrer Werkskalibrierung (im Gerät gespeichert), deshalb stimmen die
  Abstände ohne eigene Kalibrierung auf wenige Millimeter.

## Wenn es nicht klappt

| Meldung / Verhalten | Ursache |
| --- | --- |
| „Kamera nicht erreichbar“, „No available devices“ | Container läuft noch oder USB-Rechte fehlen (Schritt 2) |
| Marker wird nicht erkannt | zu nah/zu weit (gut: 20–80 cm), unscharf, Gegenlicht |
| Werte springen | Autofokus pumpt → feste Schärfe, z. B. `--fokus 130` (Werte 100–160 probieren) |
| Browser zeigt nichts | Adresse statt `pib.local` die IP des Pi nehmen |

## Kalibrierung: Arm automatisch durch die Haltungen fahren

Die 15 Haltungen in `posen_rechts.json` hat `kalibrierung/posen_erzeugen.py` im Zwilling
ausgesucht: Marker im Blickfeld und zur Kamera gedreht, kein Kontakt mit Rumpf oder Kopf –
auch nicht auf dem Weg von einer Haltung zur nächsten. Die Bewegungen werden in kleine Schritte
zerlegt, damit alle Gelenke gleichzeitig ankommen und der Arm genau diesen Weg nimmt.

1. pib in Cerebra in die **Grundpose** bringen (Arme hängen), Kopf gerade.
2. Kamera-Container stoppen (siehe oben), dann auf dem Pi:
   ```bash
   cd ~/pib-kamera && source venv/bin/activate
   python kalibrierung_aufnehmen.py
   ```
   Mit diesem pib-backend: `python kalibrierung_aufnehmen.py --einheit centi` (siehe unten).
   Ist der Marker nicht im Bild, sucht pib ihn mit dem Kopf (kleine Schritte nach oben/unten/
   links/rechts); die Kopfstellung wird mitgespeichert und in der Auswertung eingerechnet.
3. Vor jeder Haltung fragt das Skript nach (Enter = anfahren, `q` = abbrechen). Beim ersten
   Durchgang danebenstehen und zuschauen! Strg+C bricht ab und fährt zurück in die Grundpose.
   Wenn alles passt, läuft es mit `--auto` ohne Nachfrage durch.
4. Livebild nebenbei: `http://pib.local:8080`
5. Ergebnis liegt in `~/pib-kamera/messung_<datum>/` (`messung.json` + ein Bild je Haltung).
   Auf den PC holen und auswerten:
   ```powershell
   scp -r pib@pib.local:~/pib-kamera/messung_<datum> kamera\
   python kalibrierung\auswerten.py kamera\messung_<datum>\messung.json
   ```

Einheit: Das Skript schickt Radiant (pib-backend ab Oktober 2026). Bei einem älteren Backend
`--einheit centi` angeben – vorher mit dem Viewer prüfen (siehe `viewer/README.md`).

Mit `--skala` schätzt die Auswertung zusätzlich, ob Gelenke weniger oder mehr drehen als befohlen
(braucht möglichst alle 15 Haltungen).

Die Auswertung bestimmt die Nullpunkt-Versätze von shoulder_horizontal, upper_arm_rotation und
elbow sowie die Lage von Kamera und Marker. Probe ohne Messung: `python kalibrierung\auswerten.py
--simulieren` (findet erfundene Versätze auf ca. 1° genau wieder).

## Personen verfolgen (für die Augen)

`personen_folgen.py` erkennt Personen mit einem YOLOv6-nano-Netz direkt auf der Kamera; die
Stereokameras messen die Entfernung dazu. Der Pi rechnet nur noch aus, wo der Kopf der nächsten Person
ist, und stellt das für die Augen-Seite bereit (`augen/`, siehe dort).

```bash
scp kamera\personen_folgen.py pib@pib.local:~/pib-kamera/          # vom PC aus
# auf dem Pi (Kamera-Container vorher stoppen):
cd ~/pib-kamera && source venv/bin/activate
python personen_folgen.py
```

- Livebild mit Kästen: `http://pib.local:8081` (rot = wird angeschaut, Punkt = Kopf)
- Für die Augen: `http://pib.local:8081/gesicht.json`
- Ohne Kamera ausprobieren: `python personen_folgen.py --test` (künstliche Person läuft hin und her)
- Beim ersten Start lädt depthai das Netz aus dem Internet und speichert es zwischen.

Augen im Vollbild auf pibs Bildschirm, gesteuert von der Kamera:

```bash
chromium-browser --kiosk --noerrdialogs "http://localhost:8000/augen/?quelle=http://localhost:8081/gesicht.json"
```
(Die Seite liefert der Viewer-Webserver auf Port 8000 aus, siehe `viewer/README.md`; den Ordner
`augen/` dafür mit nach `~/pib-viewer/` kopieren.)
