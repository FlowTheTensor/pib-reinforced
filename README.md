# pib-reinforced

Reinforcement Learning und eigene Steuerung für den humanoiden Open-Source-Roboter
[pib](https://pib.rocks) – mit dem digitalen Zwilling in Webots unter Windows.

pib lernt hier, mit der rechten Hand einen Schaumstoffwürfel auf einem Podest
anzufahren – mit echten Servogrenzen, Selbstkollision und Kamera-Ungenauigkeit, damit
sich das Gelernte auf den echten pib übertragen lässt. Das Projekt ist für den
Unterricht gedacht: Die Belohnungsfunktion ist kurz und lesbar, und jeder
Trainingsstand wird als 3D-Animation gespeichert.

## Zwei Wege

| | Webots + Python (Windows) | Webots + ROS 2 (WSL) |
| --- | --- | --- |
| Wofür | Reinforcement Learning | Steuerung wie am echten pib |
| Braucht | Webots, Python | Webots, WSL, Ubuntu 24.04, ROS 2 Jazzy |
| Steuerung über | Webots-API direkt | Topic `/joint_trajectory` |
| Start | `trainieren.py` | `ros/pib_bewegen.py` |

Für RL wird nicht über ROS trainiert: RL braucht einen festen Takt (Aktion → genau
ein Simulationsschritt → Belohnung), den ROS nicht garantiert. ROS kommt erst wieder
ins Spiel, wenn eine gelernte Bewegung auf den echten pib übertragen wird.

## Anleitungen

1. [Webots unter Windows installieren](docs/01-webots-windows.md)
2. [pib-Simulation mit ROS 2 in WSL starten](docs/02-pib-simulation-ros2-wsl.md) – inkl. aller Stolpersteine
3. [Reinforcement Learning: pib lernt greifen](docs/03-reinforcement-learning.md)
4. [pib 4 Viewer: 3D-Ansicht im Browser, Steuerung über ROS 2](viewer/README.md)
5. [Kamera: Marker auf den Handrücken erkennen](kamera/README.md)

Für RL allein reichen Schritt 1 und 3.

## Inhalt

```
pib-reinforced/
├── worlds/pib_uebergabe.wbt   Webots-Welt: Mensch hält pib einen Würfel hin (aktuelle Aufgabe)
├── worlds/pib_greifen.wbt     Webots-Welt: pib, Podest, Schaumstoffwürfel
├── protos/                    pib-Modell aus pib-backend, einfache Kollisionsquader
├── werkzeuge/                 Generator für die Kollisionsquader
├── pib_uebergabe_env.py       Gymnasium-Umgebung Übergabe (Servomodell, Belohnung in _belohnung())
├── pib_greifen_env.py         Gymnasium-Umgebung Greifen vom Podest
├── test_umgebung.py           Funktionstest ohne KI
├── trainieren.py              Training mit Checkpoints, Galerie, Lernkurve
├── abspielen.py               Trainingsstand in Echtzeit zeigen
├── requirements.txt
├── ros/pib_bewegen.py         Erste eigene Bewegungen über ROS 2
└── docs/                      Anleitungen
```

Nicht im Repo (siehe `.gitignore`): `checkpoints/`, `galerie/`, `logs/`.

## Herkunft und Lizenz

Das pib-Modell in `protos/` stammt aus
[pib-rocks/pib-backend](https://github.com/pib-rocks/pib-backend) (`ros_packages/pibsim_webots`),
Lizenzangaben siehe `protos/LICENSE` und Kopf von `protos/pib.proto`.
