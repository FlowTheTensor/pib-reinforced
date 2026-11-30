"""
pib_greifen_env.py – Gymnasium-Umgebung: pibs rechte Hand soll einen Ball erreichen.

Wird als Webots-Controller ausgeführt (Roboter "pib" mit controller "<extern>"
und supervisor TRUE in worlds/pib_greifen.wbt).

Ablauf einer Episode
  reset():  1. Arm in eine zufällige Haltung fahren und die Handposition merken
               -> dort landet der rote Ball (so ist das Ziel garantiert erreichbar)
            2. Arm zurück in die Startpose
  step(a):  Aktion = kleine Winkeländerung pro Gelenk (-1..1 -> max. 0.05 rad)
            Belohnung = -Abstand(Hand, Ball) - kleine Strafe für große Bewegungen
            Erfolg   = Abstand < 3 cm -> +10 Bonus, Episode endet

Für Schüler: Die Belohnung steht in der Methode _belohnung(). Dort lässt sich
ausprobieren, wie andere Belohnungen das gelernte Verhalten verändern.
"""

import numpy as np
import gymnasium as gym
from gymnasium import spaces
from controller import Supervisor

# Die vier Gelenke des rechten Arms (Gerätenamen aus pib.proto)
GELENKE = [
    "shoulder_vertical_right",
    "shoulder_horizontal_right",
    "upper_arm_right",
    "elbow_right",
]
# Ein Fingermotor in der rechten Handfläche: darüber finden wir die Hand
HAND_ANKER = "index_right_proximal"


class PibGreifenEnv(gym.Env):
    metadata = {"render_modes": []}

    def __init__(self, max_schritte=200, max_delta=0.05, erfolg_abstand=0.03,
                 geschwindigkeit=2.0, ziel_anteil=0.6):
        super().__init__()
        self.sup = Supervisor()
        self.dt = int(self.sup.getBasicTimeStep())

        self.max_schritte = max_schritte
        self.max_delta = max_delta              # rad pro Schritt
        self.erfolg_abstand = erfolg_abstand    # Meter
        self.geschwindigkeit = geschwindigkeit  # rad/s im Training
        self.ziel_anteil = ziel_anteil          # Anteil des Gelenkbereichs für Ziele

        self.motoren = [self.sup.getDevice(n) for n in GELENKE]
        self.sensoren = [self.sup.getDevice(n + "_sensor") for n in GELENKE]
        for s in self.sensoren:
            s.enable(self.dt)
        self.unten = np.array([m.getMinPosition() for m in self.motoren])
        self.oben = np.array([m.getMaxPosition() for m in self.motoren])
        self.max_v = [m.getMaxVelocity() for m in self.motoren]

        self.basis = np.array(self.sup.getSelf().getPosition())
        self.hand = self._finde_hand()
        ziel = self.sup.getFromDef("ZIEL")
        if ziel is None:
            raise RuntimeError("Kein Knoten 'DEF ZIEL' in der Welt gefunden.")
        self.ziel_feld = ziel.getField("translation")

        n = len(GELENKE)
        self.action_space = spaces.Box(-1.0, 1.0, shape=(n,), dtype=np.float32)
        # Beobachtung: Gelenkwinkel (normiert), Hand, Ziel, Differenz (relativ zur Basis)
        self.observation_space = spaces.Box(-5.0, 5.0, shape=(n + 9,), dtype=np.float32)

        self.ziel = np.zeros(3)
        self.q_soll = np.zeros(n)
        self.schritte = 0

    # ---------- Hilfsfunktionen ----------
    def _finde_hand(self):
        """Läuft vom Fingermotor aufwärts bis zum Solid der Handfläche."""
        geraet = self.sup.getDevice(HAND_ANKER)
        if geraet is None:
            raise RuntimeError(f"Gerät '{HAND_ANKER}' nicht im pib-Modell gefunden.")
        knoten = self.sup.getFromDevice(getattr(geraet, "_tag", geraet))
        if knoten is None:
            raise RuntimeError("Knoten zum Fingermotor nicht gefunden (supervisor TRUE gesetzt?).")
        for _ in range(6):
            knoten = knoten.getParentNode()
            if knoten is None:
                break
            if knoten.getTypeName() == "Solid":
                return knoten
        raise RuntimeError("Handfläche im pib-Modell nicht gefunden.")

    def _sim_schritt(self, anzahl=1):
        for _ in range(anzahl):
            if self.sup.step(self.dt) == -1:
                raise SystemExit("Webots wurde beendet.")

    def _setze_gelenke(self, q):
        for m, qi in zip(self.motoren, q):
            m.setPosition(float(qi))

    def _setze_tempo(self, schnell):
        for m, vmax in zip(self.motoren, self.max_v):
            m.setVelocity(vmax if schnell else min(self.geschwindigkeit, vmax))

    def _hand_pos(self):
        return np.array(self.hand.getPosition())

    def _q_ist(self):
        return np.array([s.getValue() for s in self.sensoren])

    def _beobachtung(self):
        mitte = (self.oben + self.unten) / 2
        halb = (self.oben - self.unten) / 2
        q_norm = (self._q_ist() - mitte) / halb
        hand = self._hand_pos() - self.basis
        ziel = self.ziel - self.basis
        return np.concatenate([q_norm, hand, ziel, ziel - hand]).astype(np.float32)

    def _belohnung(self, abstand, aktion):
        """Hier dürfen Schüler experimentieren."""
        belohnung = -abstand                              # näher = besser
        belohnung -= 0.01 * float(np.sum(aktion ** 2))    # ruhige Bewegungen
        if abstand < self.erfolg_abstand:
            belohnung += 10.0                             # Ziel erreicht
        return belohnung

    # ---------- Gymnasium-Schnittstelle ----------
    def reset(self, seed=None, options=None):
        super().reset(seed=seed)
        # Für die Galerie: immer dasselbe Ziel, ohne den Trainings-Zufall zu stören
        if options and "ziel_seed" in options:
            rng = np.random.default_rng(options["ziel_seed"])
        else:
            rng = self.np_random

        self._setze_tempo(schnell=True)
        q_ziel = rng.uniform(self.unten, self.oben) * self.ziel_anteil
        self._setze_gelenke(q_ziel)
        self._sim_schritt(40)
        self.ziel = self._hand_pos()
        self.ziel_feld.setSFVec3f(self.ziel.tolist())

        self.q_soll = np.zeros(len(GELENKE))
        self._setze_gelenke(self.q_soll)
        self._sim_schritt(40)
        self._setze_tempo(schnell=False)

        self.schritte = 0
        return self._beobachtung(), {}

    def step(self, aktion):
        aktion = np.clip(np.asarray(aktion, dtype=np.float64), -1.0, 1.0)
        self.q_soll = np.clip(self.q_soll + aktion * self.max_delta, self.unten, self.oben)
        self._setze_gelenke(self.q_soll)
        self._sim_schritt()
        self.schritte += 1

        abstand = float(np.linalg.norm(self._hand_pos() - self.ziel))
        erfolg = abstand < self.erfolg_abstand
        belohnung = self._belohnung(abstand, aktion)
        abgeschnitten = self.schritte >= self.max_schritte
        info = {"abstand": abstand, "is_success": erfolg}
        return self._beobachtung(), belohnung, erfolg, abgeschnitten, info
