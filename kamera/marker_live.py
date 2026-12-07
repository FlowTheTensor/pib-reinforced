"""
marker_live.py – OAK-D Lite: ArUco-Marker auf pibs Handrücken erkennen und ihre Lage messen.

Läuft auf dem Raspberry Pi im pib (die Kamera hängt dort per USB). Das Livebild mit
eingezeichneten Markern gibt es im Browser:  http://pib.local:8080
Für die Augen auf pibs Bildschirm (sie schauen auf die Hand): http://pib.local:8080/gesicht.json
  - Marker-ID 0 = rechte Hand, 1 = linke Hand (40 mm Kantenlänge)
  - Achsen im Bild: rot = x, grün = y, blau = z (zeigt aus dem Marker heraus zur Kamera)
  - Lage relativ zur Kamera: x nach rechts, y nach unten, z nach vorn (Entfernung), in cm

Vorher den isento-Kamera-Container stoppen, sonst ist die Kamera belegt (siehe README.md).

Aufruf:
  python marker_live.py                 # Kamera
  python marker_live.py --test          # ohne Kamera: künstliches Testbild
  python marker_live.py --fokus 120     # feste Schärfe (0..255) statt Autofokus
Benötigt: depthai (v3), opencv-python-headless, numpy
"""
import argparse
import atexit
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
try:    # OpenCV-Warnungen ausblenden (z. B. „axes endpoints are out of frame“, wenn die Hand am Bildrand ist)
    cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)
except AttributeError:
    pass
import numpy as np

import kamera_container

MARKER_MM = 40.0                      # Kantenlänge des schwarzen Quadrats
HAENDE = {0: "rechte Hand", 1: "linke Hand"}
BREITE, HOEHE = 1280, 960             # 4:3 wie der Kamerasensor -> kein Beschnitt

woerterbuch = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
parameter = cv2.aruco.DetectorParameters()
parameter.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX   # Ecken genauer
detektor = cv2.aruco.ArucoDetector(woerterbuch, parameter)

# Eckpunkte des Markers in seinem eigenen Koordinatensystem (mm), Reihenfolge wie OpenCV
h = MARKER_MM / 2
MARKER_PUNKTE = np.array([[-h, h, 0], [h, h, 0], [h, -h, 0], [-h, -h, 0]], dtype=np.float32)


def marker_finden(bild, K, D):
    """Sucht Marker im Bild. Gibt Liste von Funden (ID, Lage) und das beschriftete Bild zurück."""
    grau = cv2.cvtColor(bild, cv2.COLOR_BGR2GRAY)
    ecken, ids, _ = detektor.detectMarkers(grau)
    funde = []
    if ids is not None:
        cv2.aruco.drawDetectedMarkers(bild, ecken, ids)
        for e, i in zip(ecken, ids.ravel()):
            ok, rvec, tvec = cv2.solvePnP(MARKER_PUNKTE, e.reshape(4, 2), K, D, flags=cv2.SOLVEPNP_IPPE_SQUARE)
            if not ok:
                continue
            cv2.drawFrameAxes(bild, K, D, rvec, tvec, MARKER_MM * 0.75)
            R, _ = cv2.Rodrigues(rvec)
            t_cm = tvec.ravel() / 10
            funde.append({
                "id": int(i), "hand": HAENDE.get(int(i), "?"),
                "pos_cm": [round(float(v), 1) for v in t_cm],
                "entfernung_cm": round(float(np.linalg.norm(t_cm)), 1),
                "normale": [round(float(v), 3) for v in R[:, 2]],     # Richtung aus dem Marker heraus
                "rvec": [float(v) for v in rvec.ravel()], "tvec_mm": [float(v) for v in tvec.ravel()],
            })
            if not blickziel["gesicht"] or blickziel["zeit"] < time.time() - 0.05 or int(i) == blickziel.get("id"):
                h, w = bild.shape[:2]                 # Bildmitte = 0, rechts/oben = +1 (wie bei personen_folgen)
                cx, cy = e.reshape(4, 2).mean(axis=0)
                blickziel.update(gesicht={"u": round(float(2 * cx / w - 1), 3), "v": round(float(1 - 2 * cy / h), 3),
                                          "abstand_m": round(float(np.linalg.norm(t_cm)) / 100, 3)},
                                 zeit=time.time(), id=int(i))
            x, y = e.reshape(4, 2)[0].astype(int)
            cv2.putText(bild, f"{HAENDE.get(int(i), i)}: {np.linalg.norm(t_cm):.1f} cm", (x, y - 12),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)
    return funde, bild


