# pib 4 Viewer

3D-Ansicht von pib im Browser (three.js), steuerbar über ROS 2. Gestaltet wie die Lernsituationen
(Maschinen-Terminal-Design aus „KI-Agenten – Geschirr für den Kern“, Schalter hell/dunkel, Schullogo). Die Winkel sind dieselben
wie in Cerebra (Grad, −90 … +90). Ziel ist entweder der Webots-Zwilling oder der echte pib.

**Hand ziehen:** Hand anklicken und mit der Maus an eine Stelle ziehen – Schulter, Oberarm,
Ellbogen und Unterarm stellen sich von selbst ein (inverse Kinematik). Mausrad während des
Ziehens schiebt die Hand näher heran oder weiter weg. Mit „Handausrichtung beibehalten“ dreht
auch das Handgelenk mit, sodass die Hand gleich ausgerichtet bleibt. Ragt der Arm in Rumpf oder
Kopf, erscheint eine rote Warnung und Senden ist gesperrt.

**Finger:** Links und rechts vom Modell zeigt je ein kleines Fenster eine Hand, von der Handfläche aus
gesehen (Finger nach oben; die Kamera folgt der Hand). Einen Finger anfassen und ziehen – der angefasste
Punkt folgt der Maus, der Finger beugt bzw. streckt sich. Beim Daumen bewegen sich beide Motoren
(beugen und zur Handfläche drehen). „Pose senden“ schickt auch die Finger. Drehrichtungen der
Fingermotoren am echten pib noch ungeprüft.

**Kopf ziehen:** Kopf anklicken und ziehen – er dreht und neigt sich so, dass der angefasste
Punkt dem Mauszeiger folgt (zieht man weit weg, „schaut“ pib in diese Richtung). „Pose senden“
schickt Arme und Kopf. Drehrichtung von turn_head_motor aus der Kalibrierung vom 04.12.2026 (dreht andersherum als im Zwilling).

| Datei | Zweck |
| --- | --- |
| `index.html`, `viewer.js` | die Seite: 3D-Szene, Hand ziehen, Regler, rosbridge |
| `lib/` | three.js 0.170, OrbitControls, STLLoader, roslib 1.4.1, `farbschema.js` (hell/dunkel wie in den Lernsituationen) – lokal, damit es ohne Internet läuft |
| `img/` | Schullogo (alle Rechte bei der Jakob-Preh-Schule), Favicon |
| `modell/pib4.json` | Aufbau von pib: Körper, Gelenke, 3D-Teile (aus dem Zwilling) |
| `modell/zuordnung.json` | Cerebra-Motor → Gelenke im Modell, mit Drehrichtung |
| `uebergabe.js` | Würfel hinhalten: rechnet das gelernte Netz nach und steuert damit den rechten Arm |
| `modell/uebergabe_netz.json` | Gewichte des Netzes (aus `werkzeuge/netz_exportieren.py`) |
| `modell_erzeugen.py` | erzeugt die beiden JSON-Dateien neu aus `protos/pib_original.proto` und `gemeinsam/pib_gelenke.py` |

Die 3D-Teile (STL) liegen in `protos/resources/` und werden von dort geladen.

## Starten

Im Repo-Ordner (nicht in `viewer/`), weil die Seite die STL-Dateien aus `protos/` lädt:

```powershell
python -m http.server 8000
```

Dann im Browser: `http://localhost:8000/viewer/`

**Online (GitHub Pages):** <https://flowthetensor.github.io/pib-reinforced/viewer/> – zum Anschauen und
Ausprobieren ohne Installation, auch mit dem Zwilling auf demselben Rechner (`ws://localhost:9090` erlaubt
der Browser). Den **echten pib** erreicht die Online-Seite nicht: Über https blockiert der Browser
unverschlüsselte Verbindungen (`ws://pib.local:9090`). Dafür den Viewer lokal oder vom pib aus öffnen (unten).
Einrichtung: Repo-Einstellungen → Pages → „Deploy from a branch“, `main`, Ordner `/ (root)`. Die Datei
`.nojekyll` im Repo sorgt dafür, dass GitHub alle Dateien unverändert ausliefert; `index.html` im Repo-Ordner
leitet auf `viewer/` weiter. Chrome fragt beim ersten
Verbinden eventuell, ob die Seite auf Geräte im lokalen Netzwerk zugreifen darf → erlauben.

Ohne Verbindung funktioniert die Seite als reine 3D-Ansicht: Regler bewegen, Posen anschauen.

## Augen auf pibs Bildschirm

Wie auf dem echten pib zeigt der Bildschirm im Gesicht zwei Augen. Sie folgen dem Mauszeiger, blinzeln und
haben dieselben Lider wie die Augen-Seite (gemeinsamer Code in `augen/lider.js`). Unter „Hand und Kopf
ziehen“ lassen sie sich ausschalten, die **Stimmung** ist wählbar: neutral, freundlich, müde, skeptisch,
erstaunt. In der Konsole: `pib.gesicht.stimmung = "skeptisch"`.

