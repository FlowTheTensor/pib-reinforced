# CLAUDE.md – Projektkontext pib-reinforced

Sprache: Deutsch (Code-Bezeichner, Kommentare, Doku, Antworten). Zielgruppe der
Inhalte: ältere Berufsschüler mit Programmiererfahrung.

## Ziel

Humanoider Open-Source-Roboter pib (isento, pib.rocks) als Lernplattform für
Agentensysteme und Reinforcement Learning – transparent statt Blackbox
(die mitgelieferte KI-Anbindung „Tryb“ wird bewusst nicht genutzt).

Langfristig: lokales LLM (DGX Spark, geplant ab Januar) steuert pib über Tools
(MCP-Server), Sprache per Audio-Streaming, Agent-Schritte für Schüler sichtbar.
Bewegungen werden in Webots per RL gelernt und dann auf den echten pib übertragen.

## Ordnerstruktur (seit 04.12.2026, Nutzerwunsch: keine .py/.json im Hauptordner)

- `rl/`: pib_uebergabe_env.py, pib_greifen_env.py, trainieren.py, abspielen.py, test_umgebung.py
  (Start im Hauptordner: `webots-controller --robot-name=pib rl\trainieren.py`; Ausgaben weiter in
  `checkpoints/`, `galerie/`, `logs/` im Hauptordner).
- `gemeinsam/`: pib_gelenke.py, pib_kinematik.py (Paket; Import `from gemeinsam.pib_gelenke import …`,
  Repo-Hauptordner in sys.path). Im Hauptordner bleiben nur README, CLAUDE.md, requirements.txt,
  index.html (GitHub-Pages-Weiterleitung), .nojekyll.
- Erwähnungen von `pib_gelenke.py` usw. weiter unten meinen diese Ordner.

## Architekturentscheidungen

- **Kein Port des alten pib-SDK** (ROS 1). Steuerung direkt über ROS-2-Topics.
  Das aktuelle pib-sdk (seit Juli 2026) ist kein ROS 1 mehr: roslibpy über rosbridge 9090 + REST 5000
  zu ROS-2-Knoten, wie unser Weg. Nutzbar für Kinematik (offline) und ggf. Motorbefehle;
  einzelne Dienste brauchen evtl. ein neueres pib-backend als die Installation des Nutzers.
- **Befehlsformat echter pib und Zwilling:** Topic `/joint_trajectory`,
  `trajectory_msgs/JointTrajectory`, pro Motor genau ein Punkt,
  `positions[0]` in Radiant, 0 = Startpose. Motornamen siehe
  `MOTOR_TO_DEVICES_MAP` in pib-backend `pibsim_webots/pib_driver.py`.
- **RL nicht über ROS**, sondern direkt mit Webots-Supervisor (fester Takt).
  ROS erst für die Übertragung auf den echten pib.
- **Echten pib aus WSL** über rosbridge (WebSocket 9090) + roslibpy ansprechen,
  kein Multicast nötig.
- Raspberry Pi 5 am pib macht nur Motoren, Kamera, Audio. Rechenlast auf Server.

## Rechner

- **Test-PC (Windows):** Webots R2025a, WSL Ubuntu 24.04, ROS 2 Jazzy,
  pib-Simulation läuft (`ros2 launch pibsim_webots pib_launch.py`).
  Wenig Plattenplatz – sparsam installieren:
  - **Vor jeder Installation den Nutzer fragen.**
  - Vorher prüfen, ob Pakete schon da sind (`python -m pip show <paket>`).
  - Nur mit `python -m pip install --no-cache-dir …` installieren.
  - Keine venv anlegen (sonst liegt PyTorch doppelt auf der Platte).
- **Workstation (Windows, muss Windows bleiben):** i9 (2017), 16 GB RAM, NVMe,
  Quadro P1000. Hostet Open WebUI mit nginx-Proxy in Docker fürs Intranet –
  **keine globalen WSL-Netzwerkänderungen** (kein `networkingMode=mirrored`,
  `dnsTunneling` nicht abschalten; stattdessen `webots_ros2_driver/utils.py` patchen).
- **DGX Spark (ab Januar):** ARM64 → Webots läuft dort NICHT (nur x86-64).
  Für LLM, Sprache, ggf. ARM-fähigen Simulator.

## Stand (01.12.2026)

- Zwilling mit ROS 2 läuft auf dem Test-PC, Demos und `ros/pib_bewegen.py` funktionieren.
- Version 1 (Ball greifen) verworfen: Ziele hinter pib, Arm nach hinten verbogen,
  kein echtes Greifen. Nicht wiederbeleben, nicht als Beispiel aufheben.
- Version 2, Stufe 1: Hand mit Handfläche nach unten über einen Schaumstoffwürfel
  (6–10 cm, zufällig) auf einem Podest bringen. Selbstkollision über einfache
  Kollisionsquader (`werkzeuge/kollisionskoerper_erzeugen.py`, Original in
  `protos/pib_original.proto`). Gegen echtes Webots (headless) getestet.
  Probeläufe: (1) Abstandsterm zu flach → Handfläche irgendwo nach unten gedreht;
  (2) Podest/Würfel beendeten Episode → pib hielt Abstand; (3) nur Selbstkollision
  terminal: nach 60k Schritten Hand im Median ~7 cm vom Griffpunkt, Handfläche unten,
  0 Selbstkollisionen in 12 Testläufen. Für 2,5 cm Genauigkeit 200–300k Schritte nötig.
- Stufe 2 offen: Finger schließen und anheben. Ein festes Greifprogramm hat in der
  Simulation nicht funktioniert (Finger stoßen auf die Würfeloberseite, Würfel wird
  verschoben) – daher als eigene RL-Stufe planen.
- Koordinaten in der Umgebung: relativ zu pib, x = pibs linke Seite, vorne = −y,
  z = oben, Ursprung = Standfläche. Rechtes Schultergelenk ca. z = 0,84,
  Podest-Oberkante 0,66. Handfläche: Normale = +x des Hand-Solids, Finger = −y.
- Echte Würfel: **7 cm** Kantenlänge, Schaumstoff mit abgerundeten Kanten (Relaxdays „Bunte XL Würfel 7cm“, grün/pink/orange/gelb). In der Simulation 7 cm verwenden (ggf. leicht variieren), nicht mehr 6–10 cm.
- Nutzer hat **pib 4 Edu** (Druckdaten pib-rocks/pib-stls V4.0.2), komplett mit Sockel.
  Servogrenzen Edu laut pib-backend: alle Armgelenke ±90° (auch Ellbogen).
  Simulationsmodell passt zu pib 4 (Kopf, Schulterbreite 320 mm, Unterarm, Schulter
  identisch; Handfläche ca. 0,5–1 cm kleiner). Abweichung: Block unter dem Rumpf im
  Modell ca. 30 cm hoch, Flat stand in den Druckdaten 13,7 cm → Schulterhöhe über
  Standfläche unsicher. Höhen daher relativ zum Schultergelenk angeben.
- Greifstudie (Simulation, 01.12.2026): nur Griff von oben funktioniert (Handfläche
  nach unten, Finger nach vorn, Handflächenmitte 3–4,5 cm hinter der Würfelmitte,
  1,2 cm über der Oberseite, dann Finger schließen). 6-cm-Würfel an 3 von 4 Stellen
  gehoben (7–11 cm). 8 cm: nirgends erreichbar. Seitengriff: nie erreichbar.
  Erreichbar nur, wenn die Würfeloberseite etwa auf Höhe des Schultergelenks liegt,
  Würfelmitte ca. 30 cm vor und 15–23 cm rechts neben dem rechten Schultergelenk.
  Die IK der Studie (Jacobi, Start aus Arbeitsraum-Stichprobe) bleibt manchmal hängen.