# ------------------------------------------------------------------ Bildquellen
def kamera_quelle(fokus):
    """OAK-D Lite über depthai v3. Liefert (Bilder-Generator, K, D)."""
    import depthai as dai
    pipeline = dai.Pipeline()
    cam = pipeline.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_A)
    ausgang = cam.requestOutput((BREITE, HOEHE), dai.ImgFrame.Type.BGR888i).createOutputQueue(maxSize=2, blocking=False)
    steuerung = cam.inputControl.createInputQueue()
    pipeline.start()
    kalib = pipeline.getDefaultDevice().readCalibration()
    K = np.array(kalib.getCameraIntrinsics(dai.CameraBoardSocket.CAM_A, BREITE, HOEHE))
    D = np.array(kalib.getDistortionCoefficients(dai.CameraBoardSocket.CAM_A))
    if fokus is not None:
        steuerung.send(dai.CameraControl().setManualFocus(fokus))

    global _pipeline
    _pipeline = pipeline
    atexit.register(kamera_beenden)   # läuft vor dem Neustart des Kamera-Containers (atexit: zuletzt angemeldet zuerst)

    def bilder():
        try:
            while pipeline.isRunning():
                yield ausgang.get().getCvFrame()
        except Exception:          # Pipeline beendet (kamera_beenden() oder Programmende): still aufhören
            return
    return bilder(), K, D


_pipeline = None


def kamera_beenden():
    """OAK-Pipeline sauber anhalten – BEVOR der isento-Kamera-Container wieder startet. Sonst greift der
    Container nach der Kamera, während sie hier noch offen ist: „MessageQueue was closed“ und
    „Device … has crashed“ am Ende der Kalibrierung (07.12.2026)."""
    global _pipeline
    if _pipeline is not None:
        try:
            _pipeline.stop()
        except Exception:
            pass
        _pipeline = None


def test_quelle():
    """Künstliches Bild: Marker 0 in 50 cm Entfernung, leicht gedreht – zum Ausprobieren ohne Kamera."""
    K = np.array([[1000.0, 0, BREITE / 2], [0, 1000.0, HOEHE / 2], [0, 0, 1]])
    D = np.zeros(5)
    marker = cv2.aruco.generateImageMarker(woerterbuch, 0, 240)
    marker = cv2.copyMakeBorder(marker, 40, 40, 40, 40, cv2.BORDER_CONSTANT, value=255)   # weißer Rand
    n = marker.shape[0]
    rand_mm = MARKER_MM * 40 / 240
    q = MARKER_MM / 2 + rand_mm
    quelle = np.float32([[0, 0], [n, 0], [n, n], [0, n]])

    def bilder():
        t0 = time.time()
        while True:
            w = 0.4 * np.sin(time.time() - t0)                         # Marker schwenkt hin und her
            # Marker schaut zur Kamera: 180° um x, dazu etwas gekippt und geschwenkt
            R = cv2.Rodrigues(np.array([0.3, w, 0.0]))[0] @ cv2.Rodrigues(np.array([np.pi, 0.0, 0.0]))[0]
            rvec = cv2.Rodrigues(R)[0]; tvec = np.array([30.0, -20.0, 500.0])
            ziel, _ = cv2.projectPoints(np.float32([[-q, q, 0], [q, q, 0], [q, -q, 0], [-q, -q, 0]]), rvec, tvec, K, D)
            M = cv2.getPerspectiveTransform(quelle, ziel.reshape(4, 2).astype(np.float32))
            bild = cv2.warpPerspective(cv2.cvtColor(marker, cv2.COLOR_GRAY2BGR), M, (BREITE, HOEHE), borderValue=(90, 90, 90))
            time.sleep(1 / 15)
            yield bild
    return bilder(), K, D


# ------------------------------------------------------------------ Browser-Ansicht
letztes_jpeg = b""
letzte_funde = []
blickziel = {"gesicht": None, "zeit": 0.0}     # für die Augen auf pibs Bildschirm (augen/?quelle=…/gesicht.json)
# Stimmung der Augen (augen/lider.js), z. B. von kalibrierung_aufnehmen.py gesetzt; None = Augen-Seite entscheidet
stimmung = {"name": None, "bis": 0.0}


def stimmung_setzen(name, sekunden=None):
    """Augen schauen `name` (erstaunt, skeptisch, angestrengt, …) – für `sekunden` oder bis zur nächsten Änderung."""
    stimmung.update(name=name, bis=time.time() + sekunden if sekunden else float("inf"))


