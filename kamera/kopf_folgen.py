"""
kopf_folgen.py – pibs Kopf dreht und neigt sich so, dass ein Ziel (z. B. der Kopf einer Person) in die
Bildmitte der Kamera kommt. Die Kamera sitzt im Kopf: Dreht sich der Kopf, wandert das Ziel im Bild zur
Mitte – ein Regelkreis wie zentrieren() in kalibrierung_aufnehmen.py, aber mit Vorhersage:

  ziel  = Kopfbefehl + Abweichung im Bild        (wo müsste der Kopf jetzt hin, damit das Ziel mittig ist?)
  w     = wie schnell wandert `ziel`? (°/s, geglättet)
  soll  = ziel + w · VORHALT                      (dorthin, wo die Person gleich sein wird)

Ohne Vorhersage hinkt der Kopf immer hinterher, und wer sich schnell bewegt, läuft aus dem Bild. Ist die
Person kurz weg, dreht der Kopf noch 1 s in ihre Bewegungsrichtung weiter – dort taucht sie meist wieder auf.
Simulation (Servo 120°/s): bis 90°/s bleibt die Person im Bild, ohne Vorhersage war sie ab 40°/s weg.

Befehle gehen über rosbridge an /apply_joint_trajectory (pib-backend v0.7, Radiant), beide Kopfmotoren
in EINER Nachricht. Benutzt von personen_folgen.py --kopf.
"""
import math
import threading
import time

TAN_H, TAN_V = 0.69, 0.39       # halber Bildwinkel der OAK-D Lite (16:9): waagerecht ±34,5°, senkrecht ±21°
TOTZONE = (6.0, 5.0)            # Grad: so weit darf das Ziel seitlich/senkrecht von der Mitte weg sein
VERSTAERKUNG = 0.8              # Anteil der Abweichung, der je Schritt ausgeglichen wird (< 1: kein Überschwingen)
SCHRITT_MAX = 25.0              # Grad je Schritt höchstens
TAKT_S = 0.25                   # so oft wird nachgeführt (viel öfter: die Servo-Rampe startet ständig neu → Ruckeln)
VORHALT_S = 0.35                # so weit in die Zukunft wird die Bewegung der Person vorausberechnet
W_MAX = 90.0                    # °/s: schneller wird keine Bewegung angenommen (Ausreißer der Erkennung)
WEITER_S = 1.0                  # Person verloren: so lange in ihre Bewegungsrichtung weiterdrehen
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

    def schritt(self, ziel):
        """ziel = {"u": …, "v": …} (−1 … 1, u nach rechts, v nach oben) oder None."""
        jetzt = time.time()
        if ziel is None:
            self.ziel_vorher = None
            self.weg_seit = self.weg_seit or jetzt
            if jetzt - self.weg_seit < WEITER_S:            # kurz weg: in Bewegungsrichtung weiterdrehen
                for m in self.kopf:
                    self.kopf[m] += self.w[m] * TAKT_S
                self._begrenzen()
                self._senden()
            elif jetzt - self.letztes_ziel > OHNE_ZIEL_S:
                self.kopf = {m: 0.0 for m in self.kopf}
                self.w = {m: 0.0 for m in self.kopf}
                self._senden()
            return
        self.letztes_ziel, self.weg_seit = jetzt, None
        bild = {"turn_head_motor": math.degrees(math.atan(ziel["u"] * TAN_H)),
                "tilt_forward_motor": math.degrees(math.atan(ziel["v"] * TAN_V))}
        # Wo müsste der Kopf stehen, damit das Ziel mittig ist? (Annahme: er steht ungefähr beim letzten Befehl)
        z = {m: self.kopf[m] + RICHTUNG[m] * bild[m] for m in self.kopf}
        if self.ziel_vorher is not None:
            dt = max(0.05, jetzt - self.zeit_vorher)
            for m in self.kopf:
                neu = max(-W_MAX, min(W_MAX, (z[m] - self.ziel_vorher[m]) / dt))
                self.w[m] = 0.5 * self.w[m] + 0.5 * neu      # glätten
        self.ziel_vorher, self.zeit_vorher = z, jetzt
        for m, tot in zip(self.kopf, TOTZONE):
            soll = z[m] + self.w[m] * VORHALT_S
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
