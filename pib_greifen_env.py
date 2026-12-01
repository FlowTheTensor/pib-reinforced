"""
pib_greifen_env.py – Gymnasium-Umgebung: pib greift einen Schaumstoffwürfel.

Wird als Webots-Controller ausgeführt (Roboter "pib" mit controller "<extern>"
und supervisor TRUE in worlds/pib_greifen.wbt).

Aufgabe (Stufe 1)
  Vor pib steht ein Podest, darauf liegt ein Würfel (6–10 cm, Größe und Lage
  zufällig). pib soll die rechte Hand so über den Würfel bringen, dass die
  Handfläche nach unten zeigt – bereit zum Zugreifen. Das Zugreifen selbst
  (Finger schließen, anheben) ist Stufe 2 und folgt.

Was die Aufgabe realistisch macht
  - Gelenkgrenzen und Geschwindigkeit wie bei den echten Servos
  - Selbstkollision: Berührt der Arm Rumpf, Kopf oder den anderen Arm, endet
    die Episode mit einer Strafe (einfache Kollisionsquader, siehe werkzeuge/)
  - Würfel verschoben oder Podest berührt: Strafe (die Episode läuft weiter)
  - Die Würfelposition wird verrauscht beobachtet, so ungenau wie eine Kamera

Koordinaten: alles relativ zu pib. x = zu pibs linker Seite, y = nach hinten
(vorne ist -y), z = nach oben. Ursprung = pibs Standfläche.

Für Schüler: Die Belohnung steht in _belohnung(), die Aufgabe in den
Konstanten unten. Beides darf verändert werden.
"""

import numpy as np
import gymnasium as gym
from gymnasium import spaces
from controller import Supervisor

# ---------------- Aufgabe ----------------
GELENKE = [                      # rechter Arm, Gerätenamen aus pib.proto
    "shoulder_vertical_right",
    "shoulder_horizontal_right",
    "upper_arm_right",
    "elbow_right",
    "forearm_right",
    "wrist_right",
]
FINGER = [                       # rechte Hand: bleibt in Stufe 1 offen
    "thumb_right_opposition", "thumb_right_proximal", "thumb_right_distal",
    "index_right_proximal", "index_right_distal", "middle_right_proximal", "middle_right_distal",
    "ring_right_proximal", "ring_right_distal", "pinky_right_proximal", "pinky_right_distal",
]
GRUNDHALTUNG = np.radians([0, 30, 45, 60, 0, 0])   # Start jeder Episode
WUERFEL_GROESSE = (0.06, 0.10)       # Kantenlänge in m (zufällig je Episode)
WUERFEL_BEREICH_X = (-0.40, -0.24)   # Würfelmitte auf dem Podest (pib-Koordinaten)
WUERFEL_BEREICH_Y = (-0.30, -0.22)
PODEST_OBEN = 0.66                   # Höhe der Podestoberfläche über pibs Standfläche
GRIFF_HOEHE = 0.02                   # Handflächenmitte so weit über der Würfeloberseite
HANDMITTE = 0.045                    # Handflächenmitte: so weit vom Handgelenk Richtung Finger
SERVO_TEMPO = 1.75                   # rad/s (ca. 100 °/s wie die echten Servos)
FARBEN = [(0.95, 0.25, 0.2), (0.2, 0.45, 0.95), (0.25, 0.8, 0.3), (0.98, 0.85, 0.2)]

# Teile, deren Berührung als Selbstkollision zählt (Namen aus pib.proto).
# Ohne Endung = linker Arm, Endung _2 = rechter Arm.
KOLLISION_TEILE = {
    "urdf_body", "urdf_head", "urdf_head_base", "urdf_camera_link",
    "urdf_shoulder_vertical", "urdf_shoulder_horizontal", "urdf_elbow-upper", "urdf_elbow-lower",
}


