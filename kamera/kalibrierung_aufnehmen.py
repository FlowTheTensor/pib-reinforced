"""
kalibrierung_aufnehmen.py – fährt beide Arme nacheinander durch die Kalibrier-Haltungen und misst
jedes Mal die Lage des Markers auf dem Handrücken (Marker-ID 0 rechts, 1 links). Zum Schluss kommen
Haltungen, bei denen beide Hände gleichzeitig vor der Kamera sind (beide Marker in einem Bild).

Läuft auf dem Raspberry Pi (Kamera und rosbridge sind dort). Ablauf je Haltung:
  1. Haltung über /apply_joint_trajectory sanft anfahren (ruckfreier Verlauf, 10 Befehle je Sekunde) – der Kopf dreht und neigt sich
     gleichzeitig zur Hand (Kopfstellung aus posen_<seite>.json, berechnet im Zwilling)
  2. warten, bis der Arm ausgeschwungen ist (Markerlage bleibt ruhig, meist unter 1 s)
  3. Marker in vielen Bildern messen, Mittelwert und Streuung speichern.
     Ist er nicht im Bild, sucht pib ihn mit dem Kopf (nicht bei „beide Hände zugleich“).
     Die tatsächliche Kopfstellung wird mitgespeichert.
Das Livebild läuft dabei wie bei marker_live.py unter http://pib.local:8080

Ergebnis: messung_<datum>_<seite>/messung.json (Cerebra-Winkel + Markerlage je Haltung) und je Haltung ein Bild.
Die Auswertung (Nullpunkte der Gelenke, Lage der Kamera) folgt am PC.

Den isento-Kamera-Container hält das Skript selbst an und startet ihn am Ende wieder (--container).
Aufruf:
  python kalibrierung_aufnehmen.py                 # beide Arme + beide zugleich, vor jeder Haltung Enter
  python kalibrierung_aufnehmen.py --seite links   # nur der linke Arm (Haltungen aus posen_links.json)
  python kalibrierung_aufnehmen.py --auto          # alle Haltungen ohne Nachfrage
Haltungen: posen_<seite>.json neben diesem Skript oder (im git-Clone) unter ../kalibrierung/.
Benötigt zusätzlich: pip install roslibpy
"""
import argparse
import json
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
# Kopfsuche: ist der Marker nicht im Bild, probiert pib diese Kopfstellungen (Grad, relativ zur
# geplanten, in dieser Reihenfolge).
KOPF_SUCHE = [(0, 15), (0, -15), (0, 30), (0, -30), (15, 15), (-15, 15), (15, -15), (-15, -15),
              (15, 0), (-15, 0), (0, 45), (0, -45), (15, 30), (-15, 30), (15, -30), (-15, -30)]
KOPF_GRENZE = 50
KOPF_NEIGEN = (-30, 40)        # nicht stärker nach unten: bei −40 passten die Messungen links schlecht zum Modell


