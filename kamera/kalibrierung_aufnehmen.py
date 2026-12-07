"""
kalibrierung_aufnehmen.py – fährt beide Arme nacheinander durch die Kalibrier-Haltungen und misst
jedes Mal die Lage des Markers auf dem Handrücken (Marker-ID 0 rechts, 1 links). Zum Schluss kommen
Haltungen, bei denen beide Hände gleichzeitig vor der Kamera sind (beide Marker in einem Bild).

Läuft auf dem Raspberry Pi (Kamera und rosbridge sind dort). Ablauf je Haltung:
  1. Haltung über /apply_joint_trajectory anfahren – wie in Cerebra: je Motor ein Befehl mit dem Zielwinkel,
     die Servos fahren mit voller Geschwindigkeit (--sanft: alter ruckfreier Verlauf in kleinen Schritten).
     Der Kopf dreht und neigt sich gleichzeitig zur Hand (Kopfstellung aus posen_<seite>.json, aus dem Zwilling)
  2. warten, bis der Arm ausgeschwungen ist (Markerlage bleibt ruhig, meist unter 1 s)
  3. Marker in vielen Bildern messen, Mittelwert und Streuung speichern.
     Ist er nicht im Bild, sucht pib ihn mit dem Kopf (nicht bei „beide Hände zugleich“).
     Die tatsächliche Kopfstellung wird mitgespeichert.
Das Livebild läuft dabei wie bei marker_live.py unter http://pib.local:8080

Ergebnis: messung_<datum>_<seite>/messung.json (Cerebra-Winkel + Markerlage je Haltung) und je Haltung ein Bild.
Die Auswertung (Nullpunkte der Gelenke, Lage der Kamera) folgt am PC.

Den isento-Kamera-Container hält das Skript selbst an und startet ihn am Ende wieder (--container).
NOT-HALT: Enter im Terminal oder der rote Knopf im Livebild (http://pib.local:8080). Dann schickt das
Skript keinen einzigen Befehl mehr – pib bleibt stehen, wo er gerade ist (eine schon laufende Servo-
bewegung endet noch, < 1 s). Strg+C dagegen bricht ab und fährt pib zurück in die Grundpose.
Nicht verwechseln: Ein Not-Halt (Netzstecker ziehen) macht die Motoren stromlos – dann fallen die Arme.

Aufruf:
  python kalibrierung_aufnehmen.py                 # beide Arme + beide zugleich, automatisch nacheinander
  python kalibrierung_aufnehmen.py --seite links   # nur der linke Arm (Haltungen aus posen_links.json)
  python kalibrierung_aufnehmen.py --schrittweise  # vor jeder Haltung Enter (s = überspringen, q = Ende)
Haltungen: posen_<seite>.json neben diesem Skript oder (im git-Clone) unter ../kalibrierung/.
Benötigt zusätzlich: pip install roslibpy
"""
import argparse
import json
import random
import os
import threading
import time
from datetime import datetime
from http.server import ThreadingHTTPServer

import cv2
import numpy as np
import roslibpy

import kamera_container
import marker_live as ml

HIER = os.path.dirname(os.path.abspath(__file__))
# Grundpose in Cerebra-Grad (wie GRUNDPOSE in gemeinsam/pib_gelenke.py). Links gleiche Werte wie rechts
# (shoulder_vertical_left −90 am echten pib bestätigt) – das Skript fragt vor dem Start trotzdem nach.
SEITEN = {
    "rechts": {"marker_id": 0, "grundpose": {
        "shoulder_vertical_right": -90, "shoulder_horizontal_right": -90, "upper_arm_right_rotation": 0,
        "elbow_right": 55, "lower_arm_right_rotation": 0, "wrist_right": 0}},
    "links": {"marker_id": 1, "grundpose": {
        "shoulder_vertical_left": -90, "shoulder_horizontal_left": -90, "upper_arm_left_rotation": 0,
        "elbow_left": 55, "lower_arm_left_rotation": 0, "wrist_left": 0}},
}
KOPF = {"turn_head_motor": 0, "tilt_forward_motor": 0}


class NotHalt(Exception):
    """Not-Halt ausgelöst: keine Befehle mehr an pib."""


def not_halt_pruefen(sekunden=0.0):
    """Wartet (höchstens `sekunden`) und bricht sofort ab, wenn der Not-Halt gedrückt wurde."""
    if ml.not_halt.wait(sekunden) if sekunden > 0 else ml.not_halt.is_set():
        raise NotHalt()


def not_halt_terminal():
    """Hintergrund-Thread: Enter im Terminal (auch über SSH) löst den Not-Halt aus."""
    def lauschen():
        try:
            input()
        except EOFError:
            return
        ml.not_halt.set()
        print("\n!!! NOT-HALT (Enter) – keine Befehle mehr")
    threading.Thread(target=lauschen, daemon=True).start()
# Kopfsuche: ist der Marker nicht im Bild, probiert pib diese Kopfstellungen (Grad, relativ zur
# geplanten, in dieser Reihenfolge).
# Drehen: positiv = weiter zur Seite des Arms (wird je Seite umgerechnet); neigen: negativ = nach unten.
# Zuerst nach unten (die echte Hand hängt eher tiefer als im Modell: Durchhang), in kleinen, aufeinander
# folgenden Schritten – kein wildes Hin und Her. Nach oben wird erst ganz zum Schluss gesucht.
KOPF_SUCHE = [(0, -10), (10, -10), (10, -20), (0, -20), (-10, -20), (-10, -10), (-10, 0), (10, 0),
              (20, -10), (20, -25), (0, -30), (-15, -30), (20, 0), (0, 10), (15, 10), (-15, 10), (0, 20)]
