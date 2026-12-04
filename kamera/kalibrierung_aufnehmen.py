"""
kalibrierung_aufnehmen.py – fährt einen Arm (rechts oder links) durch die Kalibrier-Haltungen und
misst jedes Mal die Lage des Markers auf dem Handrücken (Marker-ID 0 rechts, 1 links).

Läuft auf dem Raspberry Pi (Kamera und rosbridge sind dort). Ablauf je Haltung:
  1. Haltung über /apply_joint_trajectory anfahren (wie Cerebra) – der Kopf dreht und neigt sich
     gleichzeitig zur Hand (Kopfstellung aus posen_<seite>.json, berechnet im Zwilling)
  2. warten, bis der Arm ruhig ist
  3. Marker in vielen Bildern messen, Mittelwert und Streuung speichern.
     Ist er nicht im Bild, probiert pib zuerst die Gegenrichtung beim Kopfdrehen (deren Vorzeichen
     ist noch nicht am echten pib geprüft und wird dabei festgestellt), dann sucht er weiter.
     Die tatsächliche Kopfstellung wird mitgespeichert.
Das Livebild läuft dabei wie bei marker_live.py unter http://pib.local:8080

Ergebnis: messung_<datum>_<seite>/messung.json (Cerebra-Winkel + Markerlage je Haltung) und je Haltung ein Bild.
Die Auswertung (Nullpunkte der Gelenke, Lage der Kamera) folgt am PC.

Vorher: isento-Kamera-Container stoppen (docker stop multirepo-ros-camera-1).
Aufruf:
  python kalibrierung_aufnehmen.py                 # rechter Arm, vor jeder Haltung Enter drücken
  python kalibrierung_aufnehmen.py --seite links   # linker Arm (Haltungen aus posen_links.json)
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
# letzten, in dieser Reihenfolge). Beide Richtungen, weil die Drehrichtung der Kopfmotoren im
# Modell noch nicht geprüft ist. Gefundene Kopfstellung bleibt für die nächste Haltung stehen.
KOPF_SUCHE = [(0, 15), (0, -15), (0, 30), (0, -30), (15, 15), (-15, 15), (15, -15), (-15, -15),
              (15, 0), (-15, 0), (0, 45), (0, -45), (15, 30), (-15, 30), (15, -30), (-15, -30)]
KOPF_GRENZE = 50
KOPF_NEIGEN = (-30, 40)        # nicht stärker nach unten: bei −40 passten die Messungen links schlecht zum Modell


class Arm:
    """Schickt Motorbefehle an pib – ein Motor pro Nachricht, wie der Viewer.

    Große Bewegungen werden in kleine Schritte zerlegt. So fahren alle Gelenke gleichzeitig
    los und kommen gleichzeitig an – der Arm nimmt den Weg, der im Zwilling auf Kollision
    geprüft wurde (sonst wäre ein schnelles Gelenk früher fertig als ein langsames)."""

    def __init__(self, host, einheit, start, schritte=20, ausfuehrlich=False):
        self.ros = roslibpy.Ros(host=host, port=9090)
        self.ros.run()
        self.dienst = roslibpy.Service(self.ros, "/apply_joint_trajectory", "datatypes/ApplyJointTrajectory")
        self.einheit = einheit
        self.jetzt = dict(start)
        self.schritte = schritte
        self.ausfuehrlich = ausfuehrlich

    def fahren(self, pose, dauer=3.0, schritte=None):
        schritte = schritte or self.schritte
        ziel = {**self.jetzt, **pose}
        for s in np.linspace(0, 1, schritte + 1)[1:]:
            zwischen = {m: self.jetzt.get(m, ziel[m]) * (1 - s) + ziel[m] * s
                        for m in ziel if self.jetzt.get(m) != ziel[m]}     # nur Motoren, die sich bewegen
            self.senden(zwischen)
            time.sleep(dauer / schritte)
        self.jetzt = ziel

    def senden(self, pose):
        for motor, grad in pose.items():
            wert = np.radians(grad) if self.einheit == "rad" else round(grad * 100)
            anfrage = roslibpy.ServiceRequest({"joint_trajectory": {
                "joint_names": [motor],
                "points": [{"positions": [float(wert)], "velocities": [], "accelerations": [], "effort": [],
                            "time_from_start": {"sec": 0, "nanosec": 1000000}}]}})
            t0 = time.time()
            antwort = self.dienst.call(anfrage, timeout=3)
            if self.ausfuehrlich:
                print(f"    {motor} = {wert:.3f}  ->  {dict(antwort)}  ({(time.time() - t0) * 1000:.0f} ms)")
            if antwort.get("successful") is False:
                print(f"  ! {motor} abgelehnt: {dict(antwort)}")


def messen(bilder, K, D, anzahl, marker_id=0, max_bilder=150):
    """Sammelt Markerlagen aus mehreren Bildern. Gibt Mittel, Streuung, Anzahl, letztes Bild."""
    for _ in range(5):                       # alte Bilder aus der Warteschlange verwerfen
        next(bilder)
    tvecs, rvecs, bild = [], [], None
    for _ in range(max_bilder):
        funde, bild = ml.marker_finden(next(bilder), K, D)
        ml.letztes_jpeg = cv2.imencode(".jpg", bild, [cv2.IMWRITE_JPEG_QUALITY, 75])[1].tobytes()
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


def kopf_suchen(arm, bilder, K, D, marker_id):
    """Bewegt den Kopf in kleinen Schritten, bis der Marker im Bild ist. Gibt True bei Erfolg."""
    start = {m: arm.jetzt[m] for m in KOPF}
    for dreh, neig in KOPF_SUCHE:
        ziel = {"turn_head_motor": float(np.clip(start["turn_head_motor"] + dreh, -KOPF_GRENZE, KOPF_GRENZE)),
                "tilt_forward_motor": float(np.clip(start["tilt_forward_motor"] + neig, *KOPF_NEIGEN))}
        arm.fahren(ziel, dauer=0.8, schritte=4)
        time.sleep(0.8)
        probe, _ = messen(bilder, K, D, anzahl=3, marker_id=marker_id, max_bilder=20)
        if probe is not None:
            print(f"  Marker gefunden mit Kopf {ziel}")
            return True
    arm.fahren(start, dauer=0.8, schritte=4)
    return False


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--seite", choices=SEITEN, default="rechts")
    a.add_argument("--posen", default=None, help="Haltungen aus kalibrierung/posen_erzeugen.py "
                                                  "(Standard: posen_<seite>.json neben diesem Skript)")
    a.add_argument("--host", default="localhost", help="rosbridge (auf dem Pi: localhost)")
    a.add_argument("--einheit", choices=["rad", "centi"], default="centi",
                   help="centi = Hundertstel Grad (pib-backend des Nutzers), rad = pib-backend ab Okt. 2026")
    a.add_argument("--auto", action="store_true", help="ohne Enter vor jeder Haltung")
    a.add_argument("--warten", type=float, default=3.0, help="Sekunden Ruhezeit nach dem Anfahren")
    a.add_argument("--bilder", type=int, default=30, help="Messungen je Haltung")
    a.add_argument("--fokus", type=int, default=None)
    a.add_argument("--schritte", type=int, default=20, help="Zwischenschritte je Bewegung (1 = direkt)")
    a.add_argument("--ausfuehrlich", action="store_true", help="jeden Befehl mit Antwort anzeigen")
    a.add_argument("--ohne-kopfsuche", action="store_true", help="Kopf bleibt gerade")
    args = a.parse_args()

    seite = SEITEN[args.seite]
    grundpose, marker_id = seite["grundpose"], seite["marker_id"]
    arm_motoren = list(grundpose)
    # Haltungen: neben diesem Skript (per scp kopiert) oder im Repo unter kalibrierung/ (git clone)
    kandidaten = [os.path.join(HIER, f"posen_{args.seite}.json"),
                  os.path.join(os.path.dirname(HIER), "kalibrierung", f"posen_{args.seite}.json")]
    pfad = args.posen or next((k for k in kandidaten if os.path.exists(k)), kandidaten[-1])
    print("Haltungen aus", pfad)
    datei = json.load(open(pfad, encoding="utf-8"))
    if datei.get("seite", "rechts") != args.seite:
        raise SystemExit(f"Die Haltungen sind für den Arm '{datei.get('seite', 'rechts')}', nicht '{args.seite}'.")
    posen = datei["posen"]
    bilder, K, D = ml.kamera_quelle(args.fokus)
    threading.Thread(target=ThreadingHTTPServer(("", 8080), ml.Ansicht).serve_forever, daemon=True).start()
    print("Livebild: http://pib.local:8080")
    print(f"Arm: {args.seite}, Marker-ID {marker_id}. Erwartete Grundpose in Cerebra:")
    print("  " + ", ".join(f"{m} {w}" for m, w in grundpose.items()))
    input("pib muss jetzt genau so stehen (in Cerebra prüfen!), Kopf gerade. Enter = weiter, Strg+C = Abbruch ")
    arm = Arm(args.host, args.einheit, {**grundpose, **KOPF}, args.schritte, args.ausfuehrlich)
    dreh_vz, dreh_geprueft = 1, False          # Drehrichtung des Kopfes: wird beim ersten Treffer festgestellt

    stempel = datetime.now().strftime("%Y%m%d_%H%M")
    ordner = os.path.join(HIER, f"messung_{stempel}_{args.seite}")
    os.makedirs(ordner, exist_ok=True)
    ergebnis = {"datum": stempel, "seite": args.seite, "marker_id": marker_id, "einheit": args.einheit, "kopf": KOPF,
                "K": K.tolist(), "D": D.tolist(), "marker_mm": ml.MARKER_MM, "messungen": []}

    try:
        print("Kopf gerade …")
        arm.fahren(KOPF, dauer=1.5)
        time.sleep(1)
        for nr, p in enumerate(posen, 1):
            pose = {m: p[m] for m in arm_motoren}
            kopf_plan = p.get("kopf", KOPF)
            kopf_ziel = {"turn_head_motor": dreh_vz * kopf_plan["turn_head_motor"],
                         "tilt_forward_motor": kopf_plan["tilt_forward_motor"]}
            print(f"\nHaltung {nr}/{len(posen)}: {pose}, Kopf {kopf_ziel}")
            if not args.auto:
                wahl = input("  Enter = anfahren, s = überspringen, q = abbrechen: ").strip().lower()
                if wahl == "q":
                    break
                if wahl == "s":
                    print("  übersprungen")
                    continue
            arm.fahren({**pose, **kopf_ziel})          # Arm und Kopf gleichzeitig
            time.sleep(args.warten)
            m, bild = messen(bilder, K, D, args.bilder, marker_id=marker_id, max_bilder=40)
            if m is not None and kopf_plan["turn_head_motor"] != 0:
                dreh_geprueft = True
            if m is None and not dreh_geprueft and kopf_plan["turn_head_motor"] != 0:
                # vielleicht dreht der Kopf andersherum als im Zwilling angenommen
                gegen = {**kopf_ziel, "turn_head_motor": -kopf_ziel["turn_head_motor"]}
                print(f"  Marker nicht im Bild – probiere Kopf andersherum: {gegen}")
                arm.fahren(gegen, dauer=1.5, schritte=6)
                time.sleep(1.0)
                m, bild = messen(bilder, K, D, args.bilder, marker_id=marker_id, max_bilder=40)
                if m is not None:
                    dreh_vz, dreh_geprueft = -dreh_vz, True
                    print("  -> Kopf dreht am echten pib andersherum; gilt ab jetzt für alle Haltungen")
            if m is None and not args.ohne_kopfsuche and kopf_suchen(arm, bilder, K, D, marker_id):
                m, bild = messen(bilder, K, D, args.bilder, marker_id=marker_id)
            cv2.imwrite(os.path.join(ordner, f"haltung_{nr:02d}.jpg"), bild)
            if m is None:
                print("  Marker nicht gesehen – Haltung wird übersprungen")
                continue
            print(f"  Marker bei {np.round(np.array(m['tvec_mm']) / 10, 1)} cm, Streuung {m['streuung_mm']} mm")
            kopf = {k: round(arm.jetzt[k], 1) for k in KOPF}
            ergebnis["kopf_dreh_vorzeichen"] = dreh_vz if dreh_geprueft else "ungeprüft"
            ergebnis["messungen"].append({"cerebra_grad": pose, "kopf_grad": kopf, **m})
            json.dump(ergebnis, open(os.path.join(ordner, "messung.json"), "w"), indent=1)
    except KeyboardInterrupt:
        print("\nAbgebrochen.")
    finally:
        print("Zurück in die Grundpose.")
        arm.fahren({**grundpose, **KOPF}, dauer=4.0)
        time.sleep(1)
        arm.ros.terminate()
    print(f"\n{len(ergebnis['messungen'])} Haltungen gemessen -> {ordner}/messung.json")


if __name__ == "__main__":
    main()
