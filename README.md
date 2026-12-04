# pib-reinforced

Reinforcement Learning und eigene Steuerung für den humanoiden Open-Source-Roboter
[pib](https://pib.rocks) (pib 4 Edu) – mit digitalem Zwilling in Webots und im Browser.
Für den Unterricht an einer Berufsschule: transparent statt Blackbox.

![pib übernimmt einen Würfel aus der Hand eines Menschen (Webots-Zwilling)](docs/medien/uebergabe.jpg)

## Wozu das Ganze?

**Die Aufgabe:** Ein Mensch hält pib einen Schaumstoffwürfel (7 cm) hin. pib soll ihn mit der
rechten Hand übernehmen und festhalten.

**Warum dafür Reinforcement Learning?** Die Hand grob vor den Würfel zu bringen, kann man
ausrechnen (Kamera + inverse Kinematik) – dafür braucht man kein Lernen. Schwierig sind die
letzten Zentimeter, und zwar wegen Dingen, die keine Formel genau kennt:

- **Der Arm hängt durch.** pibs Servos sind schwach und haben Spiel. Bei unseren Messungen am
  echten pib erreichte die Schulter beim Heben nur 50–70 % des befohlenen Winkels, die Hand lag
  1–3 cm daneben – und wie viel, hängt von der Haltung und vom einzelnen Servo ab.
- **Der Mensch bewegt sich.** Wer einen Würfel hinhält, zittert, gibt nach, wenn pib dagegen
  stößt, und lässt los, wenn er merkt, dass pib zugreift.
- **Das Zugreifen selbst:** zu früh zu, und der Würfel wird weggeschoben; zu spät, und er fällt.

pib bekommt dafür **nicht** seine wahren Gelenkwinkel, sondern nur, was er auch am echten
Roboter wüsste: seine eigenen Befehle und was die Kamera sieht (wo die Hand relativ zum Würfel
ist, mit Messrauschen). Daraus lernt er in der Simulation, den Durchhang auszugleichen und im
richtigen Moment zuzugreifen – bei jedem Versuch mit anderen, zufälligen Servo-Eigenschaften.

**Stand (Dezember 2026):** Nach 200.000 Übungsschritten (≈ 1,7 Stunden Training) übernimmt
pib den Würfel im Webots-Zwilling in etwa 8 von 10 Versuchen und hält ihn 3 Sekunden.
Nächster Schritt: die Übertragung auf den echten pib.

**Ausprobieren ohne Installation:** Im [Viewer](viewer/README.md) kann man im Browser einen Würfel
hinhalten – pibs Arm wird dann vom gelernten Netz gesteuert, das der Browser selbst nachrechnet
(23 Zahlen rein, 7 raus, alle 64 ms). Dort sieht man auch, was das Netz in jedem Schritt tut.

**Für den Unterricht:** Die Belohnungsfunktion (`_belohnung()` in `rl/pib_uebergabe_env.py`) ist
kurz und lesbar, jeder Trainingsstand lässt sich als Video oder 3D-Animation ansehen, und das Netz
ist klein genug, um es Zeile für Zeile nachzuvollziehen.

## Zwei Wege

| | Webots + Python (Windows) | Webots + ROS 2 (WSL) |
| --- | --- | --- |
| Wofür | Reinforcement Learning | Steuerung wie am echten pib |
| Braucht | Webots, Python | Webots, WSL, Ubuntu 24.04, ROS 2 Jazzy |
| Steuerung über | Webots-API direkt | Topic `/joint_trajectory` |
| Start | `rl/trainieren.py` | `ros/pib_bewegen.py` |

Für RL wird nicht über ROS trainiert: RL braucht einen festen Takt (Aktion → genau
ein Simulationsschritt → Belohnung), den ROS nicht garantiert. ROS kommt erst wieder
ins Spiel, wenn eine gelernte Bewegung auf den echten pib übertragen wird.

## Anleitungen

1. [Webots unter Windows installieren](docs/01-webots-windows.md)
2. [pib-Simulation mit ROS 2 in WSL starten](docs/02-pib-simulation-ros2-wsl.md) – inkl. aller Stolpersteine
3. [Reinforcement Learning: pib lernt die Übergabe](docs/03-reinforcement-learning.md)
4. [pib 4 Viewer: 3D-Ansicht im Browser, Würfel hinhalten, Steuerung über ROS 2](viewer/README.md)
5. [Kamera: Marker auf den Handrücken erkennen](kamera/README.md)

Für RL allein reichen Schritt 1 und 3.

## Inhalt

```
pib-reinforced/
├── rl/                        Reinforcement Learning (Webots-Controller)
│   ├── pib_uebergabe_env.py   Umgebung Übergabe (Servomodell, Belohnung in _belohnung())
│   ├── pib_greifen_env.py     Umgebung Greifen vom Podest
│   ├── test_umgebung.py       Funktionstest ohne KI
│   ├── trainieren.py          Training mit Checkpoints, Galerie, Lernkurve
│   └── abspielen.py           Trainingsstand in Echtzeit zeigen
├── gemeinsam/                 von mehreren Teilen genutzt
│   ├── pib_gelenke.py         Umrechnung Cerebra-Winkel ↔ Zwilling (Drehrichtungen, Grundpose)
│   └── pib_kinematik.py       Vorwärtskinematik des Zwillings ohne Webots
├── worlds/                    Webots-Welten: Übergabe (aktuell), Greifen vom Podest
├── protos/                    pib-Modell aus pib-backend, einfache Kollisionsquader
├── viewer/                    3D-Viewer im Browser (Hand ziehen, Würfel übergeben, ROS 2)
├── augen/, kamera/            Augen für pibs Bildschirm, eigene OAK-D-Pipelines (laufen auf dem Pi)
├── kalibrierung/              Marker-Kalibrierung Kamera ↔ Arm
├── werkzeuge/                 Kollisionsquader, Netz-Export für den Viewer, Video aufnehmen/schneiden
├── ros/pib_bewegen.py         Erste eigene Bewegungen über ROS 2
├── docs/                      Anleitungen
├── requirements.txt           Python-Pakete für RL
└── index.html                 leitet GitHub Pages auf den Viewer weiter
```

Alle Befehle werden im Repo-Hauptordner gestartet, z. B. `& $WC --robot-name=pib rl\trainieren.py`.
Trainingsstände landen in `checkpoints/`, `galerie/` und `logs/` im Hauptordner.

Nicht im Repo (siehe `.gitignore`): `checkpoints/`, `galerie/`, `logs/`.

## Herkunft und Lizenz

Das pib-Modell in `protos/` stammt aus
[pib-rocks/pib-backend](https://github.com/pib-rocks/pib-backend) (`ros_packages/pibsim_webots`),
Lizenzangaben siehe `protos/LICENSE` und Kopf von `protos/pib.proto`.