not_halt = threading.Event()   # wird von /nothalt gesetzt; kalibrierung_aufnehmen.py hört darauf
not_halt_knopf = False         # True: Livebild zeigt einen roten Not-Halt-Knopf (nur wenn sich etwas bewegt)
KNOPF = """<button onclick="fetch('/nothalt',{method:'POST'}).then(()=>this.textContent='NOT-HALT AUSGELÖST')"
 style="position:fixed;top:12px;right:12px;padding:28px 36px;font:bold 26px system-ui;color:#fff;
 background:#c8102e;border:4px solid #fff;border-radius:50%;box-shadow:0 0 20px #000">NOT-HALT</button>"""
SEITE = """<!doctype html><html lang="de"><meta charset="utf-8"><title>pib Kamera</title>
<body style="margin:0;background:#111;color:#eee;font:14px system-ui">
<img src="/stream.mjpg" style="max-width:100%;display:block">
<!--KNOPF-->
<pre id="p" style="padding:8px"></pre>
<script>setInterval(async()=>{document.getElementById('p').textContent=
JSON.stringify(await (await fetch('/pose.json')).json(),null,1)},300)</script></body></html>"""


class Ansicht(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/stream.mjpg":
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=bild")
            self.end_headers()
            try:
                while True:
                    self.wfile.write(b"--bild\r\nContent-Type: image/jpeg\r\n\r\n" + letztes_jpeg + b"\r\n")
                    time.sleep(1 / 15)
            except (BrokenPipeError, ConnectionResetError):
                return
        if self.path.startswith("/gesicht.json"):        # Augen schauen auf die zuletzt gesehene Hand
            g = blickziel["gesicht"] if time.time() - blickziel["zeit"] < 2.0 else None
            st = stimmung["name"] if time.time() < stimmung["bis"] else None
            inhalt, typ = json.dumps({"gesicht": g, "stimmung": st}).encode(), "application/json"
        elif self.path.startswith("/pose.json"):
            inhalt, typ = json.dumps(letzte_funde).encode(), "application/json"
        else:
            seite = SEITE.replace("<!--KNOPF-->", KNOPF if not_halt_knopf else "")
            inhalt, typ = seite.encode(), "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", typ)
        self.send_header("Access-Control-Allow-Origin", "*")     # die Augen-Seite kommt von Port 8000
        self.end_headers()
        self.wfile.write(inhalt)


    def do_POST(self):
        if self.path.startswith("/nothalt") and not_halt_knopf:
            not_halt.set()
            print("\n!!! NOT-HALT über das Livebild ausgelöst")
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()


def main():
    global letztes_jpeg, letzte_funde
    a = argparse.ArgumentParser()
    a.add_argument("--test", action="store_true", help="ohne Kamera, künstliches Testbild")
    a.add_argument("--fokus", type=int, default=None, help="feste Schärfe 0..255 (Standard: Autofokus)")
    a.add_argument("--port", type=int, default=8080)
    a.add_argument("--container", default=kamera_container.STANDARD,
                   help="isento-Kamera-Container, der vorübergehend angehalten wird (\"\" = nicht anfassen)")
    args = a.parse_args()
    if not args.test:
        kamera_container.kamera_freigeben(args.container)

    try:
        bilder, K, D = test_quelle() if args.test else kamera_quelle(args.fokus)
    except RuntimeError as fehler:
        raise SystemExit(f"Kamera nicht erreichbar ({fehler}).\n"
                         "Läuft noch der isento-Kamera-Container? -> docker ps, dann docker stop <name>")
    print("Kameramatrix K:\n", np.round(K, 1), "\nVerzeichnung D:", np.round(D, 4))
    threading.Thread(target=ThreadingHTTPServer(("", args.port), Ansicht).serve_forever, daemon=True).start()
    print(f"Livebild: http://<pi-adresse>:{args.port}   (Strg+C beendet)")

    letzte_ausgabe = 0
    for bild in bilder:
        letzte_funde, bild = marker_finden(bild, K, D)
        letztes_jpeg = cv2.imencode(".jpg", bild, [cv2.IMWRITE_JPEG_QUALITY, 75])[1].tobytes()
        if time.time() - letzte_ausgabe > 0.5:
            letzte_ausgabe = time.time()
            for f in letzte_funde:
                print(f"{f['hand']:12s} x {f['pos_cm'][0]:6.1f}  y {f['pos_cm'][1]:6.1f}  z {f['pos_cm'][2]:6.1f} cm"
                      f"   Entfernung {f['entfernung_cm']:.1f} cm")


if __name__ == "__main__":
    main()
