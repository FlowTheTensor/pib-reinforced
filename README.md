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

**Warum kalibrieren, bevor das Gelernte auf den echten pib kommt?** Gelernt wird im digitalen
Zwilling. Damit das Netz am echten pib funktioniert, muss der Zwilling zum echten pib passen
(„Sim-to-Real“). Dafür fährt pib mit Markern auf beiden Handrücken viele Haltungen an, und die Kamera
in seinem Kopf misst jedes Mal, wo die Hand wirklich ist. Daraus ergibt sich dreierlei:

1. **Wo die Kamera sitzt und wohin sie blickt.** Das Netz bekommt „Würfel relativ zur Hand“ – am echten
   pib kommt diese Angabe aus dem Kamerabild. Ohne Kalibrierung würde schon die Umrechnung vom Kamerabild
   in pibs Körperkoordinaten falsch sein, und das Netz bekäme andere Zahlen als im Training.
2. **Wo die Nullpunkte der Gelenke wirklich liegen** (z. B. linke Schulter um etwa 8° versetzt). Sonst
   weicht schon die Startstellung vom Training ab.
3. **Wie stark die Arme wirklich durchhängen.** Im Training bekommt jeder Versuch zufällige
   Servo-Eigenschaften; die Messung zeigt, in welchem Bereich die echten Servos liegen (etwa: Schulter
   erreicht beim Heben nur 50–70 %). Liegt der echte pib innerhalb dieses Bereichs, hat das Netz genau
   diese Situation schon geübt.

Kurz: Die Kalibrierung macht aus dem Zwilling ein ehrliches Abbild des echten pib – das Netz lernt den
Rest, den kein Modell genau kennt.

**Stand (Dezember 2026):** Nach 200.000 Übungsschritten (≈ 1,7 Stunden Training) übernimmt
pib den Würfel im Webots-Zwilling in etwa 8 von 10 Versuchen und hält ihn 3 Sekunden.
Nächster Schritt: die Übertragung auf den echten pib.

**Ausprobieren ohne Installation:** Im [Viewer](viewer/README.md) kann man im Browser einen Würfel
hinhalten – pibs Arm wird dann vom gelernten Netz gesteuert, das der Browser selbst nachrechnet
(23 Zahlen rein, 7 raus, alle 64 ms). Dort sieht man auch, was das Netz in jedem Schritt tut.

**Für den Unterricht:** Die Belohnungsfunktion (`_belohnung()` in `rl/pib_uebergabe_env.py`) ist
kurz und lesbar, jeder Trainingsstand lässt sich als Video oder 3D-Animation ansehen, und das Netz
ist klein genug, um es Zeile für Zeile nachzuvollziehen.

## So lernt pib in Webots

