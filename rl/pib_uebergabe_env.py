"""
pib_uebergabe_env.py – Gymnasium-Umgebung: ein Mensch hält pib einen Würfel hin, pib nimmt ihn.

Wird als Webots-Controller ausgeführt (worlds/pib_uebergabe.wbt, Roboter "pib" mit
controller "<extern>" und supervisor TRUE).

Arbeitsteilung (so ist es am echten pib geplant)
  Kamera + inverse Kinematik bringen die offene Hand grob vor den Würfel. Das kann man
  ausrechnen, dafür braucht man kein Lernen. Diese Umgebung beginnt danach: Die Hand ist
  schon in der Nähe (4–14 cm), Handfläche nach oben. pib lernt
    1. die letzten Zentimeter, obwohl der Arm nicht genau dorthin fährt, wohin er soll
       (siehe „Servomodell“) – die Kamera sieht, wo die Hand wirklich ist, und pib gleicht aus,
    2. das Zugreifen: Finger im richtigen Moment schließen, damit der Würfel in der Hand bleibt.

Der Würfel in der Hand des Menschen
  Er schwebt nicht starr, sondern hängt an einer weichen Feder (wie in einer echten Hand):
  Stößt pib dagegen, gibt er etwas nach. Die Hand zittert leicht. Der Mensch lässt los,
  sobald pib den Würfel mit mehreren Fingern umschließt. Erfolg: Der Würfel bleibt danach
  drei Sekunden in pibs Hand. Fällt er herunter, ist die Episode vorbei.

Servomodell (warum man das Lernen hier überhaupt braucht)
  Die echten Servos geben unter Last nach – bei der Kalibrierung erreichte die Schulter beim
  Heben nur 50–70 % des Befehls, der ganze Arm lag 1–3 cm daneben. Nachgebildet: Jedes Gelenk
  hängt um (Last ÷ Steifigkeit) durch, die Steifigkeit wird je Episode zufällig gewählt, dazu ein
  kleines Spiel (±1,5°). pib bekommt NICHT die wahren Gelenkwinkel, nur seine Befehle und das,
  was die Kamera sieht: wo die Hand relativ zum Würfel ist (mit Messrauschen).

Koordinaten: relativ zu pib, x = pibs linke Seite, vorne = −y, z = oben, Ursprung = Standfläche.

Für Schüler: Belohnung in _belohnung(), Aufgabe und Servomodell in den Konstanten unten.
"""

import os
import sys

import numpy as np
import gymnasium as gym
from gymnasium import spaces
from controller import Supervisor

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # Repo-Hauptordner
from gemeinsam.pib_kinematik import Kinematik  # noqa: E402

# ---------------- Aufgabe ----------------
GELENKE = ["shoulder_vertical_right", "shoulder_horizontal_right", "upper_arm_right",
           "elbow_right", "forearm_right", "wrist_right"]
FINGER_BEUGEN = ["thumb_right_proximal", "thumb_right_distal", "index_right_proximal", "index_right_distal",
                 "middle_right_proximal", "middle_right_distal", "ring_right_proximal", "ring_right_distal",
                 "pinky_right_proximal", "pinky_right_distal"]
DAUMEN_DREHEN = "thumb_right_opposition"
BEREIT = np.radians([-30, 75, 0, 20, -73, -30])   # Handfläche oben, Finger vorn, vor der rechten Brust
WUERFEL = 0.07                                     # Kantenlänge (echte Würfel: 7 cm)
HANDMITTE = 0.045                                  # Handflächenmitte: so weit vom Handgelenk zu den Fingern
AUFLAGE = WUERFEL / 2 + 0.003                      # Würfelmitte über der Handfläche, wenn er aufliegt
START_ABSTAND = (0.04, 0.14)                       # so weit ist der Würfel anfangs vom Auflagepunkt weg
SERVO_TEMPO = 1.75                                 # rad/s (ca. 100 °/s)
FARBEN = [(0.25, 0.8, 0.3), (0.95, 0.35, 0.65), (0.98, 0.55, 0.15), (0.98, 0.85, 0.2)]   # grün, pink, orange, gelb