class Arm:
    """Schickt Motorbefehle an pib – ein Motor pro Nachricht, wie der Viewer.

    Sanft fahren: Die Bewegung wird in viele kleine Schritte zerlegt (10 je Sekunde), und alle
    Gelenke folgen demselben ruckfreien Verlauf (Minimum-Jerk: langsam anfahren, in der Mitte am
    schnellsten, sanft abbremsen). So kommen alle Gelenke gleichzeitig an – der Arm nimmt den Weg,
    der im Zwilling auf Kollision geprüft wurde – und der Roboter schaukelt sich nicht auf.
    Die Befehle werden abgeschickt, ohne auf die Antwort zu warten; sonst bremst jede Antwort
    (rund 50–100 ms je Motor) die ganze Bewegung aus."""

    def __init__(self, host, einheit, start, tempo=30.0, takt=0.1, ausfuehrlich=False):
        self.ros = roslibpy.Ros(host=host, port=9090)
        self.ros.run()
        self.dienst = roslibpy.Service(self.ros, "/apply_joint_trajectory", "datatypes/ApplyJointTrajectory")
        self.einheit = einheit
        self.jetzt = dict(start)
        self.tempo = tempo                 # höchste Gelenkgeschwindigkeit in Grad je Sekunde
        self.takt = takt                   # Sekunden zwischen zwei Befehlen
        self.ausfuehrlich = ausfuehrlich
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
                time.sleep(rest)
        self.jetzt = ziel
        for _ in range(50):                                            # letzte Antworten abwarten (max. 1 s)
            if self.offen == 0:
                break
            time.sleep(0.02)

    def senden(self, pose):
        for motor, grad in pose.items():
            wert = np.radians(grad) if self.einheit == "rad" else round(grad * 100)
            anfrage = roslibpy.ServiceRequest({"joint_trajectory": {
                "joint_names": [motor],
                "points": [{"positions": [float(wert)], "velocities": [], "accelerations": [], "effort": [],
                            "time_from_start": {"sec": 0, "nanosec": 1000000}}]}})
            while self.offen > 40:                                     # pib nicht überfluten
                time.sleep(0.005)
            self.offen += 1

            def fertig(antwort, motor=motor, wert=wert):
                self.offen -= 1
                if self.ausfuehrlich:
                    print(f"    {motor} = {wert:.3f}  ->  {dict(antwort)}")
                if antwort.get("successful") is False:
                    print(f"  ! {motor} abgelehnt: {dict(antwort)}")

            def fehler(e, motor=motor):
                self.offen -= 1
                print(f"  ! {motor}: keine Antwort ({e})")

            self.dienst.call(anfrage, fertig, fehler, timeout=3)


class Kamera:
    """Liest die Kamera im Hintergrund weiter – auch während der Arm fährt. So bleiben Livebild und
    Augen (die schauen auf die Hand, siehe marker_live.blickziel) immer aktuell."""

    def __init__(self, bilder, K, D):
        self.bilder, self.K, self.D = bilder, K, D
        self.neu = threading.Condition()
        self.zaehler, self.funde, self.bild = 0, [], None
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
            with self.neu:
                if self.video is not None:
                    self._aufnehmen(bild)
                self.funde, self.bild = funde, bild
                self.zaehler += 1
                self.neu.notify_all()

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


