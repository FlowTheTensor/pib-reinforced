# Kamera (OAK-D Lite) – eigene Pipeline

Erster Schritt: die ArUco-Marker auf pibs Handrücken erkennen und ihre Lage messen.
Später kommen Würfel (Farbflächen + Tiefe) und die Kalibrierung dazu.

| Datei | Zweck |
| --- | --- |
| `marker_live.py` | Marker erkennen, Lage relativ zur Kamera, Livebild im Browser |
| `kalibrierung_aufnehmen.py` | beide Arme nacheinander durch je 15 Haltungen fahren, zum Schluss beide Hände zugleich; Kopf folgt der Hand, Marker messen |
| `kamera_container.py` | hält den isento-Kamera-Container an und startet ihn danach wieder (von den anderen Skripten benutzt) |
| `personen_folgen.py` | Personen erkennen (Netz läuft auf der OAK), Kopf der nächsten Person für die Augen melden |

## Einmalig auf dem Raspberry Pi einrichten

Die vollständige Einrichtung eines frischen pib (inkl. Docker-Rechte und Augen-Autostart) steht in der
[Haupt-README](../README.md#auf-dem-echten-pib-einrichten-frischer-raspberry-pi). Kurz:

Per SSH auf den Pi (`ssh pib@pib.local`, Passwort wie bei der isento-Installation).

Alles liegt in einem Ordner: dem Repo `~/pib-reinforced`, auch die Python-Umgebung.

1. **Repo holen** (später aktualisieren mit `cd ~/pib-reinforced && git pull`):
   ```bash
   cd ~ && git clone https://github.com/FlowTheTensor/pib-reinforced.git
   ```
2. **Python-Umgebung im Repo** (Raspberry Pi OS lässt `pip` nur in einer eigenen Umgebung zu; der
   Ordner `.venv` wird von git ignoriert):
   ```bash
   cd ~/pib-reinforced
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r kamera/requirements.txt
   ```
3. **USB-Rechte für die OAK** (sonst findet ein normaler Benutzer die Kamera nicht):
   ```bash
   echo 'SUBSYSTEM=="usb", ATTRS{idVendor}=="03e7", MODE="0666"' | sudo tee /etc/udev/rules.d/80-movidius.rules
   sudo udevadm control --reload-rules && sudo udevadm trigger
   ```
   Danach die Kamera einmal kurz ab- und wieder anstecken (oder den Pi neu starten).

## Starten

1. **isento-Kamera-Container:** Er belegt die Kamera, und die OAK kann nur von einem Programm gleichzeitig
   benutzt werden. Unsere Skripte (`marker_live.py`, `kalibrierung_aufnehmen.py`, `personen_folgen.py`)
   halten ihn deshalb beim Start selbst an und starten ihn beim Beenden wieder – auch nach Strg+C oder
   wenn die SSH-Verbindung abreißt. Gefunden wird jeder laufende Container mit „ros-camera“ im Namen (seit v0.7: `pib-backend-ros-camera-1`,
   vorher `multirepo-ros-camera-1`). Bestimmter Name: `--container <name>`, gar nicht anfassen: `--container ""`.
   Damit das ohne sudo geht, einmalig: `sudo usermod -aG docker $USER` (danach neu anmelden).
2. **Skript starten:**
   ```bash
   cd ~/pib-reinforced && source .venv/bin/activate
   cd kamera && python marker_live.py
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

Ein Durchgang kalibriert **beide Arme**: erst 15 Haltungen rechts (`posen_rechts.json`, Marker-ID 0),
dann 15 links (`posen_links.json`, Marker-ID 1) – der jeweils andere Arm hängt dabei in der Grundpose –
und zum Schluss 4 Haltungen, bei denen **beide Hände gleichzeitig vor der Kamera** sind (`posen_beide.json`,
beide Marker in einem Bild; die erste kommt aus der Grundpose, die übrigen direkt nacheinander – beide Arme
und der Kopf in **einem** Befehl wie in Cerebra, die Arme bleiben im Zwilling mindestens 5 cm auseinander, auch
auf dem Weg). Der Kopf ist je Haltung so geplant, dass der Marker in der Bildmitte liegt; nur die Kopfwinkel
neu berechnen (Armhaltungen bleiben): `posen_erzeugen.py --seite rechts|links|beide --kopf-neu`. Erzeugt mit `kalibrierung/posen_erzeugen.py --seite rechts|links|beide`.
Geprüft wurde im Zwilling: Marker im Blickfeld und höchstens 55° schräg zur Kamera, kein Kontakt mit Rumpf oder Kopf – auch nicht
auf dem Weg von einer Haltung zur nächsten.

**Zügig wie in Cerebra:** Jeder Motor bekommt genau einen Befehl mit dem Zielwinkel und fährt mit voller
Geschwindigkeit hin. (Früher wurde die Bewegung in 10 Zwischenziele je Sekunde zerlegt. Das pib-backend
kam mit den vielen Befehlen nicht nach – im Terminal standen lauter „Timeout“-Meldungen –, die Servos
fuhren jedes Zwischenziel einzeln an und bremsten wieder: langsam, abgehackt, der Roboter schaukelte.
Diese Fahrweise gibt es noch mit `--sanft`.) Danach wird nur so lange
gewartet, bis die Markerlage ruhig ist (meist unter 1 s, höchstens `--warten` Sekunden), und 15 Bilder
je Haltung reichen (Streuung meist unter 1 mm).

**Marker in die Bildmitte:** Ist der Marker gefunden, holt pib ihn mit dem Kopf in die Bildmitte (±8° seitlich,
±6° senkrecht) – am Bildrand wäre er bei der kleinsten Bewegung wieder weg. Die Drehrichtungen prüft das Skript
dabei selbst. Die Hälfte der Korrektur wird je Arm gemerkt, so starten die nächsten Haltungen schon zentraler.

**Der Kopf folgt der Hand:** Zu jeder Haltung gehört eine Kopfstellung (drehen ±35°, neigen −25…+35°),
die den Marker in die Bildmitte holt. Arm und Kopf fahren gleichzeitig. So sind auch Haltungen weit außen möglich, und die Kalibrierung wird genauer
(Probe mit erfundenen Fehlern: Versätze auf 0,1–0,3° genau statt ca. 1° mit geradem Kopf). Sieht pib
den Marker nach der Fahrt nicht, sucht er sofort mit dem Kopf: zuerst dort, wo der Marker während der
Fahrt zuletzt zu sehen war, dann in kleinen Schritten nach unten und zur Seite des Arms (die echte Hand
hängt eher tiefer als im Modell), nach oben erst zum Schluss und merkt sich
je Arm (nach jedem Suchschritt: kurz ausschwingen lassen, erste Bilder verwerfen, dann 4 frische Bilder
prüfen – so passt die Suche zur Geschwindigkeit der Markererkennung), wie weit er nachstellen musste – die nächsten Haltungen dieser Seite starten gleich so.

1. pib in Cerebra in die **Grundpose** bringen (Arme hängen), Kopf gerade. Das Skript zeigt vor dem
   Start die erwarteten Cerebra-Werte – bitte vergleichen (links wie rechts: shoulder_vertical −90,
   shoulder_horizontal −90, elbow 55). Stimmt das nicht, abbrechen – sonst fährt der Arm falsch.
2. Auf dem Pi (per SSH; den Kamera-Container hält das Skript selbst an):
   ```bash
   cd ~/pib-reinforced && source .venv/bin/activate
   cd kamera
   python kalibrierung_aufnehmen.py                  # beide Arme + beide Hände zugleich
   python kalibrierung_aufnehmen.py --seite links    # nur ein Arm
   ```
   Mit `--video` entsteht im Messordner zusätzlich `kamera.mp4`: das Kamerabild aus pibs Sicht mit
   eingezeichneten Markern, 640×480, in Echtzeit (für ein Promo-Video/GIF; sonst aus). Vom Pi holen:
   `scp pib@<pi-adresse>:~/pib-reinforced/kamera/messung_*/kamera.mp4 .`
   Die tatsächliche Kopfstellung wird je Haltung mitgespeichert und eingerechnet.
   Mit `--sprechen` sagt pib an, was er tut („Haltung 3.“, „Hand gefunden.“) – über isentos Sprachausgabe
   (Dienst `/play_audio_from_speech`, lokale Stimme Supertone). Standardmäßig aus: am echten pib kamen die
   Ansagen stark verzögert (07.12.2026). Männerstimme mit `--stimme Male`.
3. Die Haltungen laufen automatisch nacheinander, 0,5 s Pause dazwischen (`--pause`). Danebenstehen!
   **Not-Halt:** Enter im Terminal oder der rote Knopf im Livebild → kein einziger Befehl mehr, pib bleibt
   stehen, wo er ist (eine gerade laufende Servobewegung endet noch, unter 1 s). Danach in Cerebra
   zurückstellen. Strg+C bricht dagegen ab und fährt zurück in die Grundpose. Nicht verwechseln mit einem
   Not-Halt (Netzstecker ziehen): Dann sind die Motoren stromlos und die Arme fallen herunter. Mit `--schrittweise` fragt das Skript wie früher vor jeder Haltung nach
   (Enter = anfahren, `s` = überspringen, `q` = abbrechen; Not-Halt dann nur über das Livebild).
4. Livebild nebenbei: `http://pib.local:8080`. Pibs Augen schauen dabei auf die Hand, wenn sie mit
   `augen/kiosk_einrichten.sh` eingerichtet sind (starten dann beim Hochfahren von selbst).
   Dazu Mimik: beim Fahren und Suchen manchmal angestrengt, Hand gefunden → erstaunt, nicht gesehen → skeptisch,
   am Ende freundlich (Feld `stimmung` in `/gesicht.json`, gesetzt mit `marker_live.stimmung_setzen`).
   Tipp für SSH: In `tmux` starten (`tmux new -s kal`), dann läuft die Kalibrierung weiter, auch wenn die
   Verbindung abreißt; wieder verbinden mit `tmux attach -t kal`. Ohne tmux bricht das Skript beim
   Verbindungsabbruch ab, fährt in die Grundpose und startet den Kamera-Container wieder.
5. Ergebnis liegt neben dem Skript in `messung_<datum>_<seite>/` (`messung.json` + ein Bild je Haltung),
   also in `~/pib-reinforced/kamera/` (von git ignoriert).
   Auf den PC holen und auswerten (die Seite steht in der Datei):
   ```powershell
   scp -r pib@pib.local:~/pib-reinforced/kamera/messung_<datum>_<seite> kamera\
   python kalibrierung\auswerten.py kamera\messung_<datum>_beide\messung.json --skala
   ```

Einheit und Software-Stand: Getestet wird ab 06.12.2026 nur noch mit pib 4 Edu und pib-backend/Cerebra
**v0.7.19** – diese erwarten Radiant (`--einheit rad`). Das ist seit 06.12.2026 auch der Standard im Skript (alte
Installationen bis v0.7.2: `--einheit centi`).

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
# auf dem Pi (Kamera-Container vorher stoppen):
cd ~/pib-reinforced && source .venv/bin/activate
cd kamera && python personen_folgen.py
```

- Livebild mit Kästen: `http://pib.local:8081` (rot = wird angeschaut, Punkt = Kopf)
- Für die Augen: `http://pib.local:8081/gesicht.json`
- Ohne Kamera ausprobieren: `python personen_folgen.py --test` (künstliche Person läuft hin und her)
- Beim ersten Start lädt depthai das Netz aus dem Internet und speichert es zwischen.
- **Kopf mitdrehen:** `python personen_folgen.py --kopf` – pibs Kopf dreht und neigt sich, bis die Person in
  der Bildmitte ist (`kopf_folgen.py`: Regelkreis mit Vorhersage – rechnet mit, wo der Kopf gerade wirklich
  steht (Servomodell, Bildverzögerung), schätzt, wie schnell die Person sich bewegt, und zielt 0,3 s voraus;
  Sprünge der Erkennung werden ignoriert; ist sie kurz weg, dreht er 0,5 s in ihre Richtung weiter; alle 0,25 s,
  Kopf ±45° drehen, −20…+30° neigen, nach 5 s ohne Person zurück geradeaus). Braucht rosbridge (läuft auf
  pib) und den **Motorstrom** („motor current“ in Cerebra – sonst nimmt pib die Befehle an, bewegt sich aber
  nicht). Wie schnell der Kopf höchstens dreht, stellt man in Cerebra bei den Kopfmotoren ein (velocity); pendelt er,
  `VERSTAERKUNG` oder `SERVO_GRAD_S` in `kopf_folgen.py` verkleinern.

### Mona-Lisa-Effekt

Gemalte Augen auf einem flachen Bildschirm, die geradeaus schauen, wirken für **jeden** Betrachter so, als
würden sie ihn ansehen – egal, wo er steht (wie bei der Mona Lisa). Drehen die Augen sich wirklich zur Person
hin, z. B. 10° nach oben, weil ihr Kopf höher ist als die Kamera, sieht sie die Augen 10° über sich
hinwegschauen. Am echten pib: Kopf 30–45 cm über der Kameraachse gemessen (stimmt), Augen schauten genau
dorthin – und wirkten trotzdem, als schauten sie über den Kopf. Deshalb folgen die Augen der angeschauten
Person nur zu einem Viertel (`--blick-anteil 0.25`; 0 = immer geradeaus, 1 = voll). Den Rest übernimmt der
Kopf (`--kopf`). Bei der Hand während der Kalibrierung gibt es keinen Betrachter – dort schauen die Augen voll hin.

### Blick kalibrieren

Schauen die Augen dann noch über den Kopf hinweg (oder darunter), stimmt die Höhe des Blickziels nicht. Zwei Ursachen
überlagern sich: Kamera und Augen sitzen nicht auf gleicher Höhe (feste Höhe **a**), und die Kamera sitzt
etwas schräg im Kopf (Fehler wächst mit dem Abstand, Anteil **b**). Die Korrektur ist deshalb eine Gerade:
`korrektur = a + b · abstand` – mit zwei Abständen lassen sich beide Teile trennen (lineare Regression!).

```bash
python personen_folgen.py --blick-kalibrieren      # gern zusammen mit --kopf
```

1. In ca. **1 m** vor pib stellen und ihm in die Augen schauen.
2. Im Terminal mit **Pfeil hoch/runter** (oder `w`/`s`) den Blick in 1-cm-Schritten verschieben, bis pib dir
   in die Augen schaut, dann **Enter**.
3. Dasselbe in ca. **2,5 m** (gern noch ein dritter Abstand), dann **`f`** = fertig.

Gespeichert in `kamera/blick_kalibrierung.json` (nicht im Repo, gilt für diesen pib) und bei jedem Start
geladen. Die Korrektur steckt schon in `gesicht.json`, die Augen-Seite braucht nichts Neues.

Augen im Vollbild auf pibs Bildschirm, gesteuert von der Kamera:

```bash
chromium-browser --kiosk --noerrdialogs "http://localhost:8000/augen/?quelle=http://localhost:8080/gesicht.json,http://localhost:8081/gesicht.json"
```
(Die Seite liefert der Webserver auf Port 8000 aus dem Repo-Ordner aus, siehe `viewer/README.md`.)