- Tischplatte/Podest baut der Nutzer passend zur Simulation – Maße aus der Simulation ableiten.
- isento-Video (tryb.ai/video/pib-brain.mp4, 02.12.2026 ausgewertet): (1) Sortieren vom Sockel mit
  dem LINKEN Arm, ca. 3 s pro Würfel, gegriffen immer am selben Sockel, aber die Hand folgt dem Würfel schon,
  während der Mensch ihn aus der Kiste holt → Kamera + Tiefe + IK in geschlossener Schleife,
  keine feste Bewegung. Greiflogik nicht im öffentlichen pib-backend (dort nur YOLOv6n-Szene,
  `pib_locate_object`). Griff: Handgelenk stark nach unten geknickt, Handfläche auf der
  Oberseite, Finger über die Vorderkante nach unten. Würfeloberseite ca. Bauchhöhe (~25–30 cm unter
  Schulter), nur ~10–15 cm vor dem Rumpf – im Zwilling bisher unerreichbar → Modell kalibrieren.
  (2) Übergabe: Unterarm senkrecht, Handfläche nach vorn, Würfel wird hineingelegt, Finger schließen;
  ebenso Herausnehmen aus der Hand. (3) Spiegelung von Arm- und Fingergesten (isento-Imitation).

## isento-Repos (gesichtet 02.12.2026)

- **pib-rocks/pib-sdk** (öffentlich, aktiv): Kinematikmodell `src/pib_sdk/data/pib_model.urdf`,
  Gelenknamen = Cerebra-Motornamen (shoulder_vertical_right, …, forearm_right, wrist_right),
  FK/IK mit pinocchio (`ArmKinematics`), mm/rad, Basis = Fußpunkt, z oben. Seit 0.8 CAD-Geometrie.
  Nullstellung dort wie beim echten pib und im Zwilling (Oberarm waagerecht seitlich, Unterarm schräg
  hoch). Der Webots-Zwilling entspricht dem alten pib-sdk-Modell 0.7 (Hand bei 0: −616/28/1030 mm).
- **pib-rocks/pib-3d**: CAD/URDF von **pib 5** (pib5advanced, Feetech), Viewer pib-rocks.github.io/pib-3d.
  `joints/mapping.json`: Motor↔Gelenk, Richtungen (auf Hardware geprüft), zeroOffsetDeg noch 0.
  Schulter/Ellbogen-Teile wie pib 4, aber C69 19 mm länger, Unterarm/Hand anders, Handfläche kleiner
  → nicht 1:1 für pib 4 Edu. lower_arm_rotation = Unterarm-Rollen, wrist = Handgelenk beugen.
- **pib-rocks/depthai_hand_tracker**, Branch **PR-870** (pib 4, Tinkerforge): `pib_DH.py` mit
  DH-Parametern (Oberarm 216,3 mm, Unterarm 242 mm, Werkzeug 42,3 mm, Basis 480,5 mm, Kamera-
  Transformation) und Trajektorien-Aufzeichnung mit Würfelhöhe (Lernen aus Demonstration).
  Branch refactor-pixel: config.yaml für Kalibrierung; PR-977: nutzt pib-sdk.
- **pib-rocks/imitation** (Okt. 2026): Mediapipe-Hände auf der OAK (depthai 3.6.1, Edge), Arm- und
  Fingermotoren über ROS2 `apply_joint_trajectory`; `run-imitation.sh` stoppt `multirepo-ros-camera-1`.
- ros2_oak_d_lite (Foxy, 2023) veraltet; py-openCV_tutorials = einfache Einstiegsskripte (Farberkennung).

## Viewer (03.12.2026)