## Würfel hinhalten (gelerntes Netz)

Feld **Würfel übergeben (gelernt)**: **Würfel hinhalten** zeigt einen 7-cm-Würfel in einer Menschenhand vor
pibs rechter Hand. Mit der Maus lässt er sich verschieben – nur im rot getönten Bereich (15 cm um die
Handfläche), denn nur dort hat pib geübt. **Übergabe starten**: Ab jetzt steuert das in Webots trainierte Netz
den Arm, alle 64 ms ein Schritt wie im Training. Die Balken zeigen, was das Netz gerade tut (6 Gelenke + Griff).

- Das Netz (23 → 256 → 256 → 7) wird im Browser selbst nachgerechnet (`netzRechnen()` in `uebergabe.js`,
  ohne Bibliothek). Beim Laden prüft ein Selbsttest, dass dieselbe Eingabe dieselbe Aktion ergibt wie in Python.
- **Servos hängen durch:** Wie im Training gibt jedes Gelenk unter dem Gewicht des Arms nach (Last ÷
  Steifigkeit, dazu ±1,5° Spiel, je Versuch zufällig). Das Netz kennt den Durchhang nicht, es sieht nur Hand
  und Würfel – und gleicht ihn trotzdem aus. Ohne Haken ist der Arm ideal steif; das hat pib nie geübt.
- Vereinfachungen gegenüber Webots (keine Physik im Browser): Der Mensch hält den Würfel starr; er lässt los,
  wenn der Griff ≥ 60 % ist und der Würfel höchstens 4,5 cm von der Auflagestelle entfernt ist; danach haftet
  der Würfel an der Hand und fällt, wenn pib die Hand öffnet. Finger gehen durch den Würfel hindurch.
- Erfolgsquote im Browser (automatischer Test, je 40 zufällige Würfelstellen): mit Durchhang 25 von 40,
  ohne Durchhang 22 von 40 – also etwas schlechter als in Webots (8 von 10), vermutlich weil der Würfel hier
  nicht nachgibt, wenn die Hand dagegen stößt, und weil Loslassen anders erkannt wird.
- Neues Netz nach weiterem Training: `python werkzeuge/netz_exportieren.py checkpoints/<name>.zip`.

## Mit dem Zwilling

1. Zwilling starten wie in [Anleitung 2](../docs/02-pib-simulation-ros2-wsl.md).
2. In einem zweiten WSL-Fenster rosbridge starten (einmalig installieren, ca. 10 MB:
   `sudo apt install ros-jazzy-rosbridge-suite`):
   ```bash
   source /opt/ros/jazzy/setup.bash
   ros2 launch rosbridge_server rosbridge_websocket_launch.xml
   ```
3. Im Viewer: Ziel „Zwilling“, Adresse `ws://localhost:9090`, **Verbinden**, Pose einstellen, **Pose senden**.

Der Viewer rechnet die Cerebra-Winkel in die Drehrichtungen des Zwillings um
(`gemeinsam/pib_gelenke.py`) und schickt sie auf `/joint_trajectory`. Gleiche Regler-Stellung =
gleiche Pose am echten pib und im Zwilling.

## Mit dem echten pib

1. Ziel „Echter pib“, Adresse `ws://pib.local:9090` (oder die IP des Pi). rosbridge läuft auf
   dem pib bereits, Cerebra benutzt es auch. Läuft der Viewer auf dem pib selbst (siehe unten),
   ist beides schon voreingestellt.
2. **Einheit:** Getestet wird ab 06.12.2026 mit pib 4 Edu und pib-backend/Cerebra **v0.7.19** – dort
   „Radiant“ (Standard, wie pib-sdk). „Hundertstel Grad“ nur für ältere Installationen bis v0.7.2
   (z. B. elbow 5500 = 55°).
3. Pose im Viewer einstellen (Hand ziehen oder Regler), dann **Pose senden**. pib fährt von der
   zuletzt gesendeten Pose aus weich in Zwischenschritten (ca. 3° je Schritt) hin, alle Gelenke
   kommen gleichzeitig an. Vorher prüft der Viewer auch den Weg: führt eine Zwischenstellung durch
   Rumpf oder Kopf, wird nichts gesendet. **Tempo** = Grad pro Sekunde des Gelenks, das am weitesten fährt.
4. **Automatisch senden** schickt die Pose nach jedem Loslassen der Maus bzw. eines Reglers
   (Sicherheitsabfrage). Bequem, aber erst nutzen, wenn man dem Modell vertraut.

Wo steht pib gerade? Mit **Mitlesen** (Standard: an) abonniert der Viewer das ROS-2-Topic
`/joint_states` (pib-backend ab v0.7). Darauf meldet das Backend laufend die Stellung aller Gelenke in
Radiant – egal ob Cerebra, unsere Kalibrierung oder ein Programm sie befohlen hat. Genauso macht es
isentos 3D-Ansicht in Cerebra. Übernommen wird nur, was sich ändert; eigene, noch nicht gesendete
Reglerstellungen bleiben so lange stehen. Grenze: Es sind die **befohlenen** Winkel – die Tinkerforge-
Servos des pib 4 melden ihre echte Lage nicht zurück, Durchhang sieht man also nicht (dafür gibt es die
Kamera-Kalibrierung). Ohne Mitlesen oder mit altem Backend nimmt der Viewer beim Laden die **Grundpose**
an und merkt sich, was er selbst gesendet hat.

