"""
kopf_folgen.py – pibs Kopf dreht und neigt sich so, dass ein Ziel (z. B. der Kopf einer Person) in die
Bildmitte der Kamera kommt. Die Kamera sitzt im Kopf: Dreht sich der Kopf, wandert das Ziel im Bild zur
Mitte – ein Regelkreis wie zentrieren() in kalibrierung_aufnehmen.py, mit Vorhersage:

  kopf  = wo steht der Kopf wirklich? Servomodell: er fährt mit höchstens SERVO_GRAD_S zum Befehl hin
  ziel  = kopf (zur Zeit des Kamerabilds, BILD_VERZOEGERUNG_S zurück) + Abweichung im Bild
  w     = wie schnell wandert `ziel`? (°/s, stark geglättet; Sprünge > SPRUNG_GRAD = andere Person → w = 0)
  soll  = ziel + w · VORHALT_S                    (dorthin, wo die Person gleich sein wird)

Erste Fassung nahm an, der Kopf stehe schon beim letzten Befehl, und hatte keine Bildverzögerung: am echten
pib pendelte der Kopf ständig zwischen ±45° (07.12.2026). Simulation dieser Fassung (Servo 30–120°/s,
0,1–0,25 s Verzögerung, Rauschen, Fehlsprünge): stehende Person 0,5–2° neben der Mitte, kein Pendeln.
"""
import math
import threading
import time

TAN_H, TAN_V = 0.69, 0.39       # halber Bildwinkel der OAK-D Lite (16:9): waagerecht ±34,5°, senkrecht ±21°
TOTZONE = (5.0, 4.0)            # Grad: so weit darf das Ziel seitlich/senkrecht von der Mitte weg sein
VERSTAERKUNG = 0.5              # Anteil der Abweichung, der je Schritt ausgeglichen wird (größer: Pendeln)
SCHRITT_MAX = 15.0              # Grad je Schritt höchstens
TAKT_S = 0.25                   # so oft wird nachgeführt (viel öfter: die Servo-Rampe startet ständig neu → Ruckeln)
VORHALT_S = 0.3                 # so weit in die Zukunft wird die Bewegung der Person vorausberechnet
W_MAX = 60.0                    # °/s: schneller wird keine Bewegung angenommen
W_AB = 8.0                      # °/s: langsamer = Person steht (Rauschen), dann keine Vorhersage
SPRUNG_GRAD = 15.0              # springt das Ziel weiter: andere Person oder Fehlerkennung, Geschwindigkeit vergessen
SERVO_GRAD_S = 60.0             # angenommene Kopfgeschwindigkeit (Cerebra: velocity der Kopfmotoren)
BILD_VERZOEGERUNG_S = 0.2       # so alt ist das Kamerabild, wenn die Erkennung hier ankommt (ungefähr)
WEITER_S = 0.5                  # Person verloren: so lange in ihre Bewegungsrichtung weiterdrehen
GRENZEN = {"turn_head_motor": (-45.0, 45.0), "tilt_forward_motor": (-20.0, 30.0)}
# Richtung wie in kalibrierung_aufnehmen.py (am echten pib geprüft): Ziel rechts im Bild → turn kleiner,
# Ziel oben im Bild → tilt größer (oben = positiv)
RICHTUNG = {"turn_head_motor": -1.0, "tilt_forward_motor": +1.0}
OHNE_ZIEL_S = 5.0               # so lange niemand da: Kopf zurück geradeaus