KOPF_GRENZE = 50
# Zentrieren: Marker soll nicht am Bildrand kleben (bewegt sich die Hand etwas, wäre er sonst weg).
MITTE_GRAD = (8, 6)            # so weit darf der Marker seitlich/senkrecht von der Bildmitte weg sein (Grad)
# Kopfbewegung je Grad Blickwinkel im Bild (Cerebra): Marker rechts im Bild -> turn kleiner (rechts = negativ,
# wie in posen_rechts.json), Marker unten im Bild -> tilt kleiner (unten = negativ). Wird beim ersten
# Zentrieren geprüft und umgedreht, falls der Marker dadurch weiter aus der Mitte rutscht.
ZENTRIER_RICHTUNG = {"turn_head_motor": -1.0, "tilt_forward_motor": -1.0}
KOPF_BERUHIGEN = 0.4           # s: nach jedem Suchschritt warten, bis der Kopf ausgeschwungen ist
KOPF_NEIGEN = (-30, 40)        # nicht stärker nach unten: bei −40 passten die Messungen links schlecht zum Modell


def fahren_beide(arm, pose, rest=None, gestaffelt=False):
    """Fährt beide Arme (und `rest`, z. B. den Kopf). Standard: alles in EINER Nachricht wie Cerebra – so
    laufen die Servos gemeinsam an und zucken nicht (am echten pib 07.12.2026). Mit gestaffelt=True erst der
    rechte, dann der linke Arm, dann der Rest (so war es, als jeder Motor noch einzeln geschickt wurde und
    zwölf gleichzeitig anlaufende Servos die Spannung einbrechen ließen, 06.12.2026)."""
    if not gestaffelt:
        arm.fahren({**pose, **(rest or {})})
        return
    for seite in SEITEN:
        teil = {m: w for m, w in pose.items() if m in SEITEN[seite]["grundpose"]}
        if teil:
            arm.fahren(teil)
    if rest:
        arm.fahren(rest)


class Sprecher:
    """pib sagt, was er gerade tut – über isentos Sprachausgabe (pib-backend ab v0.7):
    Dienst /play_audio_from_speech, lokale Stimme „Supertone“ (keine Cloud). Whisper auf pib ist übrigens
    die Spracherkennung (Hören), nicht die Ausgabe. Gibt es den Dienst nicht (altes Backend) oder antwortet
    er nicht, wird einmal gewarnt und danach still weitergemacht. Die Ansagen werden nicht abgewartet
    (join = False) – die Kalibrierung läuft weiter, während pib spricht."""

    def __init__(self, ros, an=True, stimme="Female"):
        self.an, self.stimme, self.gewarnt = an, stimme, False
        self.dienst = roslibpy.Service(ros, "/play_audio_from_speech", "datatypes/PlayAudioFromSpeech") if an else None

    def sagen(self, text):
        print(f"  🔊 {text}")
        if not self.an:
            return
        anfrage = roslibpy.ServiceRequest({"speech": text, "gender": self.stimme, "language": "German",
                                           "join": False, "tts_engine": "supertone", "voice_id": "", "turn_id": ""})

        def fehler(e):
            if not self.gewarnt:
                print(f"  ! Sprachausgabe geht nicht ({e}) – weiter ohne Ansagen")
                self.gewarnt, self.an = True, False

        self.dienst.call(anfrage, lambda antwort: None, fehler, timeout=10)