Die Kollisionsprüfung ist eine Näherung: Rumpf und Kopf als Quader mit 1 cm Rand, nur Ellbogen,
Unterarm und Hand werden geprüft (nicht Finger, nicht Arm gegen Arm). Der echte Arm weicht vom
Modell um 1–3 cm ab (Kalibrierung, schwacher Schulter-Servo) – also Abstand lassen.

Zusätzlich liest der Viewer weiter `/joint_trajectory` mit (ältere Backends melden Befehle nur dort).
Das Protokoll unten listet die Änderungen.

## Viewer auf dem pib laufen lassen

Dann reicht im Unterricht ein Browser: `http://pib.local:8000/viewer/` – von jedem Rechner,
Tablet oder Handy im selben Netz, ohne Installation. Der Pi liefert nur Dateien aus, gerechnet
wird im Browser.

1. Repo auf dem Pi (falls noch nicht da, siehe `kamera/README.md`):
   ```bash
   cd ~ && git clone https://github.com/FlowTheTensor/pib-reinforced.git
   ```
2. Probelauf auf dem Pi – der Webserver läuft im Repo-Ordner (Viewer und Augen-Seite zugleich):
   ```bash
   cd ~/pib-reinforced && python3 -m http.server 8000
   ```
   Im Browser `http://pib.local:8000/viewer/` öffnen. Ziel steht dann schon auf „Echter pib“ mit
   der Adresse des Pi.
3. Dauerhaft (startet mit dem Pi):
   ```bash
   sudo tee /etc/systemd/system/pib-viewer.service > /dev/null <<'EOT'
   [Unit]
   Description=pib Viewer (Webseite auf Port 8000)
   After=network.target

   [Service]
   User=pib
   WorkingDirectory=/home/pib/pib-reinforced
   ExecStart=/usr/bin/python3 -m http.server 8000
   Restart=on-failure

   [Install]
   WantedBy=multi-user.target
   EOT
   sudo systemctl enable --now pib-viewer
   ```
   Abschalten: `sudo systemctl disable --now pib-viewer`. Aktualisieren: `cd ~/pib-reinforced && git pull`,
   dann im Browser neu laden (Strg+F5). War der Dienst schon mit dem alten Ordner `~/pib-viewer`
   eingerichtet: Schritt 3 einfach noch einmal ausführen, dann `sudo systemctl daemon-reload` und
   `sudo systemctl restart pib-viewer`; `~/pib-viewer` kann danach weg.

Hinweis: Jeder im Netz, der die Seite öffnet, kann pib bewegen – genau wie mit Cerebra.

## Mit pib-sdk steuern, im Viewer zuschauen

```python
from pib_sdk.robot import Robot

with Robot(host="pib.local") as robot:
    robot.write.move("elbow_right", 30)      # Grad, wie in Cerebra
```

pib-sdk schickt seit Oktober 2026 Radiant. Bei einem älteren pib-backend (z. B. Installation
von Januar 2026) bewegt sich pib damit kaum – dann pib-backend aktualisieren.

Achtung: `robot.write.set(..., default=True)` setzt die Motoreinstellungen auf Werkseinstellung
zurück – dabei geht z. B. die Invertierung von `elbow_right` verloren. Nicht benutzen, solange
die Drehrichtungen in `gemeinsam/pib_gelenke.py` darauf beruhen.

## Grenzen

- **Rechter Arm:** Drehrichtungen am echten pib geprüft (03.12.2026).
  **Linker Arm:** Grundpose wie rechts (shoulder_vertical −90, shoulder_horizontal −90, elbow 55). Regel: Die
  Servos drehen auf beiden Seiten gleich, gespiegelt wird nur über die Invertierungen in Cerebra – Schulter und
  Ellbogen verhalten sich gespiegelt, Oberarm, Unterarm und Handgelenk nicht (am echten pib geprüft am
  04.12.2026, Handgelenk noch nach der Regel angenommen).
  **Kopf, Finger:** noch nicht geprüft (im Viewer markiert).
- Finger: Cerebra −90 (offen) … +90 (zu) wird im Modell auf 0 … 90° Beugung abgebildet.
- Ellbogen-Nullpunkt evtl. 10–20° verschoben, Handgelenk hat am echten pib Spiel – beides
  klärt die Marker-Kalibrierung.
- Das Modell stammt aus isentos Zwilling: Handfläche ca. 0,5–1 cm kleiner als beim gedruckten
  pib 4, der Block unter dem Rumpf ist höher als der echte Sockel.

## Nach Änderungen am Zwilling oder an `gemeinsam/pib_gelenke.py`

```powershell
python viewer/modell_erzeugen.py
```
