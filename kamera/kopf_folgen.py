"""
kopf_folgen.py – pibs Kopf dreht und neigt sich so, dass ein Ziel (z. B. der Kopf einer Person) in die
Bildmitte der Kamera kommt. Die Kamera sitzt im Kopf: Dreht sich der Kopf, wandert das Ziel im Bild zur
Mitte – ein einfacher Regelkreis (P-Regler mit Totzone), wie zentrieren() in kalibrierung_aufnehmen.py.

Befehle gehen über rosbridge an /apply_joint_trajectory (pib-backend v0.7, Radiant), beide Kopfmotoren
in EINER Nachricht. Benutzt von personen_folgen.py --kopf.
"""
import math
import threading
import time

TAN_H, TAN_V = 0.69, 0.39       # halber Bildwinkel der OAK-D Lite (16:9): waagerecht ±34,5°, senkrecht ±21°
TOTZONE = (6.0, 5.0)            # Grad: so weit darf das Ziel seitlich/senkrecht von der Mitte weg sein
VERSTAERKUNG = 0.6              # Anteil der Abweichung, der je Schritt ausgeglichen wird (< 1: kein Überschwingen)
SCHRITT_MAX = 12.0              # Grad je Schritt höchstens
TAKT_S = 0.4                    # so oft wird nachgeführt (öfter: die Servo-Rampe startet ständig neu → Ruckeln)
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

    def schritt(self, ziel):
        """ziel = {"u": …, "v": …} (−1 … 1, u nach rechts, v nach oben) oder None."""
        if ziel is None:
            if time.time() - self.letztes_ziel > OHNE_ZIEL_S:
                self.kopf = {m: 0.0 for m in self.kopf}
                self._senden()
            return
        self.letztes_ziel = time.time()
        abweichung = {"turn_head_motor": math.degrees(math.atan(ziel["u"] * TAN_H)),
                      "tilt_forward_motor": math.degrees(math.atan(ziel["v"] * TAN_V))}
        for (m, w), tot in zip(abweichung.items(), TOTZONE):
            if abs(w) > tot:
                d = max(-SCHRITT_MAX, min(SCHRITT_MAX, VERSTAERKUNG * w))
                lo, hi = GRENZEN[m]
                self.kopf[m] = max(lo, min(hi, self.kopf[m] + RICHTUNG[m] * d))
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
