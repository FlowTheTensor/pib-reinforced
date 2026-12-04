# Kamera (OAK-D Lite) – eigene Pipeline

Erster Schritt: die ArUco-Marker auf pibs Handrücken erkennen und ihre Lage messen.
Später kommen Würfel (Farbflächen + Tiefe) und die Kalibrierung dazu.

| Datei | Zweck |
| --- | --- |
| `marker_live.py` | Marker erkennen, Lage relativ zur Kamera, Livebild im Browser |
| `kalibrierung_aufnehmen.py` | einen Arm (rechts oder links) automatisch durch 15 Haltungen fahren, Kopf folgt der Hand, Marker messen |
| `personen_folgen.py` | Personen erkennen (Netz läuft auf der OAK), Kopf der nächsten Person für die Augen melden |

## Einmalig auf dem Raspberry Pi einrichten

Per SSH auf den Pi (`ssh pib@pib.local`, Passwort wie bei der isento-Installation).

1. **Ordner und Python-Umgebung** (auf dem Pi ist eine eigene Umgebung nötig, Raspberry Pi OS
   lässt `pip` sonst nicht zu):
   ```bash
   mkdir -p ~/pib-kamera && cd ~/pib-kamera
   python3 -m venv venv
   source venv/bin/activate
   pip install depthai opencv-python-headless numpy roslibpy     # oder: pip install -r kamera/requirements.txt
   ```
2. **USB-Rechte für die OAK** (sonst findet ein normaler Benutzer die Kamera nicht):
   ```bash
   echo 'SUBSYSTEM=="usb", ATTRS{idVendor}=="03e7", MODE="0666"' | sudo tee /etc/udev/rules.d/80-movidius.rules
   sudo udevadm control --reload-rules && sudo udevadm trigger
   ```
   Danach die Kamera einmal kurz ab- und wieder anstecken (oder den Pi neu starten).
3. **Skripte auf den Pi holen** – am einfachsten als git-Clone (einmalig, auf dem Pi):
   ```bash
   cd ~ && git clone https://github.com/FlowTheTensor/pib-reinforced.git
   ```
   Später aktualisieren mit `cd ~/pib-reinforced && git pull`. Gestartet wird dann aus
   `~/pib-reinforced/kamera/` (die venv bleibt in `~/pib-kamera/venv`), die Haltungen findet das
   Skript selbst unter `kalibrierung/`.
   Alternativ vom PC aus im Repo-Ordner kopieren:
   ```powershell
   scp kamera\marker_live.py kamera\kalibrierung_aufnehmen.py kalibrierung\posen_rechts.json kalibrierung\posen_links.json pib@pib.local:~/pib-kamera/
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

Für jeden Arm gibt es 15 Haltungen: `posen_rechts.json` (Marker-ID 0) und `posen_links.json`
(Marker-ID 1). Ausgesucht hat sie `kalibrierung/posen_erzeugen.py` (`--seite links|rechts`) im Zwilling:
Marker im Blickfeld und höchstens 55° schräg zur Kamera, kein Kontakt mit Rumpf oder Kopf – auch nicht
auf dem Weg von einer Haltung zur nächsten.

**Der Kopf folgt der Hand:** Zu jeder Haltung gehört eine Kopfstellung (drehen ±35°, neigen −25…+35°),
die den Marker in die Bildmitte holt. Arm und Kopf fahren gleichzeitig, in kleinen Schritten, damit alle
Gelenke zusammen ankommen. So sind auch Haltungen weit außen möglich, und die Kalibrierung wird genauer
(Probe mit erfundenen Fehlern: Versätze auf 0,1–0,3° genau statt ca. 1° mit geradem Kopf). Die
Drehrichtung von turn_head_motor ist am echten pib noch nicht geprüft: Sieht pib den Marker bei der
ersten seitlichen Kopfstellung nicht, probiert das Skript die Gegenrichtung und merkt sie sich.

1. pib in Cerebra in die **Grundpose** bringen (Arme hängen), Kopf gerade. Das Skript zeigt vor dem
   Start die erwarteten Cerebra-Werte – **beim linken Arm unbedingt vergleichen** (hergeleitet aus
   den Cerebra-Einstellungen: shoulder_vertical_left 90, shoulder_horizontal_left 90, elbow_left −55).
   Stimmt das nicht, abbrechen – sonst fährt der Arm falsch.
2. Kamera-Container stoppen (siehe oben), dann auf dem Pi:
   ```bash
   source ~/pib-kamera/venv/bin/activate
   cd ~/pib-reinforced/kamera        # bzw. ~/pib-kamera, wenn per scp kopiert
   python kalibrierung_aufnehmen.py                  # rechter Arm
   python kalibrierung_aufnehmen.py --seite links    # linker Arm
   ```
   Ist der Marker trotzdem nicht im Bild, sucht pib ihn mit dem Kopf (kleine Schritte); die
   tatsächliche Kopfstellung wird mitgespeichert und in der Auswertung eingerechnet.
3. Vor jeder Haltung fragt das Skript nach (Enter = anfahren, `q` = abbrechen). Beim ersten
   Durchgang danebenstehen und zuschauen! Strg+C bricht ab und fährt zurück in die Grundpose.
   Wenn alles passt, läuft es mit `--auto` ohne Nachfrage durch.
4. Livebild nebenbei: `http://pib.local:8080`
5. Ergebnis liegt neben dem Skript in `messung_<datum>_<seite>/` (`messung.json` + ein Bild je Haltung),
   also in `~/pib-reinforced/kamera/` bzw. `~/pib-kamera/`.
   Auf den PC holen und auswerten (die Seite steht in der Datei):
   ```powershell
   scp -r pib@pib.local:~/pib-reinforced/kamera/messung_<datum>_<seite> kamera\
   python kalibrierung\auswerten.py kamera\messung_<datum>_<seite>\messung.json --skala
   ```

Einheit: Das Skript schickt jetzt standardmäßig Hundertstel Grad (`--einheit centi`), wie das
pib-backend auf diesem pib es erwartet. Neuere Backends (ab Oktober 2026) wollen Radiant: `--einheit rad`.

Mit `--skala` schätzt die Auswertung zusätzlich, ob Gelenke weniger oder mehr drehen als befohlen
(braucht möglichst alle 15 Haltungen).

Die Auswertung bestimmt die Nullpunkt-Versätze von shoulder_horizontal, upper_arm_rotation und
elbow, die Lage von Kamera und Marker sowie die Drehrichtungen der Kopfmotoren. Probe ohne Messung:
`python kalibrierung\auswerten.py --simulieren --seite links`.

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