def kopf_suchen(arm, kamera, marker_id):
    """Bewegt den Kopf in kleinen Schritten, bis der Marker im Bild ist. Gibt True bei Erfolg."""
    start = {m: arm.jetzt[m] for m in KOPF}
    for dreh, neig in KOPF_SUCHE:
        ziel = {"turn_head_motor": float(np.clip(start["turn_head_motor"] + dreh, -KOPF_GRENZE, KOPF_GRENZE)),
                "tilt_forward_motor": float(np.clip(start["tilt_forward_motor"] + neig, *KOPF_NEIGEN))}
        arm.fahren(ziel)
        time.sleep(0.5)
        probe, _ = messen(kamera, anzahl=3, marker_id=marker_id, max_bilder=20)
        if probe is not None:
            print(f"  Marker gefunden mit Kopf {ziel}")
            return True
    arm.fahren(start)
    return False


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
    a.add_argument("--einheit", choices=["rad", "centi"], default="centi",
                   help="centi = Hundertstel Grad (pib-backend des Nutzers), rad = pib-backend ab Okt. 2026")
    a.add_argument("--auto", action="store_true", help="ohne Enter vor jeder Haltung")
    a.add_argument("--warten", type=float, default=3.0,
                   help="höchstens so viele Sekunden warten, bis der Arm ausgeschwungen ist (meist kürzer)")
    a.add_argument("--bilder", type=int, default=15, help="Messungen je Haltung")
    a.add_argument("--tempo", type=float, default=30.0, help="höchste Gelenkgeschwindigkeit in Grad/s")
    a.add_argument("--fokus", type=int, default=None)
    a.add_argument("--ausfuehrlich", action="store_true", help="jeden Befehl mit Antwort anzeigen")
    a.add_argument("--ohne-kopfsuche", action="store_true", help="Kopf nicht suchen, wenn der Marker fehlt")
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
    print("Livebild: http://<pi-adresse>:8080   Augen, die der Hand folgen: "
          "http://<pi-adresse>:8000/augen/?quelle=http://<pi-adresse>:8080/gesicht.json")
    print("Erwartete Grundpose in Cerebra (beide Arme):")
    for seite in SEITEN:
        print(f"  {seite}: " + ", ".join(f"{m} {w}" for m, w in SEITEN[seite]["grundpose"].items()))
    input("pib muss jetzt genau so stehen (in Cerebra prüfen!), Kopf gerade. Enter = weiter, Strg+C = Abbruch ")
    arm = Arm(args.host, args.einheit, {**grundpose, **KOPF}, args.tempo, ausfuehrlich=args.ausfuehrlich)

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

    try:
        print("Kopf gerade …")
        arm.fahren(KOPF)
        time.sleep(0.5)
        for abschnitt, posen in ablauf:
            print(f"\n=== {dict(rechts='Rechter Arm', links='Linker Arm', beide='Beide Hände zugleich')[abschnitt]}"
                  f" ({len(posen)} Haltungen) ===")
            seiten = list(SEITEN) if abschnitt == "beide" else [abschnitt]
            motoren = [mo for s in seiten for mo in SEITEN[s]["grundpose"]]
            for nr, p in enumerate(posen, 1):
                pose = {mo: p[mo] for mo in motoren}
                kopf_ziel = {k: p.get("kopf", KOPF)[k] for k in KOPF}
                print(f"\nHaltung {nr}/{len(posen)}: {pose}, Kopf {kopf_ziel}")
                if not args.auto:
                    wahl = input("  Enter = anfahren, s = überspringen, q = abbrechen: ").strip().lower()
                    if wahl == "q":
                        raise KeyboardInterrupt
                    if wahl == "s":
                        print("  übersprungen")
                        continue
                t_start = time.time()
                arm.fahren({**pose, **kopf_ziel})          # Arm(e) und Kopf gleichzeitig, sanft
                ruhe = ruhig_warten(kamera, SEITEN[seiten[0]]["marker_id"], args.warten)
                print(f"  gefahren in {time.time() - t_start:.1f} s" +
                      (f", ausgeschwungen nach {ruhe:.1f} s" if ruhe is not None else ""))
                gesehen = 0
                for seite in seiten:
                    mid = SEITEN[seite]["marker_id"]
                    m, bild = messen(kamera, args.bilder, marker_id=mid, max_bilder=40)
                    if m is None and abschnitt != "beide" and not args.ohne_kopfsuche and kopf_suchen(arm, kamera, mid):
                        m, bild = messen(kamera, args.bilder, marker_id=mid)
                    if m is None:
                        print(f"  Marker {seite} nicht gesehen")
                        continue
                    gesehen += 1
                    print(f"  Marker {seite} bei {np.round(np.array(m['tvec_mm']) / 10, 1)} cm, "
                          f"Streuung {m['streuung_mm']} mm")
                    speichern(seite, pose, m, zugleich=nr if abschnitt == "beide" else None)
                cv2.imwrite(os.path.join(ordner, f"{abschnitt}_{nr:02d}.jpg"), kamera.naechstes()[1])
                if abschnitt == "beide":
                    if gesehen == 2:
                        print("  beide Marker gleichzeitig im Bild ✓")
                    arm.fahren({**grundpose, **KOPF})      # Haltungen mit beiden Händen: jedes Mal über die Grundpose
            if abschnitt != "beide":
                print(f"  {dict(rechts='rechter', links='linker')[abschnitt].capitalize()} Arm zurück in die Grundpose")
                arm.fahren({**SEITEN[abschnitt]["grundpose"], **KOPF})
    except KeyboardInterrupt:
        print("\nAbgebrochen.")
    finally:
        print("Zurück in die Grundpose.")
        arm.fahren({**grundpose, **KOPF})
        time.sleep(1)
        kamera.aufnahme_beenden()
        arm.ros.terminate()
    print(f"\n{len(ergebnis['messungen'])} Markerlagen gemessen -> {ordner}/messung.json")


if __name__ == "__main__":
    main()