# Mensch
FEDER = 8.0               # N/m: so fest hält der Mensch den Würfel (0,1 N Druck = 1,2 cm Nachgeben)
DAEMPFUNG = 0.3           # N·s/m (größer wird bei 16-ms-Schritten instabil)
ZITTERN = 0.004           # m: leichtes Zittern der Hand
LOSLASSEN_GRIFF = 0.6     # pib muss die Finger mindestens so weit geschlossen haben …
LOSLASSEN_TEILE = 3       # … und den Würfel mit so vielen Teilen der Hand berühren
HALTEN_SCHRITTE = 45      # Erfolg: so lange (≈ 3 s) bleibt der Würfel nach dem Loslassen in der Hand

# Servomodell
STEIFIGKEIT_SCHULTER = (15.0, 50.0)   # N·m/rad (zufällig je Episode) – Schulter ist am schwächsten
STEIFIGKEIT_REST = (40.0, 120.0)
SPIEL = np.radians(1.5)               # zufälliger fester Fehler je Gelenk und Episode
MASSEN = {"urdf_elbow-lower_2": 0.35, "urdf_palm_right": 0.45}   # kg, grob: Unterarm, Hand

# Teile, deren Berührung als Selbstkollision zählt (Endung _2 = rechter Arm, ohne = linker Arm)
KOLLISION_TEILE = {"urdf_body", "urdf_head", "urdf_head_base", "urdf_camera_link",
                   "urdf_shoulder_vertical", "urdf_shoulder_horizontal", "urdf_elbow-upper", "urdf_elbow-lower"}
HAND_TEILE = {"urdf_palm_right", "urdf_thumb_rotator_right"} | \
             {f"urdf_finger_{art}_{i}" for art in ("proximal", "distal") for i in range(6, 11)}


