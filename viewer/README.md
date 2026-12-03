# pib 4 Viewer

3D-Ansicht von pib im Browser (three.js), steuerbar über ROS 2. Die Winkel sind dieselben
wie in Cerebra (Grad, −90 … +90). Ziel ist entweder der Webots-Zwilling oder der echte pib.

| Datei | Zweck |
| --- | --- |
| `index.html`, `viewer.js` | die Seite: 3D-Szene, Regler, rosbridge |
| `modell/pib4.json` | Aufbau von pib: Körper, Gelenke, 3D-Teile (aus dem Zwilling) |
| `modell/zuordnung.json` | Cerebra-Motor → Gelenke im Modell, mit Drehrichtung |
| `modell_erzeugen.py` | erzeugt die beiden JSON-Dateien neu aus `protos/pib_original.proto` und `pib_gelenke.py` |

Die 3D-Teile (STL) liegen in `protos/resources/` und werden von dort geladen.

## Starten

Im Repo-Ordner (nicht in `viewer/`), weil die Seite die STL-Dateien aus `protos/` lädt:

```powershell
python -m http.server 8000
```

Dann im Browser: `http://localhost:8000/viewer/`

Die Seite muss so lokal laufen. Über GitHub Pages (https) würde der Browser die
unverschlüsselte Verbindung zu rosbridge (`ws://`) blockieren. Chrome fragt beim ersten
Verbinden eventuell, ob die Seite auf Geräte im lokalen Netzwerk zugreifen darf → erlauben.

Ohne Verbindung funktioniert die Seite als reine 3D-Ansicht: Regler bewegen, Posen anschauen.

## Mit dem Zwilling

1. Zwilling starten wie in [Anleitung 2](../docs/02-pib-simulation-ros2-wsl.md).
2. In einem zweiten WSL-Fenster rosbridge starten (einmalig installieren, ca. 10 MB:
   `sudo apt install ros-jazzy-rosbridge-suite`):
   ```bash
   source /opt/ros/jazzy/setup.bash
   ros2 launch rosbridge_server rosbridge_websocket_launch.xml
   ```
3. Im Viewer: Ziel „Zwilling“, Adresse `ws://localhost:9090`, **Verbinden**, dann **Senden** anhaken.

Der Viewer rechnet die Cerebra-Winkel in die Drehrichtungen des Zwillings um
(`pib_gelenke.py`) und schickt sie auf `/joint_trajectory`. Gleiche Regler-Stellung =
gleiche Pose am echten pib und im Zwilling.

## Mit dem echten pib

1. Ziel „Echter pib“, Adresse `ws://pib.local:9090` (oder die IP des Pi). rosbridge läuft auf
   dem pib bereits, Cerebra benutzt es auch.
2. **Einheit:** Neue pib-backends (ab Oktober 2026) erwarten Radiant, ältere Hundertstel Grad.
   Mit **Radiant** anfangen und einen Regler um ca. 10° bewegen. Bewegt sich pib kaum, ist das
   Backend älter → auf „Hundertstel Grad“ umstellen. Nicht umgekehrt anfangen: Hundertstel Grad
   an ein neues Backend geschickt wären riesige Winkel.
3. **Senden** anhaken (Sicherheitsabfrage bestätigen). Befehle gehen erst beim Loslassen eines
   Reglers raus, über den Dienst `/apply_joint_trajectory` – wie bei Cerebra.

**Mitlesen** zeigt Bewegungen, die andere auslösen (Cerebra, pib-sdk-Skripte), sobald das
pib-backend sie auf `/joint_trajectory` meldet. Das Protokoll unten listet jede Nachricht.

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
die Drehrichtungen in `pib_gelenke.py` darauf beruhen.

## Grenzen

- **Rechter Arm:** Drehrichtungen am echten pib geprüft (03.12.2026).
  **Linker Arm, Kopf, Finger:** noch nicht geprüft (im Viewer markiert). Der linke Arm ist als
  Spiegelbild des rechten angenommen.
- Finger: Cerebra −90 (offen) … +90 (zu) wird im Modell auf 0 … 90° Beugung abgebildet.
- Ellbogen-Nullpunkt evtl. 10–20° verschoben, Handgelenk hat am echten pib Spiel – beides
  klärt die Marker-Kalibrierung.
- Das Modell stammt aus isentos Zwilling: Handfläche ca. 0,5–1 cm kleiner als beim gedruckten
  pib 4, der Block unter dem Rumpf ist höher als der echte Sockel.

## Nach Änderungen am Zwilling oder an `pib_gelenke.py`

```powershell
python viewer/modell_erzeugen.py
```