class Arm:
    """Schickt Motorbefehle an pib – ein Motor pro Nachricht, wie der Viewer.

    Normal (wie Cerebra): je Motor ein Befehl mit dem Zielwinkel, der Servo fährt mit voller
    Geschwindigkeit hin. Danach kurz warten, bis er angekommen ist (geschätzt aus dem größten Weg).

    Sanft fahren (sanft=True, alte Variante – am echten pib langsam und abgehackt, weil jeder Servo
    jedes Zwischenziel anfährt und abbremst; der Roboter schaukelt sich dabei auf): Die Bewegung wird in viele kleine Schritte zerlegt (10 je Sekunde), und alle
    Gelenke folgen demselben ruckfreien Verlauf (Minimum-Jerk: langsam anfahren, in der Mitte am
    schnellsten, sanft abbremsen). So kommen alle Gelenke gleichzeitig an – der Arm nimmt den Weg,
    der im Zwilling auf Kollision geprüft wurde – und der Roboter schaukelt sich nicht auf.
    Die Befehle werden abgeschickt, ohne auf die Antwort zu warten; sonst bremst jede Antwort
    (rund 50–100 ms je Motor) die ganze Bewegung aus."""

    SERVO_GRAD_JE_S = 200          # vorsichtige Schätzung für die Servos unter Last (leer eher 300–400)

    def __init__(self, host, einheit, start, tempo=30.0, takt=0.1, ausfuehrlich=False, sanft=False):
        self.ros = roslibpy.Ros(host=host, port=9090)
        self.ros.run()
        self.dienst = roslibpy.Service(self.ros, "/apply_joint_trajectory", "datatypes/ApplyJointTrajectory")
        self.einheit = einheit
        self.jetzt = dict(start)
        self.tempo = tempo                 # höchste Gelenkgeschwindigkeit in Grad je Sekunde
        self.takt = takt                   # Sekunden zwischen zwei Befehlen
        self.ausfuehrlich = ausfuehrlich
        self.sanft = sanft
        self.offen = 0                     # abgeschickte Befehle ohne Antwort

    @staticmethod
    def verlauf(t):
        """Minimum-Jerk: 0 → 1 ohne Ruck am Anfang und am Ende (t von 0 bis 1)."""
        return 10 * t ** 3 - 15 * t ** 4 + 6 * t ** 5

    def fahren(self, pose, dauer=None):
        ziel = {**self.jetzt, **pose}
        bewegt = {m: (self.jetzt.get(m, ziel[m]), ziel[m]) for m in ziel if self.jetzt.get(m) != ziel[m]}
        if not bewegt:
            return
        weg = max(abs(b - a) for a, b in bewegt.values())
        if not self.sanft:
            self.senden({m: b for m, (a, b) in bewegt.items()})
            self.jetzt = ziel
            not_halt_pruefen(0.25 + weg / self.SERVO_GRAD_JE_S)          # bis die Servos ungefähr da sind
            return
        # Minimum-Jerk ist in der Mitte 1,875-mal so schnell wie im Schnitt
        dauer = dauer or max(1.0, 1.875 * weg / self.tempo)
        schritte = max(1, int(round(dauer / self.takt)))
        gesendet = {m: a for m, (a, b) in bewegt.items()}
        t0 = time.time()
        for k in range(1, schritte + 1):
            s = self.verlauf(k / schritte)
            zwischen = {}
            for m, (a, b) in bewegt.items():
                w = a + (b - a) * s
                if abs(w - gesendet[m]) >= 0.2 or k == schritte:     # winzige Änderungen nicht senden
                    zwischen[m] = gesendet[m] = w
            self.senden(zwischen)
            rest = t0 + k * self.takt - time.time()                   # fester Takt, unabhängig vom Senden
            if rest > 0:
                not_halt_pruefen(rest)
        self.jetzt = ziel
        for _ in range(50):                                            # letzte Antworten abwarten (max. 1 s)
            if self.offen == 0:
                break
            time.sleep(0.02)

    def senden(self, pose):
        """Schickt eine Haltung an pib.

        rad (pib-backend ab v0.7.3): wie Cerebra EINE Nachricht für alle Motoren – ein Punkt, der alle
        Winkel enthält. Das Backend setzt alle Motoren in einem Rutsch, die Servoplatinen fahren mit
        ihrer eingestellten Rampe (Cerebra: velocity/acceleration). So zuckt pib auch dann nicht,
        wenn viele Motoren gleichzeitig loslaufen.
        centi (alte Installationen bis v0.7.2): je Motor eine eigene Nachricht wie früher."""
        not_halt_pruefen()
        if not pose:
            return
        if self.einheit == "rad":
            namen = list(pose)
            self._anfragen(namen, [[float(np.radians(pose[m])) for m in namen]])
        else:
            for motor, grad in pose.items():
                self._anfragen([motor], [[float(round(grad * 100))]])

    def _anfragen(self, namen, punkte):
        """Eine Anfrage an /apply_joint_trajectory: `punkte` = Liste von Positionslisten."""
        anfrage = roslibpy.ServiceRequest({"joint_trajectory": {
            "header": {"stamp": {"sec": 0, "nanosec": 0}, "frame_id": ""},
            "joint_names": namen,
            "points": [{"positions": p, "velocities": [], "accelerations": [], "effort": [],
                        "time_from_start": {"sec": 0, "nanosec": 0}} for p in punkte]}})
        while self.offen > 40:                                     # pib nicht überfluten
            time.sleep(0.005)
        self.offen += 1
        text = ", ".join(namen) if len(namen) <= 2 else f"{len(namen)} Motoren"

        def fertig(antwort):
            self.offen -= 1
            if self.ausfuehrlich:
                print(f"    {text} -> {dict(antwort)}")
            if antwort.get("successful") is False:
                # Neues Backend meldet je Motor, was schiefging
                gruende = [f"{r.get('motor_name')}: {r.get('error_code')} {r.get('detail', '')}".strip()
                           for r in antwort.get("results", []) if not r.get("successful", True)]
                print(f"  ! abgelehnt ({text}): {'; '.join(gruende) or dict(antwort)}")

        def fehler(e):
            self.offen -= 1
            print(f"  ! {text}: keine Antwort ({e})")

        self.dienst.call(anfrage, fertig, fehler, timeout=3)