class PibUebergabeEnv(gym.Env):
    metadata = {"render_modes": []}

    def __init__(self, max_schritte=200, max_delta=0.03, unterschritte=4, kamera_rauschen=0.003,
                 servomodell=True):
        super().__init__()
        self.sup = Supervisor()
        self.dt = int(self.sup.getBasicTimeStep())
        self.max_schritte = max_schritte
        self.max_delta = max_delta              # rad pro Regelschritt
        self.unterschritte = unterschritte      # Simulationsschritte pro Regelschritt (4 x 16 ms)
        self.kamera_rauschen = kamera_rauschen  # m
        self.servomodell = servomodell

        self.roboter = self.sup.getSelf()
        self.R0 = np.array(self.roboter.getOrientation()).reshape(3, 3)
        self.p0 = np.array(self.roboter.getPosition())
        self.motoren = [self.sup.getDevice(n) for n in GELENKE]
        self.unten = np.array([m.getMinPosition() for m in self.motoren])
        self.oben = np.array([m.getMaxPosition() for m in self.motoren])
        self.finger = [self.sup.getDevice(n) for n in FINGER_BEUGEN]
        self.finger_max = np.array([m.getMaxPosition() for m in self.finger])
        self.daumen = self.sup.getDevice(DAUMEN_DREHEN)

        self.teile = self._teile_namen()
        self.hand = self._oberes_teil("index_right_proximal")
        self.wuerfel = self.sup.getFromDef("WUERFEL")
        self.wuerfel.getField("translation")    # prüft, dass die Welt stimmt
        self.wuerfel_farbe = self.sup.getFromDef("WUERFEL_FARBE").getField("baseColor")
        self.menschenhand = self.sup.getFromDef("MENSCHENHAND")
        self.masse = self.wuerfel.getField("physics").getSFNode().getField("mass").getSFFloat()

        # Für das Servomodell: Vorwärtskinematik ohne Webots (gleiche Maße wie der Zwilling)
        kin = Kinematik()
        self.ketten = {teil: kin.kette(teil) for teil in MASSEN}

        # Aktion: 6 Gelenke (Änderung) + Griff (-1 = offen, 1 = zu)
        self.action_space = spaces.Box(-1.0, 1.0, shape=(7,), dtype=np.float32)
        # Befehle, Würfel relativ zur Hand, Handnormale, Fingerrichtung, Griff, letzte Aktion
        self.observation_space = spaces.Box(-5.0, 5.0, shape=(6 + 3 + 3 + 3 + 1 + 7,), dtype=np.float32)
        self.q_soll = BEREIT.copy()
        self.griff = 0.0
        self.letzte_aktion = np.zeros(7)
        self.schritte = 0

    # ---------------- Koordinaten, Teile ----------------
    def lokal(self, p):
        return self.R0.T @ (np.asarray(p) - self.p0)

    def welt(self, p):
        return self.R0 @ np.asarray(p) + self.p0

    def _oberes_teil(self, motor):
        knoten = self.sup.getFromDevice(self.sup.getDevice(motor)._tag)
        while knoten is not None and knoten.getTypeName() != "Solid":
            knoten = knoten.getParentNode()
        return knoten

    def _teile_namen(self):
        namen = {}
        for i in range(self.sup.getNumberOfDevices()):
            knoten = self.sup.getFromDevice(self.sup.getDeviceByIndex(i)._tag)
            if knoten is None or knoten.getTypeName() != "RotationalMotor":
                continue
            gelenk = knoten.getParentNode()
            for teil in (gelenk.getField("endPoint").getSFNode(), gelenk.getParentNode()):
                if teil is not None:
                    namen[teil.getId()] = teil.getField("name").getSFString()
        return namen

    def hand_lage(self):
        """Handflächenmitte, Normale (aus der Innenfläche heraus), Fingerrichtung – die wahre Lage."""
        R = self.R0.T @ np.array(self.hand.getOrientation()).reshape(3, 3)
        normale, finger = R[:, 0], -R[:, 1]
        return self.lokal(self.hand.getPosition()) + HANDMITTE * finger, normale, finger

    def auflagepunkt(self):
        mitte, normale, _ = self.hand_lage()
        return mitte + AUFLAGE * normale

    def kontakte(self):
        """(Selbstkollision?, Menge der Handteile, die den Würfel berühren)

        Webots meldet Berührungspunkte je Bauteil des Roboters. Ein Handteil berührt den Würfel,
        wenn sein Berührungspunkt am Würfel liegt (nicht weiter als eine halbe Raumdiagonale)."""
        selbst, handteile = False, set()
        wuerfel = np.array(self.wuerfel.getPosition())
        for k in self.roboter.getContactPoints(True):
            name = self.teile.get(k.getNodeId(), "")
            if name in KOLLISION_TEILE:
                selbst = True
            elif name in HAND_TEILE and np.linalg.norm(np.array(k.getPoint()) - wuerfel) < WUERFEL * 0.9:
                handteile.add(name)
        return selbst, handteile

    # ---------------- Servomodell ----------------
    def durchhang(self, q):
        """Wie weit jedes Gelenk unter der Last des Arms nachgibt (rad).

        Last = Schwerkraft-Drehmoment am Gelenk: τ = ∂(Lageenergie)/∂q, numerisch aus der
        Vorwärtskinematik. Durchhang = τ / Steifigkeit, Richtung: nach unten."""
        def energie(qq):
            winkel = dict(zip(GELENKE, qq))
            return sum(m * 9.81 * self.ketten[t](winkel, grenzen_beachten=False)[2, 3] for t, m in MASSEN.items())
        e0, tau = energie(q), np.zeros(len(q))
        for j in range(5):                         # Handgelenk trägt fast nichts
            dq = np.zeros(len(q)); dq[j] = 1e-3
            tau[j] = (energie(q + dq) - e0) / 1e-3
        return tau / self.steifigkeit

    def _gelenke_stellen(self):
        q = self.q_soll
        if self.servomodell:
            q = q + self.spiel - self.durchhang(q)
        for m, qi in zip(self.motoren, np.clip(q, self.unten, self.oben)):
            m.setPosition(float(qi))

    def _finger_stellen(self):
        anteil = (self.griff + 1) / 2
        for m, mx in zip(self.finger, self.finger_max):
            m.setPosition(float(mx * anteil))
        self.daumen.setPosition(float(self.daumen.getMaxPosition() * 0.6))   # Daumen gegenüber den Fingern

    # ---------------- Simulation und Mensch ----------------
    def _sim(self, anzahl=1):
        for _ in range(anzahl):
            if not self.losgelassen:
                self._mensch_haelt()
            if self.sup.step(self.dt) == -1:
                raise SystemExit("Webots wurde beendet.")

    def _mensch_haelt(self):
        """Feder zur Haltestelle + Schwerkraft ausgleichen; die Menschenhand folgt dem Würfel."""
        t = self.sup.getTime()
        halt = self.halt + ZITTERN * np.array([np.sin(2.1 * t), np.sin(2.9 * t + 1), 0.5 * np.sin(3.7 * t)])
        p = self.wuerfel.getPosition()
        v = self.wuerfel.getVelocity()
        kraft = FEDER * (self.welt(halt) - np.array(p)) - DAEMPFUNG * np.array(v[:3])
        kraft[2] += self.masse * 9.81
        self.wuerfel.addForce(kraft.tolist(), False)
        self.wuerfel.addTorque((-0.002 * np.array(v[3:])).tolist(), False)   # nicht wild drehen lassen
        self.menschenhand.getField("translation").setSFVec3f(list(p))

    # ---------------- Beobachtung ----------------
    def _beobachtung(self):
        """Was pib weiß: seine Befehle und was die Kamera sieht (Hand-Marker, Würfel)."""
        mitte, halb = (self.oben + self.unten) / 2, (self.oben - self.unten) / 2
        _, normale, finger = self.hand_lage()
        relativ = self.lokal(self.wuerfel.getPosition()) - self.auflagepunkt()
        relativ = relativ + self.kamera_fehler + self.np_random.normal(0, self.kamera_rauschen, 3)
        normale = normale + self.np_random.normal(0, 0.03, 3)
        finger = finger + self.np_random.normal(0, 0.03, 3)
        return np.concatenate([(self.q_soll - mitte) / halb, relativ * 10, normale, finger,
                               [self.griff], self.letzte_aktion]).astype(np.float32)

    # ---------------- Belohnung (für Schüler) ----------------
    def _belohnung(self, abstand, normale, gedrueckt, aktion):
        """Hier dürfen Schüler experimentieren. abstand = Würfelmitte ↔ Auflagepunkt (m)."""
        nah = 1.0 - np.tanh(abstand / 0.15)               # zieht von weitem zum Würfel
        fein = 1.0 - np.tanh(abstand / 0.025)             # belohnt die letzten Zentimeter
        belohnung = nah + 0.5 * fein
        belohnung += 0.3 * nah * max(0.0, normale[2])     # Handfläche nach oben: Würfel kann aufliegen
        zu = (self.griff + 1) / 2
        belohnung += 0.4 * zu if abstand < 0.03 else -0.2 * zu   # erst zugreifen, wenn der Würfel da ist
        belohnung -= 2.0 * max(0.0, gedrueckt - 0.03)     # nicht gegen die Hand des Menschen drücken
        belohnung -= 0.005 * float(np.sum(aktion ** 2))   # ruhige Bewegungen
        if self.losgelassen:
            belohnung += 1.0                              # Würfel ist in pibs Hand
        return belohnung

    # ---------------- Gymnasium-Schnittstelle ----------------
    def reset(self, seed=None, options=None):
        super().reset(seed=seed)
        rng = np.random.default_rng(options["ziel_seed"]) if options and "ziel_seed" in options \
            else self.np_random
        self.losgelassen = True                           # während des Umbaus hält niemand
        self.wuerfel.getField("translation").setSFVec3f([3.0, 3.0, 0.1])
        self.wuerfel.resetPhysics()

        # Servomodell dieser Episode
        self.steifigkeit = np.array([rng.uniform(*STEIFIGKEIT_SCHULTER), rng.uniform(*STEIFIGKEIT_SCHULTER)]
                                    + [rng.uniform(*STEIFIGKEIT_REST) for _ in range(4)])
        self.spiel = rng.uniform(-SPIEL, SPIEL, len(GELENKE))
        self.kamera_fehler = rng.normal(0, 0.004, 3)      # fester Kalibrierfehler der Kamera

        # Arm in Bereitschaft (etwas zufällig), Hand offen
        for m in self.motoren:
            m.setVelocity(min(10.0, m.getMaxVelocity()))
        self.q_soll = np.clip(BEREIT + rng.normal(0, 0.06, len(GELENKE)), self.unten, self.oben)
        self.griff = -1.0
        self._gelenke_stellen()
        self._finger_stellen()
        self._sim(50)

        # Mensch hält den Würfel irgendwo vor die Hand (vor allem darüber und davor)
        richtung = rng.normal(0, 1, 3) * [0.6, 0.8, 0.5] + [0, -0.3, 0.6]
        richtung /= np.linalg.norm(richtung)
        self.halt = self.auflagepunkt() + richtung * rng.uniform(*START_ABSTAND)
        self.wuerfel.getField("translation").setSFVec3f(self.welt(self.halt).tolist())
        self.wuerfel.getField("rotation").setSFRotation([0, 0, 1, float(rng.uniform(-0.4, 0.4))])
        self.wuerfel.resetPhysics()
        self.wuerfel_farbe.setSFColor(list(FARBEN[int(rng.integers(len(FARBEN)))]))
        self.losgelassen = False
        self.gehalten = 0
        self._sim(5)

        for m in self.motoren:
            m.setVelocity(min(SERVO_TEMPO, m.getMaxVelocity()))
        self.letzte_aktion = np.zeros(7)
        self.schritte = 0
        return self._beobachtung(), {}

    def step(self, aktion):
        aktion = np.clip(np.asarray(aktion, dtype=np.float64), -1.0, 1.0)
        self.letzte_aktion = aktion
        self.q_soll = np.clip(self.q_soll + aktion[:6] * self.max_delta, self.unten, self.oben)
        self.griff = float(aktion[6])
        self._gelenke_stellen()
        self._finger_stellen()
        self._sim(self.unterschritte)
        self.schritte += 1

        wuerfel = self.lokal(self.wuerfel.getPosition())
        _, normale, _ = self.hand_lage()
        abstand = float(np.linalg.norm(wuerfel - self.auflagepunkt()))
        selbst, handteile = self.kontakte()
        gedrueckt = 0.0 if self.losgelassen else float(np.linalg.norm(wuerfel - self.halt))

        # Der Mensch lässt los, wenn pib den Würfel umschließt
        if not self.losgelassen and (self.griff + 1) / 2 >= LOSLASSEN_GRIFF and len(handteile) >= LOSLASSEN_TEILE:
            self.losgelassen = True
            self.menschenhand.getField("translation").setSFVec3f([3.0, 3.0, -1.0])

        belohnung = self._belohnung(abstand, normale, gedrueckt, aktion)
        erfolg, runtergefallen, ende = False, False, False
        if self.losgelassen:
            if abstand < 0.06:
                self.gehalten += 1
            else:
                self.gehalten = 0
            if abstand > 0.15 or wuerfel[2] < 0.6:
                runtergefallen, ende = True, True
                belohnung -= 5.0
            elif self.gehalten >= HALTEN_SCHRITTE:
                erfolg, ende = True, True
                belohnung += 15.0
        if selbst:                                        # am echten pib gefährlich: sofort Schluss
            belohnung -= 10.0
            ende = True

        info = {"abstand": abstand, "is_success": erfolg, "selbstkollision": selbst,
                "losgelassen": self.losgelassen, "runtergefallen": runtergefallen,
                "handteile": len(handteile), "gedrueckt": gedrueckt}
        return self._beobachtung(), belohnung, ende, self.schritte >= self.max_schritte, info