class PibGreifenEnv(gym.Env):
    metadata = {"render_modes": []}

    def __init__(self, max_schritte=150, max_delta=0.04, unterschritte=4,
                 erfolg_abstand=0.025, kamera_fehler=0.01, verzoegerung=True):
        super().__init__()
        self.sup = Supervisor()
        self.dt = int(self.sup.getBasicTimeStep())
        self.max_schritte = max_schritte
        self.max_delta = max_delta          # rad pro Regelschritt
        self.unterschritte = unterschritte  # Simulationsschritte pro Regelschritt (4 x 16 ms)
        self.erfolg_abstand = erfolg_abstand
        self.kamera_fehler = kamera_fehler  # Standardabweichung in m
        self.verzoegerung = verzoegerung

        self.roboter = self.sup.getSelf()
        self.R0 = np.array(self.roboter.getOrientation()).reshape(3, 3)
        self.p0 = np.array(self.roboter.getPosition())

        self.motoren = [self.sup.getDevice(n) for n in GELENKE]
        self.sensoren = [self.sup.getDevice(n + "_sensor") for n in GELENKE]
        for s in self.sensoren:
            s.enable(self.dt)
        self.unten = np.array([m.getMinPosition() for m in self.motoren])
        self.oben = np.array([m.getMaxPosition() for m in self.motoren])
        self.finger = [self.sup.getDevice(n) for n in FINGER]

        self.teile = self._teile_namen()
        self.hand = self._oberes_teil("index_right_proximal")

        self.wuerfel = self.sup.getFromDef("WUERFEL")
        self.wuerfel_form = self.sup.getFromDef("WUERFEL_FORM").getField("size")
        self.wuerfel_farbe = self.sup.getFromDef("WUERFEL_FARBE").getField("baseColor")
        self.griffpunkt = self.sup.getFromDef("GRIFFPUNKT")

        n = len(GELENKE)
        self.action_space = spaces.Box(-1.0, 1.0, shape=(n,), dtype=np.float32)
        # Gelenke, Handmitte, Handnormale, Fingerrichtung, Würfel, Griffpunkt, Differenz, Größe
        self.observation_space = spaces.Box(-5.0, 5.0, shape=(n + 19,), dtype=np.float32)

        self.q_soll = GRUNDHALTUNG.copy()
        self.letzte_aktion = np.zeros(n)
        self.schritte = 0

    # ---------------- Koordinaten und Teile ----------------
    def lokal(self, p):
        return self.R0.T @ (np.asarray(p) - self.p0)

    def welt(self, p):
        return self.R0 @ np.asarray(p) + self.p0

    def _oberes_teil(self, motor):
        """Das Bauteil, an dem der Motor sitzt (z. B. Handfläche für einen Fingermotor)."""
        knoten = self.sup.getFromDevice(self.sup.getDevice(motor)._tag)
        while knoten is not None and knoten.getTypeName() != "Solid":
            knoten = knoten.getParentNode()
        if knoten is None:
            raise RuntimeError(f"Bauteil zu '{motor}' nicht gefunden (supervisor TRUE?).")
        return knoten

    def _teile_namen(self):
        """Ordnet jeder Bauteil-ID ihren Namen zu, über die Gelenke der Motoren."""
        namen = {}
        for i in range(self.sup.getNumberOfDevices()):
            geraet = self.sup.getDeviceByIndex(i)
            knoten = self.sup.getFromDevice(geraet._tag)
            if knoten is None or knoten.getTypeName() != "RotationalMotor":
                continue
            gelenk = knoten.getParentNode()
            for teil in (gelenk.getField("endPoint").getSFNode(), gelenk.getParentNode()):
                if teil is not None:
                    namen[teil.getId()] = teil.getField("name").getSFString()
        return namen

    def hand_lage(self):
        """Handflächenmitte, Handnormale (aus der Innenfläche heraus), Fingerrichtung."""
        R = self.R0.T @ np.array(self.hand.getOrientation()).reshape(3, 3)
        normale, finger = R[:, 0], -R[:, 1]
        mitte = self.lokal(self.hand.getPosition()) + HANDMITTE * finger
        return mitte, normale, finger

    def kontakte(self):
        """Prüft Kontakte: (Selbstkollision?, Podest/Tisch berührt?)"""
        selbst, tisch = False, False
        for k in self.roboter.getContactPoints(True):
            name = self.teile.get(k.getNodeId(), "")
            if name in KOLLISION_TEILE:
                selbst = True
            else:
                p = self.lokal(k.getPoint())
                neben_wuerfel = np.linalg.norm(p[:2] - self.wuerfel_start[:2]) > self.groesse * 0.75
                if p[2] < PODEST_OBEN + 0.004 and neben_wuerfel:
                    tisch = True
        return selbst, tisch

    # ---------------- Simulation ----------------
    def _sim(self, anzahl=1):
        for _ in range(anzahl):
            if self.sup.step(self.dt) == -1:
                raise SystemExit("Webots wurde beendet.")

    def _setze_gelenke(self, q):
        for m, qi in zip(self.motoren, q):
            m.setPosition(float(qi))

    def _setze_tempo(self, tempo):
        for m in self.motoren:
            m.setVelocity(min(tempo, m.getMaxVelocity()))

    def _hand_auf(self):
        for m in self.finger:
            m.setPosition(0.0)

    def _q_ist(self):
        return np.array([s.getValue() for s in self.sensoren])

    def _beobachtung(self):
        mitte = (self.oben + self.unten) / 2
        halb = (self.oben - self.unten) / 2
        q = (self._q_ist() - mitte) / halb
        hand, normale, finger = self.hand_lage()
        wuerfel = self.wuerfel_gesehen + self.np_random.normal(0, 0.003, 3)   # Kamerarauschen
        ziel = wuerfel + np.array([0, 0, self.groesse / 2 + GRIFF_HOEHE])
        return np.concatenate([q, hand, normale, finger, wuerfel, ziel, ziel - hand,
                               [self.groesse * 10]]).astype(np.float32)

    # ---------------- Belohnung (für Schüler) ----------------
    def _belohnung(self, abstand, normale, finger, aktion, q):
        """Hier dürfen Schüler experimentieren.

        Die Belohnung ist pro Schritt meist positiv. So lohnt es sich für pib nicht,
        eine Episode absichtlich früh zu beenden (z. B. durch eine Kollision).
        """
        nah = 1.0 - np.tanh(abstand / 0.25)                   # zieht schon von weitem zum Griffpunkt
        fein = 1.0 - np.tanh(abstand / 0.04)                  # belohnt die letzten Zentimeter
        belohnung = nah + 0.5 * fein
        belohnung += 0.3 * nah * (-normale[2])                # Handfläche nach unten – zählt erst in der Nähe
        belohnung += 0.05 * nah * (-finger[1])                # Finger zeigen nach vorne
        belohnung -= 0.005 * float(np.sum(aktion ** 2))       # ruhige Bewegungen
        abweichung = (q - GRUNDHALTUNG) / (self.oben - self.unten)
        belohnung -= 0.05 * float(np.sum(abweichung ** 2))    # keine verrenkten Haltungen
        return belohnung

    # ---------------- Gymnasium-Schnittstelle ----------------
    def reset(self, seed=None, options=None):
        super().reset(seed=seed)
        rng = np.random.default_rng(options["ziel_seed"]) if options and "ziel_seed" in options \
            else self.np_random

        # Würfel aus dem Weg, Arm in Grundhaltung
        self.wuerfel.getField("translation").setSFVec3f([3.0, 3.0, 0.1])
        self.wuerfel.resetPhysics()
        self._hand_auf()
        self._setze_tempo(10.0)
        self.q_soll = GRUNDHALTUNG + rng.normal(0, 0.05, len(GELENKE))
        self.q_soll = np.clip(self.q_soll, self.unten, self.oben)
        self._setze_gelenke(self.q_soll)
        self._sim(40)

        # Neuer Würfel: Größe, Farbe, Lage
        self.groesse = float(rng.uniform(*WUERFEL_GROESSE))
        self.wuerfel_form.setSFVec3f([self.groesse] * 3)
        self.wuerfel_farbe.setSFColor(list(FARBEN[int(rng.integers(len(FARBEN)))]))
        lage = np.array([rng.uniform(*WUERFEL_BEREICH_X), rng.uniform(*WUERFEL_BEREICH_Y),
                         PODEST_OBEN + self.groesse / 2 + 0.002])
        drehung = float(np.arctan2(self.R0[1, 0], self.R0[0, 0]) + rng.uniform(-0.3, 0.3))
        self.wuerfel.getField("translation").setSFVec3f(self.welt(lage).tolist())
        self.wuerfel.getField("rotation").setSFRotation([0, 0, 1, drehung])
        self.wuerfel.resetPhysics()
        self._sim(10)
        self.wuerfel_start = self.lokal(self.wuerfel.getPosition())

        # Die "Kamera" sieht den Würfel mit einem festen Fehler pro Episode
        self.wuerfel_gesehen = self.wuerfel_start + rng.normal(0, self.kamera_fehler, 3) * [1, 1, 0.3]
        ziel = self.wuerfel_start + np.array([0, 0, self.groesse / 2 + GRIFF_HOEHE])
        self.griffpunkt.getField("translation").setSFVec3f(self.welt(ziel).tolist())

        self._setze_tempo(SERVO_TEMPO)
        self.letzte_aktion = np.zeros(len(GELENKE))
        self.mit_verzoegerung = self.verzoegerung and bool(rng.integers(2))
        self.schritte = 0
        return self._beobachtung(), {}

    def step(self, aktion):
        aktion = np.clip(np.asarray(aktion, dtype=np.float64), -1.0, 1.0)
        # Echte Servos reagieren manchmal einen Schritt später
        ausgefuehrt = self.letzte_aktion if self.mit_verzoegerung else aktion
        self.letzte_aktion = aktion
        self.q_soll = np.clip(self.q_soll + ausgefuehrt * self.max_delta, self.unten, self.oben)
        self._setze_gelenke(self.q_soll)
        self._sim(self.unterschritte)
        self.schritte += 1

        hand, normale, finger = self.hand_lage()
        wuerfel = self.lokal(self.wuerfel.getPosition())
        ziel = wuerfel + np.array([0, 0, self.groesse / 2 + GRIFF_HOEHE])
        abstand = float(np.linalg.norm(hand - ziel))
        selbst, tisch = self.kontakte()
        umgestossen = float(np.linalg.norm(wuerfel - self.wuerfel_start)) > 0.03

        verschoben = float(np.linalg.norm(wuerfel[:2] - self.wuerfel_start[:2]))
        belohnung = self._belohnung(abstand, normale, finger, aktion, self._q_ist())
        # Erfolg: Griffposition erreicht. Die Episode läuft weiter – pib soll die Hand dort halten.
        erfolg = abstand < self.erfolg_abstand and normale[2] < -0.85 and not umgestossen
        if erfolg:
            belohnung += 1.0
        # Podest berühren und Würfel schieben kostet Punkte, beendet aber nichts:
        # pib soll sich trauen, nah heranzugehen, und dabei vorsichtig werden.
        if tisch:
            belohnung -= 0.5
        belohnung -= 5.0 * verschoben
        # Selbstkollision ist am echten pib gefährlich: sofort Schluss, hohe Strafe.
        ende = selbst
        if selbst:
            belohnung -= 10.0

        info = {"abstand": abstand, "is_success": erfolg, "selbstkollision": selbst,
                "tisch": tisch, "umgestossen": umgestossen}
        return self._beobachtung(), belohnung, ende, self.schritte >= self.max_schritte, info
