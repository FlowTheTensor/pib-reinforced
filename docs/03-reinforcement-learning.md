# 3. Reinforcement Learning: pib lernt greifen

Voraussetzung: [Webots und Python unter Windows](01-webots-windows.md). WSL und ROS 2
werden hierfür nicht gebraucht.

Es gibt zwei Aufgaben. **Übergabe** ist die aktuelle (Standard in allen Skripten), **Greifen vom
Podest** die erste.

## Aufgabe Übergabe: Mensch hält den Würfel hin, pib nimmt ihn

### Wozu hier überhaupt Lernen?

Die Hand zu einem Punkt bringen, den die Kamera sieht, kann man ausrechnen (inverse Kinematik) –
dafür braucht es kein Reinforcement Learning. Aber der echte Arm fährt nicht genau dorthin: Die
Servos geben unter Last nach, die Schulter erreicht beim Heben nur 50–70 % des Befehls, am Ende des
langen Arms sind das schnell 1–3 cm (siehe Kalibrierung). Und wann man die Finger schließt, damit der
Würfel in der Hand bleibt, steht in keiner Formel. Deshalb die Arbeitsteilung:

1. Kamera + inverse Kinematik bringen die offene Hand grob vor den Würfel (kein Lernen).
2. RL lernt den Rest: die letzten Zentimeter mit einem Arm, der durchhängt, und den Griff.

### Die Umgebung (`rl/pib_uebergabe_env.py`, Welt `worlds/pib_uebergabe.wbt`)

| Teil | Umsetzung |
| --- | --- |
| Start | Hand offen, Handfläche nach oben, vor der rechten Brust; der Würfel (7 cm) schwebt 4–14 cm davor/darüber |
| Mensch | Der Würfel hängt an einer weichen Feder (eine echte Hand gibt nach) und zittert leicht. Die hautfarbene Platte zeigt die Hand. |
| Loslassen | sobald pib die Finger weit genug schließt und den Würfel mit mindestens 3 Teilen der Hand berührt |
| Erfolg | Würfel bleibt danach 3 s in pibs Hand → +15, Episode zu Ende |
| Misserfolg | Würfel fällt herunter (−5) oder Selbstkollision (−10) |
| Servomodell | Jedes Gelenk hängt um Last ÷ Steifigkeit durch (Last = Schwerkraft-Drehmoment aus der Vorwärtskinematik), Steifigkeit je Episode zufällig, Schulter am weichsten; dazu ±1,5° Spiel |
| Was pib weiß | nur seine Befehle und was die Kamera sieht: Würfel relativ zur Hand (Hand-Marker), Ausrichtung der Hand – mit Rauschen und einem festen Kamerafehler je Episode. Die wahren Gelenkwinkel kennt pib nicht. |
| Aktionen | Änderung der 6 Armgelenke + Griff (−1 offen … 1 zu) |

Belohnung (`_belohnung()`): nah an den Auflagepunkt über der Handfläche, Handfläche nach oben,
erst zugreifen wenn der Würfel da ist, nicht gegen die Hand des Menschen drücken, ruhige Bewegungen,
+1 je Schritt, solange der Würfel nach dem Loslassen in der Hand liegt.

Ehrlich bleiben: Schaumstoff und eine nachgebende Menschenhand sind schwer zu simulieren. Grob lernen
in der Simulation, am echten pib nachjustieren.

### Benutzung

Wie unten beschrieben, nur mit `worlds/pib_uebergabe.wbt`:

```powershell
& $WC --robot-name=pib rl\test_umgebung.py
& $WC --robot-name=pib rl\trainieren.py --schritte 200000
& $WC --robot-name=pib rl\abspielen.py checkpoints\uebergabe_200000.zip
```

## Aufgabe Greifen vom Podest

Vor pib steht ein Podest, darauf liegt ein Schaumstoffwürfel. pib soll die rechte Hand
so über den Würfel bringen, dass die Handfläche nach unten zeigt – die Ausgangslage zum
Zugreifen. Größe (6–10 cm), Farbe und Lage des Würfels wechseln in jeder Episode.

Ziel ist, das Gelernte auf den echten pib zu übertragen: Die Kamera erkennt den Würfel,
die gelernte Strategie führt die Hand hin. Deshalb ist die Simulation an den echten
Roboter angelehnt:

| Realismus | Umsetzung |
| --- | --- |
| Gelenkgrenzen | wie der echte pib (Schulter, Oberarm ±90°, Ellbogen −57° bis 90°, Handgelenk ±60°; Drehrichtungen siehe `gemeinsam/pib_gelenke.py`) |
| Tempo | Servos drehen mit ca. 100 °/s, Befehle ca. 15-mal pro Sekunde |
| Selbstkollision | einfache Kollisionsquader, Berührung von Rumpf, Kopf oder linkem Arm beendet die Episode |
| Umwelt | Würfel verschoben oder Podest getroffen: Strafe, Episode endet |
| Kamera | Würfelposition mit ca. 1 cm Fehler beobachtet, plus Rauschen |
| Servos | manchmal kommt ein Befehl einen Schritt später an |
| Haltung | kleine Strafe für Haltungen weit weg von der Grundhaltung |

Stufe 2 (Finger schließen, Würfel anheben) folgt.

## Inhalt