class Kamera:
    """Liest die Kamera im Hintergrund weiter – auch während der Arm fährt. So bleiben Livebild und
    Augen (die schauen auf die Hand, siehe marker_live.blickziel) immer aktuell."""

    def __init__(self, bilder, K, D):
        self.bilder, self.K, self.D = bilder, K, D
        self.neu = threading.Condition()
        self.zaehler, self.funde, self.bild = 0, [], None
        self.zuletzt = {}                 # Marker-ID -> (Zeit, Fund): wo war er zuletzt zu sehen?
        self.video, self.video_t0, self.video_n = None, 0.0, 0
        threading.Thread(target=self._lesen, daemon=True).start()

    # --- Video aus pibs Sicht (für README/GIF): beschriftete Kamerabilder in Echtzeit mitschreiben
    VIDEO_FPS, VIDEO_GROESSE = 15, (640, 480)

    def aufnahme_starten(self, pfad):
        v = cv2.VideoWriter(pfad, cv2.VideoWriter_fourcc(*"mp4v"), self.VIDEO_FPS, self.VIDEO_GROESSE)
        if not v.isOpened():
            print(f"WARN: Video {pfad} lässt sich nicht schreiben – ohne Aufnahme weiter")
            return
        with self.neu:
            self.video, self.video_t0, self.video_n = v, time.time(), 0
        print(f"Aufnahme aus pibs Sicht: {pfad}")

    def aufnahme_beenden(self):
        with self.neu:
            v, self.video = self.video, None
        if v is not None:
            v.release()

    def _aufnehmen(self, bild):
        """Schreibt so viele Bilder, dass das Video in Echtzeit läuft (fehlende werden wiederholt)."""
        klein = cv2.resize(bild, self.VIDEO_GROESSE, interpolation=cv2.INTER_AREA)
        cv2.putText(klein, "pib sieht", (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2, cv2.LINE_AA)
        soll = int((time.time() - self.video_t0) * self.VIDEO_FPS) + 1
        while self.video_n < soll:
            self.video.write(klein)
            self.video_n += 1

    def _lesen(self):
        for roh in self.bilder:
            funde, bild = ml.marker_finden(roh, self.K, self.D)
            ml.letzte_funde = funde
            ml.letztes_jpeg = cv2.imencode(".jpg", bild, [cv2.IMWRITE_JPEG_QUALITY, 75])[1].tobytes()
            jetzt = time.time()
            for f in funde:
                self.zuletzt[f["id"]] = (jetzt, f)
            with self.neu:
                if self.video is not None:
                    self._aufnehmen(bild)
                self.funde, self.bild = funde, bild
                self.zaehler += 1
                self.neu.notify_all()

    def fund(self, marker_id, bilder=4, verwerfen=2):
        """Sucht den Marker in frischen Bildern und gibt den Fund zurück (oder None). Zählt Bilder statt
        Sekunden: Die ersten `verwerfen` Bilder stammen evtl. noch aus der Bewegung (Kamera und Auswertung
        hängen etwas hinterher, Bewegungsunschärfe), danach wird in bis zu `bilder` neuen Bildern gesucht –
        egal wie schnell die Auswertung läuft."""
        for _ in range(verwerfen):
            self.naechstes()
        for _ in range(bilder):
            funde, _ = self.naechstes()
            f = next((f for f in funde if f["id"] == marker_id), None)
            if f is not None:
                return f
        return None

    def sieht(self, marker_id, bilder=4, verwerfen=2):
        return self.fund(marker_id, bilder, verwerfen) is not None

    def naechstes(self):
        """Wartet auf das nächste neue Bild. Gibt (Funde, beschriftetes Bild) zurück."""
        with self.neu:
            z = self.zaehler
            self.neu.wait_for(lambda: self.zaehler > z, timeout=2)
            return self.funde, self.bild


def ruhig_warten(kamera, marker_id, hoechstens, fenster=6, spanne_mm=2.0):
    """Wartet, bis der Arm ausgeschwungen ist: Die letzten Markerlagen liegen innerhalb von 2 mm.
    Ist der Marker nicht zu sehen, wird höchstens so lange gewartet wie angegeben."""
    t0 = time.time()
    lagen = []
    while time.time() - t0 < hoechstens:
        funde, _ = kamera.naechstes()
        f = next((f for f in funde if f["id"] == marker_id), None)
        if f is None:
            continue
        lagen = (lagen + [f["tvec_mm"]])[-fenster:]
        if len(lagen) == fenster and np.ptp(np.array(lagen), axis=0).max() < spanne_mm:
            return time.time() - t0
    return None


def messen(kamera, anzahl, marker_id=0, max_bilder=150):
    """Sammelt Markerlagen aus mehreren Bildern. Gibt Mittel, Streuung, Anzahl, letztes Bild."""
    for _ in range(2):                       # Bilder aus der Bewegung verwerfen
        kamera.naechstes()
    tvecs, rvecs, bild = [], [], None
    for _ in range(max_bilder):
        funde, bild = kamera.naechstes()
        for f in funde:
            if f["id"] == marker_id:
                tvecs.append(f["tvec_mm"])
                rvecs.append(f["rvec"])
        if len(tvecs) >= anzahl:
            break
    if not tvecs:
        return None, bild
    t = np.array(tvecs)
    R = np.mean([cv2.Rodrigues(np.array(r))[0] for r in rvecs], axis=0)   # Drehungen mitteln …
    u, _, vt = np.linalg.svd(R)                                         # … und wieder orthonormal machen
    rvec = cv2.Rodrigues(u @ vt)[0].ravel()
    return {"tvec_mm": np.median(t, axis=0).round(2).tolist(), "rvec": rvec.round(5).tolist(),
            "streuung_mm": t.std(axis=0).round(2).tolist(), "bilder": len(tvecs)}, bild


def kopf_suchen(arm, kamera, marker_id, seite, plan=None):
    """Bewegt den Kopf, bis der Marker im Bild ist. Gibt den Versatz (dreh, neig) zur Startstellung
    zurück oder None. Reihenfolge: zuerst der geplante Kopfwinkel ohne gelernten Versatz (`plan`), dann
    Stellungen rund um den Start – die nächstgelegenen zuerst, nach beiden Seiten gleich (früher zuerst
    zur Seite des Arms: Lag die Hand vor der Körpermitte, schaute der Kopf weit daneben, 07.12.2026)."""
    start = {m: arm.jetzt[m] for m in KOPF}
    # Seite des Arms in Cerebra-Drehrichtung: rechts = negativ (siehe posen_rechts.json), links = positiv
    zur_seite = -1 if seite == "rechts" else 1
    ring = sorted({(zur_seite * d, n) for d, n in KOPF_SUCHE} | {(-zur_seite * d, n) for d, n in KOPF_SUCHE},
                  key=lambda dn: (np.hypot(*dn), -zur_seite * dn[0], dn[1] > 0))   # nah zuerst, bei Gleichstand Arm-Seite, unten
    kandidaten = []
    if plan:
        kandidaten.append((plan["turn_head_motor"] - start["turn_head_motor"],
                           plan["tilt_forward_motor"] - start["tilt_forward_motor"]))
    kandidaten += [dn for dn in ring if dn != (0, 0)]
    # War der Marker während der Armbewegung kurz zu sehen? Dann zuerst in diese Richtung schauen.
    zeit, f = kamera.zuletzt.get(marker_id, (0, None))
    if f is not None and time.time() - zeit < 4:
        wx, wy = blickwinkel(f)
        hin = (ZENTRIER_RICHTUNG["turn_head_motor"] * wx, ZENTRIER_RICHTUNG["tilt_forward_motor"] * wy)
        kandidaten.insert(0, (float(np.clip(hin[0], -30, 30)), float(np.clip(hin[1], -30, 30))))
        print(f"  zuletzt gesehen {time.time() - zeit:.1f} s vorher – schaue zuerst dorthin")
    for dreh, neig in kandidaten:
        ziel = {"turn_head_motor": float(np.clip(start["turn_head_motor"] + dreh, -KOPF_GRENZE, KOPF_GRENZE)),
                "tilt_forward_motor": float(np.clip(start["tilt_forward_motor"] + neig, *KOPF_NEIGEN))}
        arm.fahren(ziel)
        not_halt_pruefen(KOPF_BERUHIGEN)
        if kamera.sieht(marker_id):
            print(f"  Marker gefunden mit Kopf {ziel}")
            return (dreh, neig)
    arm.fahren(start)
    return None


VERSATZ_MAX = 10   # Grad: so viel darf der gelernte Kopf-Versatz höchstens ausmachen (der Plan zielt schon auf die Mitte)


def versatz_begrenzen(dreh, neig):
    return float(np.clip(dreh, -VERSATZ_MAX, VERSATZ_MAX)), float(np.clip(neig, -VERSATZ_MAX, VERSATZ_MAX))


def blickwinkel(fund):
    """Wo liegt der Marker im Bild? (seitlich, senkrecht) in Grad, 0 = Bildmitte, rechts/unten positiv."""
    x, y, z = fund["tvec_mm"]
    return np.degrees(np.arctan2(x, z)), np.degrees(np.arctan2(y, z))


def zentrieren(arm, kamera, marker_id, versuche=4):
    """Dreht/neigt den Kopf, bis der Marker in der Bildmitte liegt (±MITTE_GRAD). Gibt die gesamte
    Kopfkorrektur (dreh, neig) zurück. Prüft dabei die Drehrichtungen selbst (ZENTRIER_RICHTUNG)."""
    gesamt = [0.0, 0.0]
    f = kamera.fund(marker_id)
    for _ in range(versuche):
        if f is None:
            break
        wx, wy = blickwinkel(f)
        if abs(wx) <= MITTE_GRAD[0] and abs(wy) <= MITTE_GRAD[1]:
            break
        vorher = {"turn_head_motor": abs(wx), "tilt_forward_motor": abs(wy)}
        schritt = {"turn_head_motor": ZENTRIER_RICHTUNG["turn_head_motor"] * wx * 0.8 if abs(wx) > MITTE_GRAD[0] else 0.0,
                   "tilt_forward_motor": ZENTRIER_RICHTUNG["tilt_forward_motor"] * wy * 0.8 if abs(wy) > MITTE_GRAD[1] else 0.0}
        ziel = {"turn_head_motor": float(np.clip(arm.jetzt["turn_head_motor"] + schritt["turn_head_motor"], -KOPF_GRENZE, KOPF_GRENZE)),
                "tilt_forward_motor": float(np.clip(arm.jetzt["tilt_forward_motor"] + schritt["tilt_forward_motor"], *KOPF_NEIGEN))}
        bewegt = {m: ziel[m] - arm.jetzt[m] for m in KOPF}
        if max(abs(v) for v in bewegt.values()) < 1:
            break                                     # Kopf am Anschlag: besser geht es nicht
        zurueck = {m: arm.jetzt[m] for m in KOPF}
        arm.fahren(ziel)
        not_halt_pruefen(KOPF_BERUHIGEN)
        f = kamera.fund(marker_id)
        nachher = dict(zip(KOPF, map(abs, blickwinkel(f)))) if f is not None else None
        if nachher is None:
            # Marker kurz verloren (Unschärfe, Verzögerung) – das sagt nichts über die Richtung:
            # zurück, wo er zu sehen war, und mit dem Zentrieren aufhören. Nichts umdrehen.
            arm.fahren(zurueck)
            not_halt_pruefen(KOPF_BERUHIGEN)
            print("  Marker beim Zentrieren verloren – Kopf zurück")
            break
        # Deutlich weiter weg als vorher (> 3°) → Kopf dreht für dieses Gelenk andersherum
        falsch = [m for m in KOPF if abs(bewegt[m]) >= 3 and nachher[m] > vorher[m] + 3]
        if falsch:
            for m in falsch:
                ZENTRIER_RICHTUNG[m] *= -1
                print(f"  {m}: Richtung fürs Zentrieren umgedreht")
            arm.fahren(zurueck)                       # zurück und mit der neuen Richtung noch mal
            not_halt_pruefen(KOPF_BERUHIGEN)
            f = kamera.fund(marker_id)
            continue
        gesamt[0] += bewegt["turn_head_motor"]
        gesamt[1] += bewegt["tilt_forward_motor"]
    if any(abs(g) >= 1 for g in gesamt):
        print(f"  Marker zentriert (Kopf {gesamt[0]:+.0f}° drehen, {gesamt[1]:+.0f}° neigen)")
    return tuple(gesamt)


def posen_laden(name, pfad=None):
    """Haltungen neben diesem Skript (per scp kopiert) oder im Repo unter kalibrierung/ (git clone)."""
    kandidaten = [os.path.join(HIER, f"posen_{name}.json"),
                  os.path.join(os.path.dirname(HIER), "kalibrierung", f"posen_{name}.json")]
    pfad = pfad or next((k for k in kandidaten if os.path.exists(k)), kandidaten[-1])
    datei = json.load(open(pfad, encoding="utf-8"))
    if datei.get("seite", "rechts") != name:
        raise SystemExit(f"{pfad} enthält Haltungen für '{datei.get('seite', 'rechts')}', nicht für '{name}'.")
    print(f"Haltungen '{name}': {len(datei['posen'])} aus {pfad}")
    return datei["posen"]


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--seite", choices=[*SEITEN, "beide"], default="beide",
                   help="beide (Standard): erst rechter Arm, dann linker, zum Schluss beide Hände zugleich vor der Kamera")
    a.add_argument("--posen", default=None, help="nur mit --seite rechts/links: andere Haltungsdatei")
    a.add_argument("--host", default="localhost", help="rosbridge (auf dem Pi: localhost)")
    a.add_argument("--einheit", choices=["rad", "centi"], default="rad",
                   help="rad = pib-backend ab v0.7.3 (getestet: v0.7.19), centi = Hundertstel Grad (alte Installationen)")
    a.add_argument("--schrittweise", action="store_true",
                   help="vor jeder Haltung Enter drücken (dann Not-Halt nur über das Livebild)")
    a.add_argument("--pause", type=float, default=0.5, help="Sekunden Pause zwischen zwei Haltungen")
    a.add_argument("--warten", type=float, default=3.0,
                   help="höchstens so viele Sekunden warten, bis der Arm ausgeschwungen ist (meist kürzer)")
    a.add_argument("--bilder", type=int, default=15, help="Messungen je Haltung")
    a.add_argument("--sanft", action="store_true",
                   help="alte Fahrweise: viele kleine Schritte statt eines Befehls je Motor (langsam)")
    a.add_argument("--tempo", type=float, default=30.0, help="nur mit --sanft: höchste Gelenkgeschwindigkeit in Grad/s")
    a.add_argument("--fokus", type=int, default=None)
    a.add_argument("--ausfuehrlich", action="store_true", help="jeden Befehl mit Antwort anzeigen")
    a.add_argument("--ohne-kopfsuche", action="store_true", help="Kopf nicht suchen, wenn der Marker fehlt")
    a.add_argument("--gestaffelt", action="store_true",
                   help="bei beiden Händen erst den rechten, dann den linken Arm fahren (statt alles in einem Befehl)")
    a.add_argument("--sprechen", action="store_true",
                   help="pib sagt an, was er tut (isentos Sprachausgabe; kommt am echten pib stark verzögert, daher aus)")
    a.add_argument("--stumm", action="store_true", help=argparse.SUPPRESS)   # alt, jetzt Standard
    a.add_argument("--stimme", default="Female", choices=["Female", "Male"], help="Stimme der Ansagen")
    a.add_argument("--video", action="store_true", help="Kamerabild aus pibs Sicht als kamera.mp4 mitschreiben (Promo-Video)")
    a.add_argument("--container", default=kamera_container.STANDARD,
                   help="isento-Kamera-Container, der während der Kalibrierung angehalten wird (\"\" = nicht anfassen)")
    args = a.parse_args()

    # Ablauf: (Abschnitt, Haltungen). Bei einem Arm bleibt der andere in der Grundpose hängen.
    if args.seite == "beide":
        ablauf = [("rechts", posen_laden("rechts")), ("links", posen_laden("links")), ("beide", posen_laden("beide"))]
    else:
        ablauf = [(args.seite, posen_laden(args.seite, args.posen))]
    grundpose = {**SEITEN["rechts"]["grundpose"], **SEITEN["links"]["grundpose"]}

    kamera_container.kamera_freigeben(args.container)   # hält den isento-Container an, am Ende wieder an
    bilder, K, D = ml.kamera_quelle(args.fokus)
    threading.Thread(target=ThreadingHTTPServer(("", 8080), ml.Ansicht).serve_forever, daemon=True).start()
    kamera = Kamera(bilder, K, D)
    ml.not_halt_knopf = True                              # roter Knopf im Livebild
    print("Livebild: http://<pi-adresse>:8080   Augen, die der Hand folgen: "
          "http://<pi-adresse>:8000/augen/?quelle=http://<pi-adresse>:8080/gesicht.json")
    print("Erwartete Grundpose in Cerebra (beide Arme):")
    for seite in SEITEN:
        print(f"  {seite}: " + ", ".join(f"{m} {w}" for m, w in SEITEN[seite]["grundpose"].items()))
    input("pib muss jetzt genau so stehen (in Cerebra prüfen!), Kopf gerade. Enter = weiter, Strg+C = Abbruch ")
    arm = Arm(args.host, args.einheit, {**grundpose, **KOPF}, args.tempo, ausfuehrlich=args.ausfuehrlich,
              sanft=args.sanft)

    if not args.schrittweise:
        not_halt_terminal()
        print("\n>>> NOT-HALT: Enter drücken (oder roter Knopf im Livebild). Strg+C = abbrechen + Grundpose <<<\n")
    stempel = datetime.now().strftime("%Y%m%d_%H%M")
    ordner = os.path.join(HIER, f"messung_{stempel}_{args.seite}")
    os.makedirs(ordner, exist_ok=True)
    if args.video:
        kamera.aufnahme_starten(os.path.join(ordner, "kamera.mp4"))
    ergebnis = {"datum": stempel, "seite": args.seite, "einheit": args.einheit, "kopf": KOPF,
                "marker_id": {s: SEITEN[s]["marker_id"] for s in SEITEN},
                "K": K.tolist(), "D": D.tolist(), "marker_mm": ml.MARKER_MM, "messungen": []}

    def speichern(seite, pose, m, zugleich=None):
        eintrag = {"seite": seite, "cerebra_grad": {k: pose[k] for k in SEITEN[seite]["grundpose"]},
                   "kopf_grad": {k: round(arm.jetzt[k], 1) for k in KOPF}, **m}
        if zugleich:
            eintrag["zugleich"] = zugleich              # Nummer der Haltung mit beiden Händen
        ergebnis["messungen"].append(eintrag)
        json.dump(ergebnis, open(os.path.join(ordner, "messung.json"), "w"), indent=1)

    sprecher = Sprecher(arm.ros, an=args.sprechen and not args.stumm, stimme=args.stimme)
    # Mimik auf pibs Bildschirm (augen/ holt sie über /gesicht.json): beim Fahren und Suchen manchmal
    # angestrengt, Hand gefunden → erstaunt, Hand nicht gesehen → skeptisch
    mimik = ml.stimmung_setzen
    try:
        sprecher.sagen("Ich beginne mit der Kalibrierung.")
        print("Kopf gerade …")
        arm.fahren(KOPF)
        time.sleep(0.5)
        kopf_versatz = {"rechts": None, "links": None}     # gelernt aus der Kopfsuche, je Seite
        for abschnitt, posen in ablauf:
            print(f"\n=== {dict(rechts='Rechter Arm', links='Linker Arm', beide='Beide Hände zugleich')[abschnitt]}"
                  f" ({len(posen)} Haltungen) ===")
            sprecher.sagen({"rechts": f"Rechter Arm, {len(posen)} Haltungen.",
                            "links": f"Linker Arm, {len(posen)} Haltungen.",
                            "beide": f"Jetzt beide Hände, {len(posen)} Haltungen."}[abschnitt])
            seiten = list(SEITEN) if abschnitt == "beide" else [abschnitt]
            motoren = [mo for s in seiten for mo in SEITEN[s]["grundpose"]]
            for nr, p in enumerate(posen, 1):
                pose = {mo: p[mo] for mo in motoren}
                kopf_ziel = {k: p.get("kopf", KOPF)[k] for k in KOPF}
                kopf_plan = dict(kopf_ziel)
                v = kopf_versatz.get(abschnitt)
                if v:                                         # Kopf gleich so hinstellen, wie es zuletzt geklappt hat
                    kopf_ziel = {"turn_head_motor": float(np.clip(kopf_ziel["turn_head_motor"] + v[0], -KOPF_GRENZE, KOPF_GRENZE)),
                                 "tilt_forward_motor": float(np.clip(kopf_ziel["tilt_forward_motor"] + v[1], *KOPF_NEIGEN))}
                print(f"\nHaltung {nr}/{len(posen)}: {pose}, Kopf {kopf_ziel}")
                if args.schrittweise:
                    wahl = input("  Enter = anfahren, s = überspringen, q = abbrechen: ").strip().lower()
                    if wahl == "q":
                        raise KeyboardInterrupt
                    if wahl == "s":
                        print("  übersprungen")
                        continue
                else:
                    not_halt_pruefen(args.pause)
                sprecher.sagen(f"Haltung {nr}.")
                mimik("angestrengt" if random.random() < 0.5 else None)   # nur manchmal, sonst wirkt es gespielt
                t_start = time.time()
                if abschnitt == "beide":
                    if not p.get("direkt") and nr > 1:       # nicht direkt erreichbar: erst über die Grundpose
                        fahren_beide(arm, grundpose, KOPF, args.gestaffelt)
                    fahren_beide(arm, pose, kopf_ziel, args.gestaffelt)
                else:
                    arm.fahren({**pose, **kopf_ziel})      # Arm und Kopf gleichzeitig
                erster = SEITEN[seiten[0]]["marker_id"]
                if abschnitt != "beide" and not args.ohne_kopfsuche and not kamera.sieht(erster, bilder=6):
                    # Marker nicht im Bild: nicht erst lange warten, sondern gleich mit dem Kopf suchen
                    sprecher.sagen("Ich suche meine Hand.")
                    mimik("angestrengt")
                    gefunden = kopf_suchen(arm, kamera, erster, abschnitt, plan=kopf_plan)
                    if gefunden:                              # merken: nächste Haltung dieser Seite gleich so
                        alt = kopf_versatz[abschnitt] or (0, 0)
                        kopf_versatz[abschnitt] = versatz_begrenzen(alt[0] + gefunden[0], alt[1] + gefunden[1])
                if abschnitt != "beide" and not args.ohne_kopfsuche:
                    # Marker in die Bildmitte holen – am Rand wäre er bei kleinen Bewegungen gleich wieder weg
                    korr = zentrieren(arm, kamera, erster)
                    if any(korr):
                        alt = kopf_versatz[abschnitt] or (0, 0)
                        # nur halb übernehmen: jede Haltung braucht etwas anderes, der Mittelwert zählt
                        kopf_versatz[abschnitt] = versatz_begrenzen(alt[0] + 0.5 * korr[0], alt[1] + 0.5 * korr[1])
                if kopf_versatz.get(abschnitt):
                    print(f"  Kopf-Versatz {abschnitt}: {np.round(kopf_versatz[abschnitt], 0)}")
                ruhe = ruhig_warten(kamera, erster, args.warten)
                print(f"  gefahren in {time.time() - t_start:.1f} s" +
                      (f", ausgeschwungen nach {ruhe:.1f} s" if ruhe is not None else ""))
                gesehen = 0
                for seite in seiten:
                    mid = SEITEN[seite]["marker_id"]
                    m, bild = messen(kamera, args.bilder, marker_id=mid, max_bilder=40)
                    hand = {"rechts": "rechte", "links": "linke"}[seite]
                    if m is None:
                        print(f"  Marker {seite} nicht gesehen")
                        sprecher.sagen(f"Ich sehe meine {hand} Hand nicht.")
                        mimik("skeptisch", 3)
                        continue
                    gesehen += 1
                    if abschnitt != "beide":
                        sprecher.sagen("Hand gefunden.")
                        mimik("erstaunt", 2.5)
                    print(f"  Marker {seite} bei {np.round(np.array(m['tvec_mm']) / 10, 1)} cm, "
                          f"Streuung {m['streuung_mm']} mm")
                    speichern(seite, pose, m, zugleich=nr if abschnitt == "beide" else None)
                cv2.imwrite(os.path.join(ordner, f"{abschnitt}_{nr:02d}.jpg"), kamera.naechstes()[1])
                if abschnitt == "beide":
                    if gesehen == 2:
                        print("  beide Marker gleichzeitig im Bild ✓")
                        sprecher.sagen("Beide Hände gefunden.")
                        mimik("erstaunt", 2.5)
            if abschnitt == "beide":
                print("  Beide Arme zurück in die Grundpose")
                fahren_beide(arm, grundpose, KOPF, args.gestaffelt)
            else:
                print(f"  {dict(rechts='rechter', links='linker')[abschnitt].capitalize()} Arm zurück in die Grundpose")
                arm.fahren({**SEITEN[abschnitt]["grundpose"], **KOPF})
    except NotHalt:
        sprecher.sagen("Not-Halt. Ich bleibe stehen.")
        mimik("erstaunt", 4)
        print("NOT-HALT: pib bleibt so stehen. Arme in Cerebra (oder per Hand bei abgeschalteter Spannung) "
              "zurückstellen.")
    except KeyboardInterrupt:
        print("\nAbgebrochen.")
    finally:
        if not ml.not_halt.is_set():
            print("Zurück in die Grundpose.")
            try:
                fahren_beide(arm, grundpose, KOPF, args.gestaffelt)
            except NotHalt:
                print("NOT-HALT: pib bleibt so stehen.")
            time.sleep(1)
        sprecher.sagen(f"Fertig. Ich habe {len(ergebnis['messungen'])} Messungen.")
        ml.stimmung_setzen("freundlich", 5)
        time.sleep(1)   # damit die letzte Ansage noch rausgeht, bevor die Verbindung schließt
        kamera.aufnahme_beenden()
        ml.kamera_beenden()          # Kamera freigeben, bevor der Kamera-Container wieder startet
        time.sleep(0.5)
        arm.ros.terminate()
    print(f"\n{len(ergebnis['messungen'])} Markerlagen gemessen -> {ordner}/messung.json")


if __name__ == "__main__":
    main()