class KopfFolger:
    def __init__(self, host="localhost", port=9090, ausfuehrlich=True):
        import roslibpy
        self.roslibpy = roslibpy
        self.ros = roslibpy.Ros(host=host, port=port)
        self.ros.run(timeout=5)
        self.dienst = roslibpy.Service(self.ros, "/apply_joint_trajectory", "datatypes/ApplyJointTrajectory")
        self.kopf = {"turn_head_motor": 0.0, "tilt_forward_motor": 0.0}
        self.gesendet = None
        self.letztes_ziel = time.time()
        self.ausfuehrlich = ausfuehrlich
        self.w = {m: 0.0 for m in self.kopf}            # geschätzte Geschwindigkeit des Ziels (°/s)
        self.ziel_vorher, self.zeit_vorher, self.weg_seit = None, None, None
        self.schaetz = dict(self.kopf)                  # wo der Kopf laut Servomodell gerade steht
        self.schaetz_zeit = time.time()
        self.verlauf = []                               # (Zeit, geschätzte Kopfstellung) der letzten Sekunde
        if not self.ros.is_connected:
            raise SystemExit(f"Keine Verbindung zu rosbridge ({host}:{port}) – läuft pib-backend?")
        print(f"Kopf: verbunden mit rosbridge {host}:{port}")
        self._senden()

    def _senden(self):
        if self.gesendet and all(abs(self.kopf[m] - self.gesendet[m]) < 1.5 for m in self.kopf):
            return                                   # kaum Änderung: nicht schicken (sonst ruckelt die Rampe)
        namen = list(self.kopf)
        anfrage = self.roslibpy.ServiceRequest({"joint_trajectory": {
            "header": {"stamp": {"sec": 0, "nanosec": 0}, "frame_id": ""},
            "joint_names": namen,
            "points": [{"positions": [math.radians(self.kopf[m]) for m in namen], "velocities": [],
                        "accelerations": [], "effort": [], "time_from_start": {"sec": 0, "nanosec": 0}}]}})

        befehl = {m: round(self.kopf[m], 1) for m in namen}

        def antwort(a):
            if a.get("successful") is False:
                gruende = [f"{r.get('motor_name')}: {r.get('error_code')} {r.get('detail', '')}".strip()
                           for r in a.get("results", []) if not r.get("successful", True)]
                print(f"  ! Kopf {befehl} abgelehnt: {'; '.join(gruende) or dict(a)}")
            elif self.ausfuehrlich:
                print(f"  Kopf {befehl} -> ok")

        def fehler(e):
            print(f"  ! Kopf {befehl}: keine Antwort von /apply_joint_trajectory ({e})")
        print(f"  Kopf -> drehen {befehl['turn_head_motor']:+.0f}°, neigen {befehl['tilt_forward_motor']:+.0f}°")
        self.dienst.call(anfrage, antwort, fehler, timeout=3)
        self.gesendet = dict(self.kopf)

    def _begrenzen(self):
        for m, (lo, hi) in GRENZEN.items():
            self.kopf[m] = max(lo, min(hi, self.kopf[m]))

    def _modell(self, jetzt):
        """Servomodell weiterrechnen: Der Kopf fährt mit höchstens SERVO_GRAD_S zum letzten Befehl."""
        d = SERVO_GRAD_S * (jetzt - self.schaetz_zeit)
        for m in self.kopf:
            self.schaetz[m] += max(-d, min(d, self.kopf[m] - self.schaetz[m]))
        self.schaetz_zeit = jetzt
        self.verlauf = [(t, k) for t, k in self.verlauf if jetzt - t < 1.0] + [(jetzt, dict(self.schaetz))]

    def _kopf_damals(self, zeit):
        frueher = [k for t, k in self.verlauf if t <= zeit]
        return frueher[-1] if frueher else self.verlauf[0][1]

    def schritt(self, ziel):
        """ziel = {"u": …, "v": …} (−1 … 1, u nach rechts, v nach oben) oder None."""
        jetzt = time.time()
        self._modell(jetzt)
        if ziel is None:
            self.ziel_vorher = None
            self.weg_seit = self.weg_seit or jetzt
            if jetzt - self.weg_seit < WEITER_S:            # kurz weg: in Bewegungsrichtung weiterdrehen
                for m in self.kopf:
                    self.kopf[m] += self.w[m] * TAKT_S
                self._begrenzen()
                self._senden()
            else:
                self.w = {m: 0.0 for m in self.kopf}
                if jetzt - self.letztes_ziel > OHNE_ZIEL_S:
                    self.kopf = {m: 0.0 for m in self.kopf}
                    self._senden()
            return
        self.letztes_ziel, self.weg_seit = jetzt, None
        bild = {"turn_head_motor": math.degrees(math.atan(ziel["u"] * TAN_H)),
                "tilt_forward_motor": math.degrees(math.atan(ziel["v"] * TAN_V))}
        damals = self._kopf_damals(jetzt - BILD_VERZOEGERUNG_S)   # so stand der Kopf, als das Bild entstand
        z = {m: damals[m] + RICHTUNG[m] * bild[m] for m in self.kopf}
        if self.ziel_vorher is not None:
            dt = max(0.05, jetzt - self.zeit_vorher)
            for m in self.kopf:
                if abs(z[m] - self.ziel_vorher[m]) > SPRUNG_GRAD:
                    self.w[m] = 0.0                         # Sprung: andere Person oder Fehlerkennung
                else:
                    neu = max(-W_MAX, min(W_MAX, (z[m] - self.ziel_vorher[m]) / dt))
                    self.w[m] = 0.7 * self.w[m] + 0.3 * neu  # stark glätten
        self.ziel_vorher, self.zeit_vorher = z, jetzt
        for m, tot in zip(self.kopf, TOTZONE):
            soll = z[m] + (self.w[m] * VORHALT_S if abs(self.w[m]) > W_AB else 0.0)
            if abs(soll - self.kopf[m]) > tot:
                self.kopf[m] += max(-SCHRITT_MAX, min(SCHRITT_MAX, VERSTAERKUNG * (soll - self.kopf[m])))
        self._begrenzen()
        self._senden()

    def starten(self, ziel_holen):
        """Läuft im Hintergrund: holt alle TAKT_S Sekunden das Ziel und führt den Kopf nach."""
        def schleife():
            while True:
                try:
                    self.schritt(ziel_holen())
                except Exception as e:                  # nie still sterben: Fehler zeigen, weitermachen
                    print(f"  ! Kopf: {type(e).__name__}: {e}")
                time.sleep(TAKT_S)
        threading.Thread(target=schleife, daemon=True).start()

    def beenden(self):
        self.kopf = {m: 0.0 for m in self.kopf}
        self.gesendet = None
        self._senden()
        time.sleep(0.5)
        self.ros.terminate()