| Datei | Zweck |
| --- | --- |
| `worlds/pib_uebergabe.wbt` | Welt Übergabe: pib, Würfel in der „Menschenhand“ |
| `rl/pib_uebergabe_env.py` | Umgebung Übergabe (Servomodell, Mensch, Belohnung in `_belohnung()`) |
| `worlds/pib_greifen.wbt` | Welt: pib, Podest, Würfel, grüner Punkt = Griffpunkt |
| `protos/pib.proto` | pib-Modell mit einfachen Kollisionsquadern |
| `protos/pib_original.proto` | isentos Modell (nur Mesh-Pfade korrigiert), Grundlage für den Generator |
| `werkzeuge/kollisionskoerper_erzeugen.py` | erzeugt `pib.proto` aus dem Original, Sicherheitsabstand einstellbar |
| `rl/pib_greifen_env.py` | Gymnasium-Umgebung: Aufgabe oben als Konstanten, Belohnung in `_belohnung()` |
| `rl/test_umgebung.py` | Funktionstest ohne KI |
| `rl/trainieren.py` | Training mit Checkpoints, HTML-Animationen, Erfolgsquote, Lernkurve |
| `rl/abspielen.py` | Trainingsstand in Echtzeit zeigen |

## Kollisionskörper anzeigen

In Webots: **View → Optional Rendering → Show All Bounding Objects** (deutsche
Oberfläche: „Anzeigen“). Die Quader erscheinen als Drahtgitter.

Neu erzeugen, z. B. mit 1,5 cm Sicherheitsabstand:
```
python werkzeuge/kollisionskoerper_erzeugen.py --abstand 0.015
```
Danach die Welt in Webots neu laden. Hand und Finger werden etwas kleiner als das Original
gemacht, der Rumpf ist in drei Quader geteilt (unten, Mitte, Schulterband).

## Einmalig einrichten

1. Repo klonen, z. B. nach `C:\Users\<Name>\pib-reinforced`.
2. Pakete installieren (vorher prüfen: `python -m pip show torch stable-baselines3`):
   ```
   python -m pip install --no-cache-dir -r requirements.txt
   ```
3. In PowerShell den Controller-Starter merken (Pfad siehe [Anleitung 1](01-webots-windows.md)):
   ```powershell
   $WC = "C:\Program Files\Webots\msys64\mingw64\bin\webots-controller.exe"
   ```

## Benutzung

Zuerst alle anderen Webots-Fenster schließen, dann in Webots `worlds\pib_greifen.wbt`
öffnen. Webots wartet auf den Controller. Danach im Repo-Ordner (PowerShell):

**1. Testen** – Würfel wechselt dreimal, Arm bewegt sich zufällig, keine Selbstkollision in der Grundhaltung:
```powershell
& $WC --robot-name=pib rl\test_umgebung.py
```

**2. Trainieren:**
```powershell
& $WC --robot-name=pib rl\trainieren.py --schritte 300000 --alle 20000
```
Rendering in Webots ausschalten (Strg+4) macht es deutlich schneller. Richtwert: ca.
35 Schritte pro Sekunde auf einer CPU, also gut eine Stunde für 100.000 Schritte.

Was zu erwarten ist (Probelauf 01.12.2026, 60.000 Schritte): pib führt die Hand
zuverlässig mit der Handfläche nach unten in Richtung Würfel, im Mittel bis auf ca.
7 cm, ohne Selbstkollision und fast ohne den Würfel zu verschieben. Für die geforderte
Genauigkeit (2,5 cm) braucht es deutlich länger – 200.000 bis 300.000 Schritte
einplanen. Die Lernkurve schwankt zwischendurch, das ist bei SAC normal.
Fortsetzen: `rl\trainieren.py --weiter checkpoints\greifen_100000.zip`

**3. Lernkurve** in einer zweiten PowerShell:
```powershell
tensorboard --logdir logs
```
Im Browser `http://localhost:6006`, Wert `rollout/ep_rew_mean`.

**4. Ergebnis anschauen:**
```powershell
& $WC --robot-name=pib rl\abspielen.py checkpoints\greifen_100000.zip --laeufe 5
```

## Galerie

Nach jedem Checkpoint fährt pib einen Testlauf mit immer demselben Würfel und speichert
ihn als `galerie\greifen_<schritt>.html` (im Browser öffnen, drehen, spulen).
`galerie\uebersicht.csv` listet je Checkpoint, wie der Testlauf endete, den Abstand und
die Erfolgsquote auf 10 festen Würfeln.

## Aufbau in der Realität

Das Podest steht in der Simulation 66 cm über pibs Standfläche, also **ca. 18 cm unter
pibs Schultergelenk**, mittig rechts vor pib (20–30 cm vor dem Rumpf). Für den echten
Aufbau eine Kiste oder einen Bücherstapel in dieser Höhe vor pib stellen. Weicht die
Höhe ab, `PODEST_OBEN` in `rl/pib_greifen_env.py` und die Podesthöhe in der Welt anpassen.

## Ideen für Schüler

- Belohnung in `_belohnung()` ändern: Was passiert ohne Haltungsstrafe? Ohne Ausrichtung?
- `kamera_fehler` erhöhen: Wie robust bleibt die Strategie?
- `--abstand` der Kollisionsquader vergrößern: Wie verändert sich die Bewegung?
- Würfelbereich `WUERFEL_BEREICH_X/Y` vergrößern

## Bekannte Grenzen

- Die echten Servos drehen bei manchen Gelenken anders herum als das Modell (laut
  isento: Schulter horizontal rechts, Ellbogen rechts). Vor dem ersten Versuch am echten
  pib jedes Gelenk einzeln prüfen.
- Die Kollisionsquader sind bewusst grob. Kontakte innerhalb der Hand zählen nicht.
