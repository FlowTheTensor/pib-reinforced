# 3. Reinforcement Learning: pib lernt greifen

Voraussetzung: [Webots und Python unter Windows](01-webots-windows.md). WSL und ROS 2 werden hierfür nicht gebraucht.

Die rechte Hand von pib soll einen roten Ball erreichen. Trainiert wird mit
SAC aus Stable-Baselines3, komplett unter Windows: Webots plus Python,
ohne WSL und ohne ROS.

## Inhalt

| Datei | Zweck |
| --- | --- |
| `worlds/pib_greifen.wbt` | Webots-Welt: pib am Tisch, roter Zielball |
| `protos/` | pib-Modell aus pib-backend (Lizenz siehe protos/LICENSE), Mesh-Pfade korrigiert |
| `pib_greifen_env.py` | Gymnasium-Umgebung, Belohnung in `_belohnung()` |
| `test_umgebung.py` | Funktionstest ohne KI |
| `trainieren.py` | Training mit Checkpoints, HTML-Animationen, Lernkurve |
| `abspielen.py` | Gespeicherten Trainingsstand in Echtzeit zeigen |

## Einmalig einrichten

1. Repo klonen, z. B. nach `C:\Users\<Name>\pib-reinforced`.
2. In der Eingabeaufforderung im Repo-Ordner:
   ```
   python -m pip install --no-cache-dir -r requirements.txt
   ```
   Lädt auch PyTorch (CPU-Version), das dauert eine Weile.
3. Den Controller-Starter von Webots suchen:
   ```
   where /r "C:\Program Files\Webots" webots-controller.exe
   ```
   Der gefundene Pfad heißt unten kurz `WC`. Tipp: in der Eingabeaufforderung
   `set WC="<gefundener Pfad>"` setzen, dann reicht `%WC%`.

## Benutzung

Immer zuerst in Webots `worlds/pib_greifen.wbt` öffnen (Datei > Welt öffnen).
Webots wartet dann auf den Controller. Danach im Repo-Ordner:

> **Nur eine Webots-Instanz:** Vorher alle anderen Webots-Fenster schließen.
> Läuft schon ein Webots, bekommt die neue Instanz Port 1235 statt 1234, und der
> Controller meldet „Cannot connect…“ bzw. „not in the list of robots with
> `<extern>` controllers“. Notlösung: `%WC% --port=1235 --robot-name=pib …`

**1. Testen** – der Ball springt dreimal, der Arm bewegt sich zufällig:
```
%WC% --robot-name=pib test_umgebung.py
```

**2. Trainieren:**
```
%WC% --robot-name=pib trainieren.py --schritte 100000 --alle 10000
```
Schneller geht es mit abgeschaltetem Rendering in Webots (Strg+4 oder Menü
Anzeigen). Fortsetzen: `trainieren.py --weiter checkpoints\greifen_50000.zip`

**3. Lernkurve** in einer zweiten Eingabeaufforderung:
```
tensorboard --logdir logs
```
Dann im Browser `http://localhost:6006` öffnen, Wert `rollout/ep_rew_mean`.

**4. Ergebnis anschauen:**
```
%WC% --robot-name=pib abspielen.py checkpoints\greifen_100000.zip --laeufe 5
```

## Galerie

Nach jedem Checkpoint fährt pib einen Testlauf mit immer demselben Ziel. Der
Lauf wird als `galerie\greifen_<schritt>.html` gespeichert (im Browser öffnen,
drehen, vor- und zurückspulen). `galerie\uebersicht.csv` listet Abstand und
Erfolg je Checkpoint. So lässt sich der Lernfortschritt im Unterricht zeigen.

## Ideen für Schüler

- Belohnung in `_belohnung()` ändern, z. B. stärkere Strafe für Ruckeln
- `erfolg_abstand` kleiner machen: Wie viel länger dauert das Lernen?
- Fünftes Gelenk (`forearm_right`) in `GELENKE` aufnehmen
- Zielbereich `ziel_anteil` vergrößern

## Bekannte Grenzen

- Die Gelenkwinkel 0 entsprechen der Startpose des Modells (Arme oben).
- Der Arm kann den Körper durchdringen (Selbstkollision ist im Modell aus).
- Vor dem Übertragen auf den echten pib Winkel und Geschwindigkeit prüfen.