- `viewer/`: three.js-Seite, Modell aus `protos/pib_original.proto` (`viewer/modell_erzeugen.py` →
  `modell/pib4.json`, `modell/zuordnung.json`), Regler in Cerebra-Grad, rosbridge per roslibjs.
  Zwilling: Topic `/joint_trajectory` (Zwilling-Winkel, rad). Echter pib: Dienst
  `/apply_joint_trajectory` (`datatypes/ApplyJointTrajectory`), Einheit wählbar rad/Hundertstel Grad.
  Je Nachricht ein Motor (passt zu altem und neuem Format). Mitlesen von `/joint_trajectory`.
  Start: im Repo-Ordner `python -m http.server 8000`, `http://localhost:8000/viewer/` (nicht über
  https, sonst blockiert ws://). Linker Arm gespiegelt vermutet (`LINKER_ARM` in pib_gelenke.py).
  Onshape-Modell des Nutzers enthält Druckstützen → nicht verwendet. Test: Playwright + Fake-rosbridge.
- Viewer-Bedienung (03.12.2026): Hand anklicken und ziehen → IK (gedämpfte kleinste Quadrate, numerische
  Jacobi, 5 Armgelenke; mit „Handausrichtung beibehalten“ 6 inkl. Handgelenk), Mausrad = Tiefe.
  Grenzen = Schnitt aus Cerebra ±90 und Modellgrenzen. Kollisionswarnung: Stichpunkte der Netze von
  Ellbogen/Unterarm/Hand gegen Quader Rumpf/Kopf (+1 cm) → Senden gesperrt, auch der Weg wird geprüft.
  „Pose senden“: von zuletzt gesendeter Pose (Start = Grundpose angenommen) in ~3°-Schritten, Tempo-Regler.
  Einheit Standard centi. Bibliotheken lokal in `viewer/lib/` (offline). Auf dem Pi hostbar:
  git-Clone `~/pib-reinforced`, dort `python3 -m http.server 8000`, systemd `pib-viewer` (WorkingDirectory = Clone);
  von dort geladen → Ziel „echt“ und `ws://<host>:9090` voreingestellt.
  IK-Fix (03.12. abends): Ellbogen überstreckte beim Ziehen bis zum Anschlag (57°) und hing fest. Ursache:
  im Modell ist der Arm bei Cerebra-Ellbogen ~45° gerade, Grundpose 55° ist darin 10° überstreckt; am
  gestreckten Arm ist die Beugerichtung zufällig. Jetzt: Ellbogen beim Ziehen ≤ 30°, Gelenke am Anschlag
  werden je Runde festgehalten, Nullraum-Term hält von Grenzen fern, Jacobi je Radiant (Dämpfung 0,03),
  bei >1 cm Restfehler Neustarts aus 5 Startstellungen (`ikZiehen`). Beide Arme folgen jetzt (<1 mm).
  Kopf ebenfalls ziehbar (`ARME.kopf`: turn_head_motor, tilt_forward_motor, Körper urdf_head); Kopf-Quader
  der Kollisionsprüfung wird bei jeder Prüfung neu berechnet. „Pose senden“ schickt Arme + Kopf + Finger.
  Handfenster (#handRechts links im Bild, #handLinks rechts): eigener Renderer je Hand, Kamera folgt der
  Handfläche (Layer 1/2 = nur Handteile), Blick auf die Handfläche, Finger oben; Finger ziehen = Bildpunkt
  folgt der Maus (Pixel-Jacobi, Daumen: stretch + opposition). Design: Akzent Rot (--akzent), Schullogo, hell/dunkel.

- Würfel übergeben im Viewer (04.12.2026): `viewer/uebergabe.js` rechnet den SAC-Actor (23→256→256→7, ReLU, tanh)
  selbst nach, Gewichte `viewer/modell/uebergabe_netz.json` aus `werkzeuge/netz_exportieren.py` (Base64-Float32 +
  Probe für Selbsttest). Beobachtung wie in der Env (Koordinaten von `welt` = Env-lokal, auf 0,1 mm geprüft),
  Servomodell nachgebildet, Würfel nur im 15-cm-Bereich verschiebbar, starrer Mensch, Loslassen bei Griff ≥ 0,6 und
  ≤ 4,5 cm, danach haftet der Würfel. Test (Playwright, je 40): mit Durchhang 25/40, ohne 22/40. Takt holt
  verpasste Schritte nach (langsame Grafik). Video-Werkzeuge: `werkzeuge/video_aufnehmen.py` (exportImage
  während movieStartRecording → 1280×720) + `video_schneiden.py`.

## Augen (03.12.2026)

- `augen/`: three.js-Vollbildseite für pibs Bildschirm (Nachfolger pib-eyes-facetrack): weiß, Augäpfel mit roter
  Iris (#c8102e, Textur per Canvas), Glanzpunkte, dunkler Rand, Blinzeln, Mikrosakkaden, Umsehen. Blick weich
  begrenzt (tanh: seitlich 0,44 rad, oben 0,3, unten 0,35). Einheiten: 25 je Meter. Quelle `?quelle=…/gesicht.json`
  ({"gesicht": {u, v, abstand_m}}), sonst Maus. Iris/Pupille: RingGeometry auf Kugel projiziert (CircleGeometry
  versinkt in der Kugel). Kiosk: chromium --kiosk.
- `kamera/personen_folgen.py` (Weg 1 vom Nutzer gewählt): depthai v3 SpatialDetectionNetwork, Modell
  `luxonis/yolov6-nano:r2-coco-512x288`, Monos 640×480, setDepthAlign(CAM_A), Kopf = oberste 10 % des Kastens,
  nächste Person mit Vorzug für die bisherige; HTTP 8081 (CORS) /gesicht.json, /personen.json, / Livebild.
  `--test` ohne Kamera. Mit echter OAK noch NICHT getestet.
- Augen überarbeitet (06.12., Nutzer: „glubschig“, wollte Lider, die ins Weiße gradieren; alle 6 Vorschläge gewünscht):
  dunkler Torus-Rand entfernt, Lid-Maske als ShaderMaterial (`lidMaterial()`: Plane 2.3×3.2 vor dem Auge, uniforms oben/
  unten/neigung/weich/spiegel/auf; Mandelform, Winkel |x|<0.92, weicher Rand, Schatten unter Oberlid, Lidstrich auch bei
  geschlossenem Auge, beim Schließen flacher gemeinsamer Bogen). Lider folgen Blick (oben +0.9·blick), Blinzeln über
  Lider statt Quetschen, Stimmungen STIMMUNGEN (neutral/freundlich/muede/skeptisch/erstaunt, je Auge, Tasten 1–5,
  ?stimmung=, Auswahl in Einstellungen, weich überblendet), Iris-Textur mit Alpha-Auslauf (IRIS_AUSSEN = 1,18·IRIS_R),
  Sklera heller (emissive 0x8a8c90), `augen.lidFest`. Mit Playwright-Screenshots geprüft, am Pi-Bildschirm noch nicht.
- Viewer: Bildschirm-Augen auf dem Gesicht (Schalter „Augen auf dem Bildschirm“), folgen der Maus.
  Seit 06.12. abends dieselben Lider/Stimmungen wie augen/: gemeinsames Modul `augen/lider.js` (lidMaterial, STIMMUNGEN,
  blinzler, liderNachfuehren), im Viewer mit Tiefentest (Arm vor dem Gesicht verdeckt die Lider), Auswahl #augenStimmung,
  Iris läuft ins Weiß aus, dunkler Rand entfernt. Mit Playwright-Screenshots geprüft.
- personen_folgen (07.12., erster Test am echten pib): Augen schauen ~30 cm über den Kopf. Ursache unklar (Kamera-/Augenhöhe,
  Kameraneigung, Kopfpunkt 10 % des Kastens, FOV-Annahme 16:9) → empirische Blick-Kalibrierung `--blick-kalibrieren`
  (Pfeiltasten im SSH-Terminal, Enter je Abstand, Gerade a + b·Abstand per polyfit, `kamera/blick_kalibrierung.json`,
  gitignored; Korrektur verschiebt v in /gesicht.json, augen.js unverändert). Nutzerwunsch Kopf nachführen: `--kopf` →
  `kamera/kopf_folgen.py` (KopfFolger, P-Regler 0,6, Totzone 6/5°, Takt 0,4 s, ±45 / −20…+30, RICHTUNG turn −1 tilt +1 wie
  zentrieren). Mit Attrappen getestet, am echten pib nicht.
  Test 07.12. 12:29: bei 0,8 m brauchte es −80 cm Korrektur (≈45°!), zwischendurch Blick nach unten. Messung selbst stimmt
  (Kopf 30–45 cm über Kameraachse bei 1,4–3,2 m) → Ursache **Mona-Lisa-Effekt** (flacher Bildschirm: geradeaus = schaut jeden
  an; Augen zur Person gedreht = schauen für sie daneben). Jetzt: gesicht.json mit u, v × BLICK_ANTEIL (0,25, `--blick-anteil`)
  und "betrachter": true → augen.js ohne KAMERA_UEBER_AUGEN. Kalibrierschritte 1 cm. Alte blick_kalibrierung.json löschen.
  Kopf bewegte sich nicht: Befehle „ok“, aber Motorstrom war aus (Backend nimmt Befehle trotzdem an!). Danach lief es.
  Nutzer: schnelle Personen laufen aus dem Bild → Vorhersage in kopf_folgen: ziel = Befehl + Bildabweichung, w = geglättete
  Änderung (°/s, ≤ 90), soll = ziel + w·0,35 s, Verstärkung 0,8, Schritt ≤ 25°, Takt 0,25 s, bei Verlust 1 s weiterdrehen.
  Simulation (Servo 120°/s): bis 90°/s im Bild, vorher ab 40°/s verloren. Am echten pib nicht getestet.
  Am echten pib: Kopf pendelte ständig ±45° (Annahme „Kopf steht beim Befehl“, keine Bildverzögerung, Sprünge der Erkennung
  bei 2 Personen trieben w hoch). Jetzt: Servomodell SERVO_GRAD_S 60, Kopfstellung von vor BILD_VERZOEGERUNG_S 0,2 s, w stark
  geglättet (0,3), Sprung > 15° → w = 0, Vorhersage erst ab 8°/s, Verstärkung 0,5, Schritt ≤ 15°, Weiterdrehen 0,5 s.
  Simulation mit Rauschen/Fehlsprüngen, Servo 30–120°/s, Verzögerung 0,1–0,25 s: kein Pendeln. Am echten pib nicht getestet.
- Mimik bei der Kalibrierung (Nutzerwunsch 06.12.): neue Stimmung „angestrengt“; marker_live `stimmung_setzen(name, sek)` →
  `/gesicht.json` {"stimmung"}; augen.js übernimmt die Vorgabe einer erreichbaren Quelle (Vorrang vor Einstellung).
  kalibrierung_aufnehmen: Haltung anfahren 50 % angestrengt, Kopfsuche angestrengt, gefunden erstaunt 2,5 s, nicht gesehen
  skeptisch 3 s, Not-Halt erstaunt, Ende freundlich. Kette Server→Augen mit Playwright getestet, am echten pib nicht.

## Kamera (03.12.2026)

- Marker kleben dauerhaft auf beiden Handrücken (auch zur Veranschaulichung für Schüler).
- `kamera/marker_live.py`: läuft auf dem Pi (alles im git-Clone ~/pib-reinforced, venv ~/pib-reinforced/.venv aus
  kamera/requirements.txt – Nutzer will alles in einem Repo, keine Extra-Ordner wie ~/pib-kamera; depthai v3 + opencv-headless),
  OAK Camera CAM_A 1280×960 (4:3, kein Beschnitt), K/D aus Werkskalibrierung, ArUco 4X4_50,
  40 mm, solvePnP IPPE_SQUARE, MJPEG + /pose.json auf Port 8080; `--test` ohne Kamera
  (künstlicher Marker, Lage auf 1 mm genau zurückgerechnet). Vorher isento-Container stoppen.
  An echter Kamera getestet (03.12.): Marker wird gut erkannt. Container heißt `multirepo-ros-camera-1`,
  pib-backend des Nutzers erwartet **Hundertstel Grad** auf /apply_joint_trajectory (Docker-Log:
  Cerebra schickt elbow 5500.0, unsere Radiant-Werte wurden als ~0 cdeg ausgeführt → Arm fuhr in die
  Nullstellung, weitere Haltungen ohne Bewegung). Also überall `--einheit centi`; pib-sdk (Radiant)
  passt nicht zu dieser Backend-Version.
- Automatische Kalibrierung: `kalibrierung/posen_erzeugen.py` (15 Haltungen im Zwilling: Marker im
  Blickfeld, ≤60° schräg, keine Kollision mit Rumpf/Kopf auch auf dem Weg, Start/Ende Grundpose;
  Annahme Kamera blickt geradeaus, Kopf 0, Handgelenk 0) → `posen_rechts.json`.
  `kamera/kalibrierung_aufnehmen.py` (Pi, roslibpy): fährt Haltungen in 20 Zwischenschritten
  (Gelenke synchron), misst je 30 Markerlagen → `messung_<datum>/messung.json`.
  `kalibrierung/auswerten.py` (PC, scipy): Versätze shoulder_horizontal/upper_arm/elbow + Kamera-
  und Markerlage; shoulder_vertical nicht trennbar von Kameralage (fix 0; Brust-Marker ID 2 könnte
  helfen), lower_arm/wrist stecken in Markerlage. Simulation: findet Versätze auf ~1° genau.
  `pib_kinematik.py`: Vorwärtskinematik aus viewer/modell/pib4.json, `kette()` schnell.
- Messung 1 (03.12., 8 von 15 Haltungen, Kopf gerade; Rest außerhalb des Bildes): ohne Skala
  Restfehler bis 60 mm. Mit Skala und ohne Haltungen 5/6 (Ausreißer, 44–55 mm): Restfehler 4–10 mm,
  2–4°; Ellbogen-Versatz ca. −16° (passt zu Beobachtung 10–20°), Skalen 0,80 (sh_vert) … 0,95 –
  Gelenke drehen offenbar weniger als befohlen. Kamera blickt laut Schätzung ~15–20° nach oben →
  Kopfsuche in kalibrierung_aufnehmen.py eingebaut (Kopfwinkel werden gespeichert, auswerten.py
  rechnet Kopfkette des Zwillings ein und bestimmt die Kopf-Drehrichtungen). Zu wenig Daten für
  belastbare Werte → kompletter Lauf mit Kopfsuche nötig.
- Messung 2 (03.12., alle 15 Haltungen, Kopf meist tilt −15; Dateien in kalibrierung/messungen/):
  Wiederholgenauigkeit des echten Arms ~1 cm (gleiche Haltung in beiden Läufen bis 10 mm versetzt).
  Restfehler auch mit Skala im Median ~10–16 mm, Haltung 12 (lower_arm −86) in beiden Läufen 6–7 cm
  daneben (physische Ursache? Anstoßen/Endanschlag/Kabel – Nutzer fragen). Versätze je nach Modell
  instabil (Ellbogen −3…−18°). Auffällig: shoulder_vertical erreicht bei positiven Werten (Arm heben)
  nur ~50–70 % des Befehls, sonst ~85–95 % → Servo unter Last zu schwach/weich (Diagnose: freie
  sv-Abweichung je Haltung erklärt fast alles, max. 12 mm). Kopf: tilt-Vorzeichen +1 (Cerebra = Zwilling).
  Folgerung: offene Steuerung nach Modell nur auf ~1–3 cm genau → Greifen braucht Rückkopplung über
  die Kamera (Hand-Marker + Würfel, wie im isento-Video); RL-Beobachtung relativ Hand↔Würfel aus Kamera.

- Linker Arm (04.12.2026): Cerebra links: shoulder_vertical_left + shoulder_horizontal_left invertiert, upper_arm/
  elbow/lower_arm/wrist nicht. Erste Herleitung daraus (sv +1, sh −1, Grundpose sv/sh +90) war FALSCH: Arm fuhr
  nach hinten. Test am echten pib: sv_left −90 = hängt, +30 = nach vorn gehoben → nur sv −1, sh +1 passt, d. h.
  Schulter gespiegelt. Zweiter Test (Kalibrierskript): Ober- und Unterarm drehten falsch herum. Regel, die alles
  erklärt: Servos drehen links wie rechts, gespiegelt nur, wo ein Motor auf genau einer Seite in Cerebra invertiert
  ist (sv, sh, elbow); ua, la, wrist auf keiner Seite invertiert → nicht gespiegelt. LINKER_ARM sv −1, sh +1, ua −1,
  el −1, la −1, wr −1 (wrist nur nach Regel); Grundpose links = rechts (−90, −90, elbow 55). Damit läuft die linke Kalibrierung am echten pib (Nutzer bestätigt 04.12.2026, 14:10). Hinweis: shoulder_vertical hebt den hängenden Arm nach vorn; nur
  aus der Nullstellung (Arm waagerecht seitlich) wirkt es wie Drehen um die Längsachse. Zwilling-Achsen gespiegelt:
  links = SPIEGEL·rechts mit SPIEGEL = [−1,−1,−1,1,−1,1] (sv, sh, ua, el, la, wr; Geometrie, unabhängig von Cerebra).
  Modell nicht exakt symmetrisch: Körpermitte bei x ≈ −0,013, Bauteil-Ursprünge links anders → Kollisionsprüfung
  in posen_erzeugen.py mit Bauteilmitten. Linkes Handflächen-Bauteil = gespiegelt mit z umgekehrt (Marker links
  bei (−0,014; −0,047; +0,026)). Viewer: Ellbogen-Grenze beim Ziehen und Neustarts in Zwilling-Richtung,
  beide Arme folgen < 1 mm.
- Kalibrierung beide Seiten (04.12.2026): `posen_erzeugen.py --seite`, `kalibrierung_aufnehmen.py --seite`
  (Marker-ID 0/1, fragt Grundpose ab, Einheit Standard jetzt centi), `auswerten.py` liest die Seite aus der Datei.
  Kopf folgt der Hand (Nutzer-Idee): je Haltung Kopfwinkel per Newton auf Bildmitte (±35° drehen, −25…+35°
  neigen, 5°-Raster), fährt mit; turn-Vorzeichen ungeprüft → Gegenrichtung wird automatisch probiert und gemerkt.
  Simulation: Versätze auf 0,1–0,3° (vorher ~1°). Marker ≤ 55° schräg.
- Messung links (04.12.2026 14:10, `kalibrierung/messungen/20261204_1410_links.json`, 14/15 Haltungen): Vorzeichen-
  Test aller Kombinationen sh/ua/el/la → aktuelle LINKER_ARM am besten. turn_head_motor dreht andersherum als im
  Zwilling (eindeutig) → `KOPF` in pib_gelenke.py (turn −1, tilt +1), Viewer und Haltungen angepasst. Restfehler
  Median 35 mm, aber fast nur durch 3 Haltungen mit Kopfneigung −40 (per Kopfsuche erreicht); ohne sie Median 18,
  max 27 mm (mit Skala). shoulder_horizontal_left-Versatz stabil ca. −8…−9°, übrige Versätze unsicher. Kopfsuche
  jetzt auf Neigung −30…+40 begrenzt. Linker Marker-Halter wackelt (Drehfehler bis 15–19°) – Klebeband prüfen.
- Haltungen natürlicher (Nutzer: Pose 11 links „sehr unnatürlich“): Ellbogen höchstens auf Schulterhöhe, Hand nicht
  über Kopfhöhe (Schulter + 15 cm), Drehgelenke ±70, sv/sh ≤ 60; Kollision wie im Viewer (Oberflächenpunkte, 1 cm,
  Kopf in seiner Stellung). Aufnahme: `s` überspringt eine Haltung.
- Aufnahme sanfter/schneller (05.12.2026, Nutzer: lange Wartezeiten, ruckartig, Roboter schaukelt): Ursache waren
  blockierende Dienstaufrufe je Motor (~50–100 ms) in 20 Zwischenschritten mit linearem Verlauf. Jetzt Minimum-
  Jerk-Verlauf, 10 Hz, Befehle asynchron (max. 40 offen), Dauer aus größtem Gelenkweg (`--tempo` 30°/s Spitze,
  min. 1 s), danach `ruhig_warten` bis Markerlage 6 Bilder lang < 2 mm schwankt (max. `--warten`), 15 Bilder je
  Haltung. Mit Attrappe getestet (Endwerte exakt, keine offenen Anfragen), am echten pib noch nicht.
- Augen während der Kalibrierung (05.12.2026, Nutzerwunsch): marker_live liefert `/gesicht.json` (CORS) mit
  u/v/abstand des zuletzt gesehenen Markers (null nach 2 s) → augen/?quelle=http://localhost:8080/gesicht.json.
  kalibrierung_aufnehmen liest die Kamera jetzt in einem Hintergrund-Thread (Klasse `Kamera`), damit Livebild und
  Augen auch während der Fahrt aktuell bleiben; messen/ruhig_warten holen Funde von dort. Mit --test geprüft.
- Ein Kalibrierlauf für beide Arme (05.12.2026, Nutzerwunsch): `kalibrierung_aufnehmen.py` Standard `--seite beide` =
  rechts (15) → links (15, anderer Arm in Grundpose) → 4 Haltungen mit beiden Händen zugleich (`posen_beide.json`, aus
  `posen_erzeugen.py --seite beide`: Paare mit Händen 12–30 cm auseinander, Kopf auf Mitte, beide im Bild ≤ 55° schräg,
  Arme ≥ 5 cm auseinander auch auf dem gemeinsamen Weg aus der Grundpose; jede über die Grundpose). Jeder Eintrag in
  messung.json hat "seite" (bei beiden zugleich zusätzlich "zugleich": Nr.). `auswerten.py` rechnet alle Arme gemeinsam
  (eine Kameralage, je Arm Versätze/Markerlage/Skalen), nimmt mehrere Dateien, Kopf-Vorzeichen (−1, 1) zuerst.
  Simulation beide Arme: Versätze auf ≤ 0,4°. Ablauf mit Attrappen getestet, am echten pib noch nicht.
- Pi-Komfort (05.12.2026): `kamera/kamera_container.py` – marker_live, kalibrierung_aufnehmen, personen_folgen halten
  `multirepo-ros-camera-1` selbst an (nur wenn er lief) und starten ihn per atexit wieder (auch SIGTERM/SIGHUP =
  SSH-Abbruch); `--container ""` = nicht anfassen; braucht docker-Gruppe. Nutzer startet Kalibrierung per SSH.
  Augen beim Booten: `augen/kiosk_einrichten.sh` (pib-viewer-Dienst falls fehlend + ~/.config/autostart/
  pib-augen.desktop, Chromium-Kiosk, wartet auf Port 8000). augen.js nimmt mehrere Quellen (?quelle=a,b, erste mit
  Treffer zählt, 500-ms-Timeout): 8080 (Marker/Kalibrierung), 8081 (Personen). Am echten Pi noch nicht getestet.
- Video aus pibs Sicht (05.12.2026, Nutzer will GIF für die README: Handyvideo + Kamerasicht): kalibrierung_aufnehmen
  schreibt `kamera.mp4` (640×480, 15 fps, Echtzeit, beschriftete Bilder) in den Messordner, nur mit `--video` (Nutzer: nicht immer, nur fürs Promo-GIF).
- Erster Komplettlauf beide Arme (05.12.2026 15:50): 12:48 min, Bewegungen langsam/abgehackt, pib schaukelte; Konsole
  voller „Timeout“ bei /apply_joint_trajectory → pib-backend schafft die 10-Hz-Zwischenziele nicht. Links lange
  Kopfsuchen. Jetzt: je Motor EIN Befehl wie Cerebra (Wartezeit 0,25 s + Weg/200°/s, `--sanft` = alt), ohne Marker
  sofort Kopfsuche (zur Arm-Seite zuerst, 0,5 s je Probe), gefundener Kopfversatz je Seite gemerkt. Ablauf automatisch,
  0,5 s Pause (`--pause`), `--schrittweise` = alte Nachfrage. Not-Halt: Enter im Terminal oder roter Knopf im Livebild
  (POST /nothalt, `ml.not_halt`) → keine Befehle mehr, keine Rückfahrt; Strg+C = Abbruch + Grundpose. depthai-Absturz am
  Ende des Laufs (MessageQueue closed, Crashdump) – beobachten.
- Begriffe (Nutzer, 06.12.): unser Knopf = **Not-Halt** (keine Befehle mehr, Motoren halten Stellung); **Not-Aus** =
  Strom weg (Netzstecker), Arme krachen herunter. pib 4 Edu hat keinen eigenen Servo-Schalter. Umbenannt: `ml.not_halt`,
  POST /nothalt, `NotHalt`, Knopf „NOT-HALT“.
- Test am echten pib (05.12.2026 16:28): Not-Halt funktioniert. Kopfsuche zu schnell für die Markererkennung (Kopf
  schwenkte weiter, bevor ein Bild ausgewertet war) → `Kamera.sieht` zählt Bilder statt Sekunden (2 verwerfen, dann
  4 prüfen; nach der Armfahrt 6), dazu 0,4 s Ausschwingen je Suchschritt (`KOPF_BERUHIGEN`).
  Nutzer: Marker am Bildrand reicht nicht (geht bei kleiner Bewegung verloren) → `zentrieren()`: Kopf holt Marker auf
  ±8°/±6° in die Mitte (Winkel aus tvec, Richtung `ZENTRIER_RICHTUNG` turn −1/tilt −1, prüft und dreht selbst um,
  fährt bei Verlust zurück), halbe Korrektur in `kopf_versatz` je Seite. Nutzer: Kopf schwenkte nach oben, obwohl Hand
  unten, wild hoch/runter → KOPF_SUCHE zuerst unten + zur Arm-Seite in Nachbarschritten, oben zuletzt; vorher Richtung
  der letzten Sichtung (`Kamera.zuletzt`, < 4 s).

## Software-Stand echter pib (06.12.2026)

- Installation des Nutzers war tatsächlich pib-backend **v0.6.0** (02.08.2026, nicht Jan.), Container nur am 26.10.
  neu erstellt. Update im Nov. scheiterte still: isento hat die Git-Historie umgeschrieben (forced update),
  `update-pib` macht `git pull --ff-only` → Abbruch. Lösung: `git reset --hard origin/main` in ~/app/pib-backend
  und ~/app/cerebra (beide sauber), dann `update-pib`. Alte Images als `<name>:vor-update` getaggt.
- **Ab jetzt testet der Nutzer alles mit pib 4 Edu auf v0.7.19** (in READMEs vermerkt). v0.7.19: Radiant am ROS-
  Rand, Standard-JointTrajectory mit allen Gelenken (Legacy-Zip N Namen/N Punkte geht auch), Antwort je Motor,
  /joint_states, Software-Trajektorien (PCHIP, 100 Hz, Worker-Thread, abbrechbar; Bricklet-Rampe dabei scharf),
  „invert“ ersetzt durch upper_endpoint-Zuordnung → Drehrichtungen (pib_gelenke.py) nach Update neu prüfen,
  dann Standard-Einheit in Skripten/Viewer auf rad umstellen und Backend-Takt messen (Messskript geplant).
- Update auf v0.7.19 per `setup-pib.sh --pib4edu` (v0.6.0 → v0.7 braucht Host-Einrichtung: /etc/pib_hardware_variant,
  /var/lib/pib-voice-egress/view, Hermes; Standard-Variante wäre pib5edu!). DB ~/app/data/pibdata.db bleibt (Migration
  invert=True → upper_endpoint 'min'). **Nutzer will isentos lokale KI-Dienste (Whisper, ONNX-Modelle, Hermes,
  pib_mcp_server) behalten** – unsere Skripte fügen sich daneben ein; nur die OAK wird zeitweise belegt (Container-Stopp).
- Update-Probleme 06.12. (dokumentiert in docs/04-pib-software-aktualisieren.md): alte `multirepo-*`-Container
  belegten Port 9090 (Projektname jetzt `pib-backend-*`); ~/.local/bin/hermes war root-eigener leerer Ordner (Docker-
  Bind seit Aug.), ~/.hermes root → Hermes/pib-sdk/MCP/Marimo „Permission denied“. Fix: multirepo-Container rm -f,
  rmdir hermes, chown -R pib ~/.local ~/.hermes, setup-pib.sh --pib4edu erneut. Nutzer war sehr frustriert (3 h).
- Danach: Motor-Container startete vor flask-API → relay_control/motor_control tot (docker restart motors half);
  rosbridge lief, gab aber Port 9090 nicht frei (aus dem gescheiterten Lauf) → Cerebra steuerte nichts.
  Fix `docker compose up -d --force-recreate rosbridge-ws`. Danach fährt pib Posen aus Cerebra (06.12. 16:41).
- 06.12. 16:48: Viewer schickte noch centi an v0.7.19 → „Mist“ (meine Empfehlung ohne Hinweis). Standard jetzt **rad** in
  kalibrierung_aufnehmen.py und Viewer (Speicher-Schlüssel `einheit_v07`, alte Browser-Einstellung wird ignoriert).
  Cerebra-Motoreinstellung sh_left: „Vorne −90 / Hinten 90“ = upper_endpoint min = altes invert → Richtungen übernommen.
  Cerebras neue 3D-Ansicht nutzt pib-5-Modell (pib-3d v0.11.6) → zeigt falsche Haltung für pib 4, nur Anzeige.
- Nach jedem Booten (07.12. wieder): Motor-Container vor API → Cerebra „Error! SSR could not be set“. Dienst `pib-motoren`
  (`pi/motoren_dienst_einrichten.sh` → systemd oneshot → `pi/motoren_nach_start.sh`: wartet auf ros-motors + flask-app + API
  :5000, prüft Log auf „Now Running RELAY_CONTROL“/„failed to load bricklets“, restart nur bei Bedarf). Mit Attrappe getestet.
- Kamera-Container heißt seit v0.7 `pib-backend-ros-camera-1` → kamera_container.py sucht Standard "auto" (Name enthält
  ros-camera), sonst X_LINK_DEVICE_ALREADY_IN_USE.
- Erster Lauf auf v0.7.19 (06.12. 16:52, rad, `kalibrierung/messungen/20261206_1652_beide.json`, 25 Lagen): Drehrichtungen
  stimmen weiter – ohne die 2 verwackelten „zugleich“-Lagen Restfehler Median 12–13 mm (rechts 14, links 9 Haltungen).
  Fehler: zentrieren() drehte ZENTRIER_RICHTUNG um, wenn der Marker nach einem Schritt kurz verloren war → Kopf neigte
  nach oben / pendelte (links Haltung 3, 11). Jetzt: Verlust → zurück, abbrechen, nichts umdrehen; umdrehen nur bei
  > 3° schlechter. Beide Hände zugleich: 12 Servos gleichzeitig → Spannungseinbruch, pib zuckt (OAK-Absturz am Ende
  evtl. dadurch) → `fahren_gestaffelt` (erst rechts, dann links, dann Kopf), auch Rückfahrt in die Grundpose.
- Nutzer: Cerebra hebt beide Arme ohne Zucken → Cerebra schickt eine Pose als EINE Nachricht (joint_names = alle,
  1 Punkt mit allen Positionen, time 0; cerebra `fromMotorPositions`). v0.7.19 lehnt Legacy-Zip (N Namen/N Punkte) ab,
  Einzelmotor-Nachrichten gehen. kalibrierung_aufnehmen `Arm.senden` schickt bei rad jetzt so (eine Anfrage je Haltung),
  centi weiter je Motor. Ablehnungen werden je Motor (results: error_code/detail) gemeldet. fahren_gestaffelt bleibt.
- Viewer liest jetzt `/joint_states` (sensor_msgs/JointState, rad, throttle 100 ms) wie Cerebras 3D-Ansicht
  (cerebra robot-3d: jointStatesReceiver$ + Telemetrie, Modell aus /api/robot-model = pib 5). Übernimmt nur Änderungen
  > 0,2°, nicht während Senden/Ziehen; /joint_trajectory weiter mit. Getestet mit Playwright + Fake-rosbridge (Port 9093).
  Nutzer fragte „MQTT?“ → nein, ROS-2-Topic (DDS), im Browser über rosbridge-WebSocket.
- Ansagen während der Kalibrierung (Nutzerwunsch 06.12.): Klasse `Sprecher` → Dienst `/play_audio_from_speech`
  (`datatypes/PlayAudioFromSpeech`: speech, gender Female/Male, language "German", join False, tts_engine "supertone" =
  lokal, voice_id/turn_id leer). Ansagen: Start, Abschnitt, „Haltung n.“, „Ich suche meine Hand.“, „Hand gefunden.“ /
  „Ich sehe meine … Hand nicht.“, „Beide Hände gefunden.“, Not-Halt, „Fertig …“. `--stumm`, `--stimme`. Fehler → einmal
  warnen, still weiter. Whisper = Spracherkennung (nicht Ausgabe). Mit Attrappe getestet, am echten pib nicht.
- Lauf 07.12. 12:01 (`kalibrierung/messungen/20261207_1201_beide.json`, 33 Lagen, rechts 15/15, links 11/15): Sprache kam stark
  verzögert → Standard aus (`--sprechen`). Beide Hände zugleich ohne Zucken; aber Rückfahrt in die Grundpose zwischen den
  Haltungen unnötig. Kopf musste immer 10–15° weiter zur Arm-Seite/tiefer als geplant: Planer ließ Kopf gerade, solange Hand
  irgendwo im Bild, und begrenzte auf ±35 → zentrieren() korrigierte, kopf_versatz summierte das → nahe Hand mittig (links 15)
  verfehlt, Suche zuerst zur Arm-Seite. Jetzt: Planer zielt immer auf Bildmitte, Kopf ±50/−30…+40 (`--kopf-neu` rechnet nur Köpfe
  neu, Arme bleiben); posen_beide neu als Kette mit direkten Wegen (`direkt`), Wegprüfung linear + gleich schnell; Aufnahme
  schickt beide Arme + Kopf in einem Befehl (`fahren_beide`, `--gestaffelt` = alt), Suche: erst geplanter Kopf ohne Versatz,
  dann symmetrisch nah→fern; Versatz ±10°. OAK-Absturz am Ende: Pipeline lief noch, als atexit den Kamera-Container startete →
  `ml.kamera_beenden()` vorher. Auswertung dieses Laufs: rechts Median 18 mm, links 26 mm (schlechter als 06.12., Kopf oft am
  Anschlag ±50 – Kopfkette dort ungenau?).
- Tempo der Servos regelt die Tinkerforge-Platine (velocity/acceleration/deceleration je Motor in Cerebra,
  set_motion_configuration); 10-Hz-Zwischenziele starteten die Rampe jedes Mal neu → Ruckeln.

## RL neu ausgerichtet (03.12.2026 abends, mit Nutzer besprochen)

- Hand zu einem Kamerapunkt bringen = IK + Kamera-Rückkopplung, kein RL nötig. RL nur für das, was keine
  Formel kann: Durchhang/Spiel der Servos ausgleichen (Nutzer: wichtigstes Beispiel, langer Arm) und den Griff.
- Neue Aufgabe **Übergabe** (`pib_uebergabe_env.py`, `worlds/pib_uebergabe.wbt`, Standard in trainieren/abspielen/
  test_umgebung; Podest-Aufgabe über `--aufgabe greifen` bzw. `test_umgebung.py greifen`): Mensch hält 7-cm-Würfel
  (20 g) an weicher Feder (8 N/m, Dämpfung 0,3 – größer wird bei 16 ms instabil, Schwerkraft ausgeglichen,
  Zittern 4 mm, per Supervisor addForce je Simulationsschritt); lässt los bei Griff ≥ 0,6 und ≥ 3 Handteilen in
  Kontakt (Kontakte über roboter.getContactPoints + Nähe zum Würfel; Würfel-eigene Kontakte liefern nur die
  Würfel-ID). Erfolg: 45 Schritte (≈3 s) gehalten. Start BEREIT = rad[−30,75,0,20,−73,−30] (Handfläche oben,
  Finger vorn), Würfel 4–14 cm vom Auflagepunkt. Servomodell: Durchhang = Schwerkraft-Drehmoment (∂U/∂q aus
  pib_kinematik, Massen Unterarm 0,35/Hand 0,45 kg) / Steifigkeit (Schulter 15–50, Rest 40–120 N·m/rad) + ±1,5°
  Spiel. Beobachtung ohne wahre Gelenke: Befehle, Würfel relativ zum Auflagepunkt (Rauschen 3 mm + fester
  Kamerafehler), Handnormale/Finger, Griff, letzte Aktion (23). Aktion 6 Gelenk-Deltas + Griff.
  Headless getestet: Feder hält (0,1 cm), Würfel in die Hand + Finger zu → meist gehalten, Training läuft
  (~20 Schritte/s inkl. SAC). pib_kinematik-FK stimmt exakt mit Webots überein.
- Cloud-Training Übergabe (03./04.12.2026, SAC, 200k Schritte ≈ 1,7 h): Testerfolg (10 feste Übergaben) 0 % bis 20k,
  10–30 % bei 30–60k, 50 % bei 80–100k, 70–80 % bei 120–140k, Einbruch 40–50 % bei 160–180k (eine Selbstkollision),
  80 % bei 200k; Training success_rate ~0,75–0,8. Checkpoint cloudtest_200000 nur in der Cloud (nicht committet).
- Headless in der Cloud: xvfb-run webots --batch --mode=fast --no-rendering + webots-controller (USER, WEBOTS_HOME setzen).

## Bekannte Stolpersteine (Details in docs/02)

- pib-backend `pibsim_webots`: Mesh-Pfade `/app/ros2_ws/…` → `resources/`;
  `setup.py` `protos/meshes` → `protos/resources`; Dockerfile-Tippfehler `twget`.
- `webots_ros2` liest Windows-IP aus `/etc/resolv.conf` → bei DNS-Tunneling falsch.
- Firewall-Regel Port 1234 nur für `172.16.0.0/12`.
- Workstation: LM Studio belegt Port 1234 → Webots dort auf Port 1235
  (`port="1235"` in `WebotsLauncher` und `WebotsController` von `pib_launch.py`,
  Firewall-Regel für 1235). LM Studio nicht umstellen (Open WebUI hängt daran).
- Gelenk-Limits rechter Arm im Zwilling (rad, seit 03.12.2026): shoulder_vertical/horizontal ±1.57,
  upper_arm ±1.57, elbow −1.0…1.57 (vorher −0.785; Grundpose braucht Cerebra-Ellbogen 55° = −0.96),
  wrist ±1.05 (vorher ±0.52; echter pib fährt in Cerebra ±90°, mit Spiel). In beiden protos geändert.
  Grundpose Cerebra rechts: shoulder_vertical −90, shoulder_horizontal −90, elbow 55, Rest 0 →
  bestätigt die Vorzeichen. Ellbogen-Nullpunkt evtl. 10–20° Versatz (echt gestreckt bei ~55–65°).
- Drehrichtungen echter pib vs. Zwilling: siehe `pib_gelenke.py` (03.12.2026 geprüft).
- Webots-Bounding-Objects: keine Pose in Pose erlaubt, Transformationen verrechnen.
- Selbstkollision: Kontakt-IDs über Motor → Gelenk → endPoint auf Bauteilnamen
  abbilden; nur Rumpf/Kopf/linker Oberarm zählen (Hand-intern immer Kontakte).
- isento hat in pib-backend einen MCP-Server (`pib_mcp_server`) mit move_motors,
  pib_locate_object u. a. – für die Agenten-Schicht prüfen.

## Nächste Schritte

0. **Modell-Abgleich mit dem echten pib:** Nutzer stellt Posen in Cerebra ein (zuerst:
   Handfläche nach oben vor der Brust, wie beim Abnehmen eines Würfels) und schickt die
   sechs Armwinkel + Gelenkgrenzen + Foto. Winkel im Zwilling einstellen, Handlage
   vergleichen, Achsen/Nullstellungen/Drehrichtungen korrigieren. Hintergrund: In der
   Simulation ist „Handfläche nach oben“ vor der Brust unerreichbar, der echte pib kann
   laut Nutzer aber weiter drehen als ein Mensch.
   Ideen danach: Übergabe aus der Hand (Kamera erkennt Würfel), Nachahmen per
   OAK-D-Armerkennung + Lernen aus Demonstrationen – vorher Kollisionswächter bauen.
   Posenerkennung mit der OAK-D: Nutzer hat es bisher nicht zum Laufen gebracht.
   isento hat dafür in pib-backend `ros_packages/imitation` (hand_teleop_node) und
   `ros_packages/camera/oak_d_lite` (Imitations-Pipeline) – auf Fehler prüfen wie bei
   `pibsim_webots`, sonst eigene Lösung (depthai + Pose-/Handmodell).
   Bekanntes Hindernis: Container `ros-camera` (pib-backend docker-compose, privileged,
   `restart: always`) belegt die OAK-D; sie kann nur von einem Prozess gleichzeitig
   genutzt werden. Für eigenen Code: `docker stop` bzw. `docker update --restart=no`.
   **Entscheidung:** eigene OAK-Pipeline (Netze laufen auf der OAK, z. B. BlazePose
   für Körper/Arm, MediaPipe-Hand), Pi bekommt nur Gelenkpunkte + Tiefe. isento-
   Installation des Nutzers ist von ca. Januar 2026 (alt). pib-eyes-facetrack holt
   Einzelbilder per ROS-Dienst `/get_camera_image` und erkennt Gesichter per Haar-
   Cascade auf der Pi-CPU – nur als Startpunkt. Am pib steckt ein Raspberry Pi 5
   (nicht Pi 4 – die 4 war die pib-Version). depthai-Version
   beachten (isento nutzt depthai v3, viele Beispiele sind für v2).
   **Abgleich 1 (02.12.2026):** Cerebra rechts: shoulder_horizontal −85, shoulder_vertical
   −52, upper_arm 0, elbow 0, lower_arm_rotation 83, wrist 59 → echter pib: Arm fast
   gestreckt nach vorn-unten-außen, Handfläche oben, Finger vorn. Im Zwilling passt die
   Handausrichtung nur mit invertierter shoulder_horizontal und forearm (Nutzer hat in
   Cerebra Motoren invertiert). Lage passt NICHT: im Zwilling Oberarm hängend, Ellbogen
   ca. 90° gebeugt → Nullpunkt-Versatz bei shoulder_vertical und/oder elbow vermutet.
   Handgelenk: echter pib fährt 59°, Modell erlaubt nur ±30° – Hauptgrund, warum
   „Handfläche oben“ in der Simulation unerreichbar schien. Offen: welche Motoren
   invertiert, Foto der Nullstellung (alle Armgelenke 0), Grenzen aus Cerebra.
   **Nullstellung + Einstellungen (03.12.2026):** Fotos: bei 0 Oberarm waagerecht seitlich, Unterarm
   ca. 45–60° schräg hoch, Hand gerade, Handfläche nach vorn, Daumen oben → passt zum Webots-Zwilling
   (Unterarm 45°) – KEIN Nullpunkt-Versatz (frühere Vermutung „hängende Arme“ war falsch, die Abweichung
   kam von falschen Vorzeichen). Cerebra rechter Arm: alle Motoren Pulsbreite 700–2500, −90…+90°,
   Periode 19500 µs (= pib4edu-Standard); nur elbow_right invertiert (Standard: nichts invertiert).
   Einzeltests (+30°) → Vorzeichen Cerebra→Zwilling: shoulder_vertical +1, shoulder_horizontal −1,
   upper_arm −1, elbow −1 (wegen Cerebra-Invertierung), forearm/lower_arm_rotation −1, wrist +1.
   Umgesetzt in `pib_gelenke.py`. Abgleich 1 damit im Zwilling bestätigt (Hand 38 cm vor, 22 cm
   unter, 12 cm außerhalb der Schulter, Handfläche oben, Finger vorn) – am besten mit wrist ≈ 0–30°.
   Handgelenk hat Spiel: bis ca. ±30° kaum Bewegung, sichtbar ab ~60° → echter Winkel < Cerebra-Wert;
   mit Marker-Kalibrierung genauer bestimmen. Greif-Erreichbarkeit der Studie gilt weiter nur
   eingeschränkt (dort Gelenke teils falsch herum angenommen? prüfen).
   **Plan Kalibrierung (Nutzer gefällt):** ArUco-Marker (ca. 4–5 cm, DICT_4X4_50) fest
   auf pibs rechtem Handrücken (Halter drucken). 10–15 Armhaltungen anfahren, je Haltung
   Cerebra-Winkel + Markerpose (OAK, solvePnP mit Werkskalibrierung) speichern. Dann per
   Ausgleichsrechnung gemeinsam bestimmen: Kamera→Rumpf-Transformation UND Nullpunkt-
   Versätze/Drehrichtungen der Armgelenke (Kinematik aus dem Zwilling). Voraussetzung:
   eigene OAK-Pipeline läuft. Perception-Weg: Farbflächenerkennung + SpatialLocationCalculator
   auf der OAK (kein YOLO vorerst). RL bleibt vorerst ohne Kamera.
   Marker-Halter: `kalibrierung/marker_halter_erzeugen.py` (aus pib-stls V4.0.2,
   Handrücken = −y-Seite der Palm-STL, flach bei y = −14). Klemmbügel bei z −38…−26
   (zwischen Daumenwurzel und Fingern), schnappt um die abgerundete Kante. Version 1 gedruckt
   (03.12.): rutschte Richtung Handgelenk (Hand verjüngt sich), schwarze Brücken unsauber.
   Version 2 (Zunge + Zapfen in Schraubensenkungen) vom Nutzer verworfen (zu schwach).
   Version 3: zwei Haken links/rechts vom Mittelfinger-Ansatz in die Fingerlücken (8,7 mm breit,
   Boden ca. z −21), liegen auf der Handfläche auf → kein Rutschen Richtung Handgelenk/seitlich;
   Marker bündig, schwarz nur in den ersten 2 Schichten (0–0,4 mm), Rest weiß (AMS).
   Handgelenk knickt beim echten pib kaum ab. V3 links gedruckt: hält, wackelt aber ~1 cm längs und
   kippt → Nutzer will nicht neu drucken; Lösung: dünnes doppelseitiges Schaumklebeband zwischen
   Platte und Handrücken. Lage Marker↔Hand wird in der Kalibrierung mitgeschätzt, muss nur fest sein. Markerseite muss auf dem Bett liegen. Nicht real
   getestet – zuerst `passprobe_<seite>.stl` drucken. Lippen mit 45°-Fase: ohne Stützen druckbar.
1. Stufe 1 trainieren (300k Schritte), Galerie und Erfolgsquote prüfen
2. Stufe 2: Greifen und Anheben als RL-Aufgabe (Finger in die Aktion)
3. Gelernte Bewegung über `/joint_trajectory` auf echten pib (langsam, Grenzen)
4. pib-Tools als MCP-Server (arm_heben, kopf_drehen, geste_lesen, sagen),
   Schalter echt/Zwilling, Trace-Ansicht für Schüler
5. Gestenerkennung mit der OAK-D Lite als Tool (bisher läuft nur eigene Gesichtserkennung mit Augenverfolgung: FlowTheTensor/pib-eyes-facetrack)

## Konventionen

- **Keine Branches:** immer direkt auf `main` committen und pushen.
- Vorher andere Webots-Instanzen schließen (sonst Port 1235 → `--port=1235`)
- Webots-Controller unter Windows starten mit
  `webots-controller.exe --robot-name=pib <skript>.py`
- `checkpoints/`, `galerie/`, `logs/` nicht committen
- Belohnung bleibt in `_belohnung()` kurz und lesbar (Unterrichtsmaterial)