[Webots](https://cyberbotics.com) ist ein Robotersimulator mit Physik: Schwerkraft, Reibung, Kontakte.
Darin steht pibs digitaler Zwilling (dieselben Maße und Gelenke wie pib 4) in der Welt
`worlds/pib_uebergabe.wbt`, zusammen mit einem Würfel und der Hand eines Menschen.

```
          Beobachtung (23 Zahlen)                       Aktion (7 Zahlen)
 Webots ───────────────────────────►  Netz (SAC)  ──────────────────────────► Webots
  Welt   Befehle, Würfel relativ        23 → 256      6 Gelenke ein Stück drehen    pib bewegt sich
   ▲     zur Hand, Handrichtung,        → 256 → 7     (höchstens 0,03 rad) + Griff   64 ms lang
   │     Griff, letzte Aktion                                                          │
   └──────────────── Belohnung: Wie gut war das? (_belohnung) ◄────────────────────────┘
```

- **Die Umgebung** (`rl/pib_uebergabe_env.py`) ist ein Python-Programm, das Webots als „Supervisor“
  steuert: Es hält die Simulation an, liest die Lage von Hand und Würfel, gibt dem Netz die Beobachtung,
  setzt dessen Aktion als Motorbefehle und lässt die Simulation genau 64 ms weiterlaufen. Nach außen sieht
  sie aus wie jede andere [Gymnasium](https://gymnasium.farama.org)-Umgebung (`reset()`, `step()`).
- **Was die Umgebung hinzufügt, damit es realistisch wird:** Servos hängen unter dem Gewicht des Arms
  durch und haben Spiel (bei jedem Versuch zufällig stark), die Kamera misst mit Rauschen und kleinem
  festen Fehler, der Mensch hält den Würfel an einer weichen Feder, zittert und lässt erst los, wenn pib
  zugreift.
- **Die Belohnung** (`_belohnung()`, ein Dutzend Zeilen) sagt nach jedem Schritt, wie gut er war: näher am
  Würfel = gut, erst zugreifen, wenn der Würfel da ist, nicht gegen die Hand des Menschen drücken, ruhige
  Bewegungen; ist der Würfel in pibs Hand, gibt es einen Bonus. Ein Versuch endet nach 3 Sekunden
  Festhalten (Erfolg), wenn der Würfel fällt oder pib sich selbst berührt.
- **Das Lernen** übernimmt SAC aus [stable-baselines3](https://stable-baselines3.readthedocs.io)
  (`rl/trainieren.py`): Es probiert aus, merkt sich, was Belohnung brachte, und passt das Netz an.
  Webots läuft dabei so schnell es kann (etwa 20 Schritte pro Sekunde inklusive Lernen), 200.000 Schritte
  dauern knapp zwei Stunden.

Ausprobieren (Webots offen mit `worlds/pib_uebergabe.wbt`, im Repo-Hauptordner, `$WC` = webots-controller):

```powershell
& $WC --robot-name=pib rl\test_umgebung.py                               # Umgebung ohne Netz prüfen
& $WC --robot-name=pib rl\trainieren.py --schritte 200000                 # lernen
& $WC --robot-name=pib rl\abspielen.py checkpoints\uebergabe_200000.zip   # Gelerntes in Echtzeit ansehen
```

Während des Trainings landen regelmäßig Trainingsstände in `checkpoints/`, jeweils mit einem Testlauf als
3D-Animation in `galerie/` – so sieht man, wie pib Schritt für Schritt besser wird. Alles Weitere, auch die
Webots-Installation: [docs/03-reinforcement-learning.md](docs/03-reinforcement-learning.md).

## Und dann? Das Gelernte anwenden

Das Ergebnis des Trainings ist ein kleines Netz (eine Datei in `checkpoints/`, rund 300 KB Gewichte).
Es lässt sich an drei Stellen benutzen:

1. **In Webots ansehen** – `rl/abspielen.py` lässt das Netz den Zwilling in Echtzeit steuern und
   zeichnet jeden Versuch als 3D-Animation auf; `werkzeuge/video_aufnehmen.py` macht ein Video daraus.
2. **Im Browser** – `werkzeuge/netz_exportieren.py` schreibt die Gewichte nach
   `viewer/modell/uebergabe_netz.json`. Im [Viewer](viewer/README.md) hält man pib dann einen Würfel hin,
   und der Browser rechnet das Netz selbst nach (ohne Bibliothek, für Schüler nachvollziehbar).
3. **Am echten pib** (noch nicht umgesetzt – der nächste große Schritt). Geplant ist dieselbe Schleife
   wie im Training, nur mit echten Messungen statt Simulation:
   - Die Kamera in pibs Kopf misst die Hand (Marker auf dem Handrücken) und den Würfel (Farbe + Tiefe,
     noch zu bauen); mit der Kalibrierung wird daraus „Würfel relativ zur Hand“ in pibs Körperkoordinaten –
     genau die Zahlen, die das Netz im Training bekommen hat.
   - Das Netz rechnet alle 64 ms die nächste Aktion (es ist so klein, dass dafür der Raspberry Pi reicht).
   - Die Gelenkbefehle gehen wie bei Cerebra an `/apply_joint_trajectory` (alle Gelenke in einer Nachricht), mit
     Sicherheitsgrenzen: erlaubte Winkel, höchstens 0,03 rad je Schritt, Kollisionsprüfung mit dem
     Zwilling, Abbruch per Taste.
   - Erst wenn das klappt, kommt das Netz in den Unterricht als Werkzeug eines Agenten (z. B.
     „nimm den Würfel“), den ein lokales Sprachmodell aufruft.

Was dabei noch nicht zum echten pib passt, zeigt sich in den Messungen – dann wird der Zwilling
nachgebessert und weitertrainiert. Genau dafür ist die Kalibrierung da (siehe [oben](#wozu-das-ganze)).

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

## Auf dem echten pib einrichten (frischer Raspberry Pi)

> **Getestet mit:** pib 4 Edu und der aktuellen isento-Software – pib-backend und Cerebra
> **v0.7.19** (seit 06.12.2026). Ab hier testen wir alles nur noch auf diesem Stand. Ältere
> Installationen (bis v0.7.2, Oktober 2026) erwarten andere Einheiten (Hundertstel Grad statt
> Radiant) und kennen das Häkchen „invertieren“ noch – unsere Skripte haben dafür `--einheit centi`,
> werden aber nicht mehr damit getestet. Version prüfen: `cd ~/app/pib-backend && git describe --tags`.
>
> Alte Installation aktualisieren? Ein einfaches `update-pib` reicht von v0.6.0 aus nicht (umgeschriebene
> Git-Geschichte, neue Dienste auf dem Pi, umbenannte Container, Rechteprobleme). Schritt für Schritt:
> [docs/04-pib-software-aktualisieren.md](docs/04-pib-software-aktualisieren.md).

Damit läuft auf pib alles für die Kalibrierung (siehe [oben](#wozu-das-ganze): Kamera, Nullpunkte und
Durchhang messen, damit der Zwilling zum echten pib passt) und die Augen auf seinem Bildschirm.

Ausgangslage: ein pib mit der normalen isento-Installation (Cerebra, pib-backend in Docker), der sich
automatisch am Desktop anmeldet und im Netz als `pib.local` erreichbar ist. Alles von hier läuft in
**einem** Ordner: `~/pib-reinforced` – auch die Python-Umgebung. Vom PC aus per SSH:

```bash
ssh pib@pib.local
```

1. **Werkzeuge** (git ist meist schon da, tmux hält Programme am Laufen, wenn SSH abreißt):
   ```bash
   sudo apt update && sudo apt install -y git tmux
   ```
2. **Repo klonen:**
   ```bash
   cd ~ && git clone https://github.com/FlowTheTensor/pib-reinforced.git
   ```
3. **Python-Umgebung im Repo** für die Kamera-Skripte (der Ordner `.venv` wird von git ignoriert):
   ```bash
   cd ~/pib-reinforced
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r kamera/requirements.txt
   ```
4. **USB-Rechte für die OAK-Kamera:**
   ```bash
   echo 'SUBSYSTEM=="usb", ATTRS{idVendor}=="03e7", MODE="0666"' | sudo tee /etc/udev/rules.d/80-movidius.rules
   sudo udevadm control --reload-rules && sudo udevadm trigger
   ```
5. **Docker ohne sudo** – damit unsere Skripte den isento-Kamera-Container selbst anhalten und danach
   wieder starten können (die OAK kann nur ein Programm gleichzeitig nutzen):
   ```bash
   sudo usermod -aG docker $USER
   ```
6. **Augen beim Hochfahren** – richtet den Webserver (Port 8000, für Augen und Viewer) als Dienst ein und
   startet die Augen nach jedem Hochfahren im Vollbild auf pibs Bildschirm:
   ```bash
   bash ~/pib-reinforced/augen/kiosk_einrichten.sh
   ```
7. **Motorstrom nach dem Hochfahren** – bei pib-backend v0.7.x startet der Motor-Container beim Booten
   oft vor der pib-API; dann meldet Cerebra beim Schalter „motor current“ **„Error! SSR could not be
   set“**. Der Dienst `pib-motoren` prüft nach jedem Hochfahren das Protokoll und startet den
   Motor-Container nur dann neu, wenn das passiert ist:
   ```bash
   bash ~/pib-reinforced/pi/motoren_dienst_einrichten.sh
   sudo reboot
   ```
   Was er getan hat: `journalctl -u pib-motoren -b`. Von Hand geht es auch:
   `docker restart pib-backend-ros-motors-1`.

Nach dem Neustart zeigt pibs Bildschirm die Augen, und vom PC aus ist der Viewer unter
`http://pib.local:8000/viewer/` erreichbar.

### Kalibrieren (per SSH)

```bash
ssh pib@pib.local
tmux new -s kal                         # läuft weiter, auch wenn die Verbindung abreißt (zurück: tmux attach -t kal)
cd ~/pib-reinforced && git pull && source .venv/bin/activate
cd kamera && python kalibrierung_aufnehmen.py
```

Das Skript zeigt zuerst die erwartete Grundpose beider Arme – mit Cerebra vergleichen, dann Enter. Danach
fährt pib erst den rechten, dann den linken Arm durch je 15 Haltungen und zum Schluss 4 Haltungen mit
beiden Händen vor der Kamera – automatisch, mit 0,5 s Pause zwischen den Haltungen (rund 3–4 Minuten).
**Not-Halt:** Enter im Terminal oder der rote Knopf im Livebild – pib bleibt sofort stehen. Den
Kamera-Container hält es selbst an und startet ihn am Ende wieder, die Augen schauen dabei auf die Hand,
das Livebild gibt es unter `http://pib.local:8080`. Auswertung auf dem PC:

```powershell
scp -r pib@pib.local:~/pib-reinforced/kamera/messung_<datum>_beide kamera\
python kalibrierung\auswerten.py kamera\messung_<datum>_beide\messung.json --skala
```

Aktualisieren später: `cd ~/pib-reinforced && git pull`. Details: [kamera/README.md](kamera/README.md),
[augen/README.md](augen/README.md), [viewer/README.md](viewer/README.md).

## Anleitungen

1. [Webots unter Windows installieren](docs/01-webots-windows.md)
2. [pib-Simulation mit ROS 2 in WSL starten](docs/02-pib-simulation-ros2-wsl.md) – inkl. aller Stolpersteine
3. [Reinforcement Learning: pib lernt die Übergabe](docs/03-reinforcement-learning.md)
4. [pib 4 Viewer: 3D-Ansicht im Browser, Würfel hinhalten, Steuerung über ROS 2](viewer/README.md)
5. [Kamera: Marker erkennen, beide Arme kalibrieren, Personen verfolgen](kamera/README.md)
6. [Augen für pibs Bildschirm](augen/README.md)
7. [pib-Software aktualisieren (alte Installation → v0.7.19)](docs/04-pib-software-aktualisieren.md) – Erfahrungsbericht mit allen Stolpersteinen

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
├── pi/                       Dienste für den Pi am pib (Motor-Container nach dem Booten reparieren)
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
