"""
personen_folgen.py – OAK-D Lite: Personen erkennen und melden, wo der Kopf der nächsten Person ist.

Die Erkennung läuft komplett auf der Kamera (Myriad X): ein YOLOv6-nano-Netz (COCO, Klasse „person“)
findet Personen im Farbbild, die Stereokameras liefern die Entfernung dazu (SpatialDetectionNetwork).
Der Raspberry Pi bekommt nur noch die fertigen Kästen mit Entfernung.

Für die Augen (augen/index.html) gibt es den Kopf der nächsten Person als JSON:
  http://pib.local:8081/gesicht.json  ->  {"gesicht": {"u": -0.21, "v": 0.35, "abstand_m": 1.42}}
  u, v = Lage im Bild von -1 bis 1 (u nach rechts, v nach oben, aus Sicht der Kamera)
Außerdem:
  http://pib.local:8081/              Livebild mit Kästen (zum Einrichten)
  http://pib.local:8081/personen.json alle erkannten Personen

Welche Person? Die nächste – aber wer schon angeschaut wird, bleibt bevorzugt (sonst springen die
Augen hin und her, wenn zwei Personen etwa gleich weit weg stehen).

Den isento-Kamera-Container hält das Skript selbst an und startet ihn am Ende wieder; die Kamera kann
nur von einem Programm gleichzeitig benutzt werden. Beim ersten Start lädt depthai das Netz aus dem
Internet (Luxonis HubAI) und legt es im Zwischenspeicher ab.

Blick-Kalibrierung: Schauen die Augen über oder unter den Kopf, gleicht das eine Korrektur aus
(Höhe in Metern, abhängig vom Abstand: korrektur = a + b · abstand – eine Gerade, siehe unten).
  python personen_folgen.py --blick-kalibrieren
Im Terminal: in ca. 1 m vor pib stellen, ihm in die Augen schauen, mit Pfeil hoch/runter (oder w/s) den
Blick verschieben, bis er passt, Enter. Dasselbe in ca. 2,5 m, dann f = fertig. Gespeichert in
kamera/blick_kalibrierung.json und bei jedem Start geladen. Warum eine Gerade? Eine feste Höhe (a) kommt
daher, dass Kamera und Augen nicht auf gleicher Höhe sitzen; ein Anteil, der mit dem Abstand wächst (b),
entspricht einem Winkel – z. B. weil die Kamera etwas schräg im Kopf sitzt. Zwei Abstände trennen beides.

Kopf nachführen: mit --kopf dreht und neigt sich pibs Kopf zur Person (kopf_folgen.py, über rosbridge).

Aufruf:
  python personen_folgen.py              # mit Kamera
  python personen_folgen.py --kopf       # dazu den Kopf mitdrehen
  python personen_folgen.py --test       # ohne Kamera: eine künstliche Person läuft hin und her
Benötigt: depthai (v3), opencv-python-headless, numpy (wie marker_live.py)
"""
import argparse
import json
import math
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy as np

import kamera_container

MODELL = "luxonis/yolov6-nano:r2-coco-512x288"     # 16:9, wie es auch isento für pib verwendet
KOPF_ANTEIL = 0.1                                   # Kopf ≈ oberste 10 % des Personen-Kastens
BLEIBEN = 1.0                                       # Vorzug für die bisherige Person (in „Metern“)
HALTEN_S = 0.5                                      # so lange kurze Aussetzer überbrücken

TAN_V = 0.39                                        # wie in augen.js: halber senkrechter Bildwinkel (tan)
# Mona-Lisa-Effekt: Gemalte Augen auf einem flachen Bildschirm, die geradeaus schauen, wirken für JEDEN
# Betrachter so, als würden sie ihn ansehen – egal, wo er steht. Drehen sie sich wirklich zu ihm hin (z. B.
# 10° nach oben), sieht er sie 10° über sich hinwegschauen. Für die angeschaute Person bewegen sich die Augen
# deshalb nur zu einem kleinen Teil mit (Augen-Seite: Blickziel × BLICK_ANTEIL).
BLICK_ANTEIL = 0.25
KALIBRIER_DATEI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "blick_kalibrierung.json")

stand = {"personen": [], "gesicht": None, "zeit": 0.0}
letztes_jpeg = None
sperre = threading.Lock()


# ------------------------------------------------------------------ Blick-Kalibrierung
class BlickKorrektur:
    """Höhenkorrektur des Blickziels in Metern: a + b · abstand. Während der Kalibrierung gilt der Wert,
    den man gerade mit den Pfeiltasten einstellt (`live`)."""

    def __init__(self):
        self.a, self.b, self.punkte, self.live = 0.0, 0.0, [], None
        if os.path.exists(KALIBRIER_DATEI):
            d = json.load(open(KALIBRIER_DATEI))
            self.a, self.b, self.punkte = d["a_m"], d["b"], d.get("punkte", [])
            print(f"Blick-Korrektur geladen: {self.a:+.3f} m {self.b:+.3f}·Abstand")

    def hoehe(self, abstand):
        return self.live if self.live is not None else self.a + self.b * abstand

    def anwenden(self, g, anteil=None):
        """Kopfpunkt für die Augen: Richtung mit BLICK_ANTEIL abschwächen (Mona-Lisa-Effekt), dann v so
        verschieben, dass das Blickziel um hoehe() höher/tiefer liegt. betrachter = True sagt der Augen-Seite,
        dass sie keinen eigenen Höhenausgleich (Kamera über den Augen) mehr rechnen soll."""
        if not g:
            return g
        k = BLICK_ANTEIL if anteil is None else anteil
        d = g["abstand_m"] or 1.2                       # augen.js nimmt ohne Tiefe ebenfalls 1,2 m
        return {**g, "u": round(k * g["u"], 3), "v": round(k * g["v"] + self.hoehe(d) / (d * TAN_V), 3),
                "betrachter": True}

    def ausgleichen(self):
        """Gerade durch die gespeicherten Punkte (Methode der kleinsten Quadrate)."""
        d = np.array([p[0] for p in self.punkte]); k = np.array([p[1] for p in self.punkte])
        if len(self.punkte) >= 2 and np.ptp(d) > 0.4:
            self.b, self.a = (float(x) for x in np.polyfit(d, k, 1))
        else:                                           # ein Abstand: nur feste Höhe
            self.a, self.b = float(np.mean(k)), 0.0
        json.dump({"a_m": round(self.a, 4), "b": round(self.b, 4), "punkte": self.punkte,
                   "erklaerung": "Höhenkorrektur des Blickziels in m = a_m + b * Abstand in m"},
                  open(KALIBRIER_DATEI, "w"), indent=1)
        print(f"\nGespeichert: Korrektur = {self.a:+.3f} m {self.b:+.3f}·Abstand  ->  {KALIBRIER_DATEI}")


korrektur = None


def blick_anteil_setzen(wert):
    global BLICK_ANTEIL
    BLICK_ANTEIL = wert


def taste_lesen():
    """Eine Taste ohne Enter lesen (Pfeiltasten kommen als Escape-Folge)."""
    z = sys.stdin.read(1)
    if z == "\x1b":
        z += sys.stdin.read(2)
    return {"\x1b[A": "hoch", "\x1b[B": "runter", "w": "hoch", "s": "runter", "\n": "enter", "\r": "enter",
            "f": "fertig", "q": "fertig"}.get(z)


def blick_kalibrieren():
    import termios
    import tty
    alt = termios.tcgetattr(sys.stdin)
    korrektur.live = korrektur.hoehe(1.0)
    print("\n=== Blick-Kalibrierung ===\n"
          "Stell dich ca. 1 m vor pib und schau ihm in die Augen. Pfeil hoch/runter (w/s) verschiebt seinen\n"
          "Blick um 1 cm, Enter speichert den Punkt. Dann in ca. 2,5 m wiederholen. f = fertig.\n")
    try:
        tty.setcbreak(sys.stdin)
        while True:
            t = taste_lesen()
            with sperre:
                g = stand["gesicht"] if time.time() - stand["zeit"] < 1 else None
            if t in ("hoch", "runter"):
                korrektur.live += 0.01 if t == "hoch" else -0.01
                print(f"  Korrektur {korrektur.live * 100:+.0f} cm")
            elif t == "enter":
                if not g or not g["abstand_m"]:
                    print("  Keine Person mit Entfernung erkannt – näher an die Kamera?")
                    continue
                korrektur.punkte.append([g["abstand_m"], round(korrektur.live, 3)])
                print(f"  Punkt {len(korrektur.punkte)}: {g['abstand_m']:.2f} m -> {korrektur.live * 100:+.0f} cm")
            elif t == "fertig":
                if korrektur.punkte:
                    korrektur.ausgleichen()
                korrektur.live = None
                return
    finally:
        termios.tcsetattr(sys.stdin, termios.TCSADRAIN, alt)


def kopf_der_naechsten(personen, vorher):
    """Wählt die nächste Person, bevorzugt die bisher angeschaute. Gibt ihren Kopf zurück."""
    beste, wert_beste = None, 1e9
    for p in personen:
        abstand = p["abstand_m"] if p["abstand_m"] else 5.0
        wert = abstand
        if vorher:                                  # Abstand im Bild zur bisherigen Person
            wert += BLEIBEN * math.hypot(p["u"] - vorher["u"], p["v"] - vorher["v"]) - BLEIBEN * 0.3
        if wert < wert_beste:
            beste, wert_beste = p, wert
    return beste and {"u": beste["u"], "v": beste["v"], "abstand_m": beste["abstand_m"]}


def personen_aus(erkennungen, klassen):
    """Kästen (0..1) und Entfernung -> Kopfpunkt in u, v (-1..1)."""
    personen = []
    for d in erkennungen:
        if klassen and klassen[d.label] != "person":
            continue
        kopf_y = d.ymin + KOPF_ANTEIL * (d.ymax - d.ymin)
        z = d.spatialCoordinates.z / 1000.0          # mm -> m (0 = keine Tiefe gemessen)
        personen.append({
            "u": round((d.xmin + d.xmax) - 1.0, 3),
            "v": round(1.0 - 2.0 * kopf_y, 3),
            "abstand_m": round(z, 2) if z > 0.2 else None,
            "sicherheit": round(float(d.confidence), 2),
            "kasten": [round(float(v), 3) for v in (d.xmin, d.ymin, d.xmax, d.ymax)],
        })
    return personen


def melden(personen, bild=None):
    """Neuen Stand speichern; Livebild mit Kästen erzeugen."""
    global letztes_jpeg
    jetzt = time.time()
    with sperre:
        kopf = kopf_der_naechsten(personen, stand["gesicht"])
        if kopf or jetzt - stand["zeit"] > HALTEN_S:
            stand["gesicht"] = kopf
            stand["zeit"] = jetzt if kopf else stand["zeit"]
        stand["personen"] = personen
    if bild is not None:
        h, b = bild.shape[:2]
        for p in personen:
            x0, y0, x1, y1 = (np.array(p["kasten"]) * [b, h, b, h]).astype(int)
            ausgewaehlt = kopf and p["u"] == kopf["u"] and p["v"] == kopf["v"]
            farbe = (46, 16, 200) if ausgewaehlt else (180, 180, 180)    # Schul-Rot (BGR) / grau
            cv2.rectangle(bild, (x0, y0), (x1, y1), farbe, 2)
            kx, ky = int((p["u"] + 1) / 2 * b), int((1 - p["v"]) / 2 * h)
            cv2.circle(bild, (kx, ky), 6, farbe, -1)
            text = f'{p["abstand_m"]:.2f} m' if p["abstand_m"] else "? m"
            cv2.putText(bild, text, (x0 + 4, max(14, y0 - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, farbe, 1, cv2.LINE_AA)
        letztes_jpeg = cv2.imencode(".jpg", bild, [cv2.IMWRITE_JPEG_QUALITY, 70])[1].tobytes()


def mit_kamera():
    import depthai as dai
    with dai.Pipeline() as pipeline:
        farbe = pipeline.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_A)
        links = pipeline.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_B)
        rechts = pipeline.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_C)
        stereo = pipeline.create(dai.node.StereoDepth)
        links.requestOutput((640, 480)).link(stereo.left)        # OAK-D Lite: Monokameras 640×480
        rechts.requestOutput((640, 480)).link(stereo.right)
        stereo.setDepthAlign(dai.CameraBoardSocket.CAM_A)        # Tiefe passend zum Farbbild

        netz = pipeline.create(dai.node.SpatialDetectionNetwork).build(
            farbe, stereo, dai.NNModelDescription(MODELL), fps=15)
        netz.input.setBlocking(False)
        netz.setConfidenceThreshold(0.5)
        netz.setBoundingBoxScaleFactor(0.3)       # Tiefe nur aus der Kastenmitte (Körper, nicht Hintergrund)
        netz.setDepthLowerThreshold(300)
        netz.setDepthUpperThreshold(6000)
        klassen = netz.getClasses()

        q_erk = netz.out.createOutputQueue(maxSize=4, blocking=False)
        q_bild = netz.passthrough.createOutputQueue(maxSize=4, blocking=False)
        pipeline.start()
        print("Kamera läuft. Livebild: http://pib.local:8081  ·  Strg+C beendet")
        letzte_ausgabe = 0
        while pipeline.isRunning():
            erk = q_erk.get()
            bild = q_bild.tryGet()
            personen = personen_aus(erk.detections, klassen)
            melden(personen, bild.getCvFrame() if bild is not None else None)
            if time.time() - letzte_ausgabe > 1:
                letzte_ausgabe = time.time()
                g = stand["gesicht"]
                print(f"{len(personen)} Person(en)" + (f" – Kopf bei u={g['u']:+.2f} v={g['v']:+.2f}, "
                      f"{g['abstand_m'] or '?'} m" if g else ""))


def ohne_kamera():
    """Testbetrieb: eine Person geht langsam vor der Kamera hin und her."""
    print("Testbetrieb ohne Kamera. Livebild: http://localhost:8081  ·  Strg+C beendet")
    start = time.time()
    while True:
        t = time.time() - start
        bild = np.full((288, 512, 3), 235, np.uint8)
        cx, abstand = 0.5 + 0.35 * math.sin(t / 3), 1.5 + 0.7 * math.sin(t / 5)
        breite = 0.18 / abstand
        kasten = (cx - breite / 2, 0.25 / abstand, cx + breite / 2, min(1, 0.25 / abstand + 1.1 / abstand))
        sichtbar = (t % 20) < 16                  # alle 20 s für 4 s niemand da
        personen = [{"u": round(2 * cx - 1, 3), "v": round(1 - 2 * (kasten[1] + KOPF_ANTEIL * (kasten[3] - kasten[1])), 3),
                     "abstand_m": round(abstand, 2), "sicherheit": 0.9,
                     "kasten": [round(v, 3) for v in kasten]}] if sichtbar else []
        melden(personen, bild)
        time.sleep(1 / 15)


class Ansicht(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def senden(self, code, typ, daten):
        self.send_response(code)
        self.send_header("Content-Type", typ)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")    # die Augen-Seite kommt von Port 8000
        try:
            self.end_headers()
            self.wfile.write(daten)
        except (BrokenPipeError, ConnectionResetError):
            pass        # Augen-Seite hat nach 500 ms aufgegeben (z. B. beim Start, solange das Netz lädt)

    def do_GET(self):
        if self.path.startswith("/gesicht.json"):
            with sperre:
                self.senden(200, "application/json", json.dumps({"gesicht": korrektur.anwenden(stand["gesicht"])}).encode())
        elif self.path.startswith("/personen.json"):
            with sperre:
                self.senden(200, "application/json", json.dumps(stand).encode())
        elif self.path.startswith("/stream.mjpg"):
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=bild")
            self.end_headers()
            try:
                while True:
                    if letztes_jpeg:
                        self.wfile.write(b"--bild\r\nContent-Type: image/jpeg\r\n\r\n" + letztes_jpeg + b"\r\n")
                    time.sleep(1 / 15)
            except (BrokenPipeError, ConnectionResetError):
                pass
        else:
            seite = """<!doctype html><meta charset="utf-8"><title>pib – Personen</title>
<body style="margin:0;background:#06080b;color:#d6e2ee;font:14px monospace">
<p style="padding:8px 12px;margin:0;color:#ff3448">&gt; PERSONEN – rot = wird angeschaut, Punkt = Kopf</p>
<img src="/stream.mjpg" style="width:100%;max-width:1024px;display:block">
<pre id="j" style="padding:8px 12px"></pre>
<script>setInterval(async()=>{j.textContent=JSON.stringify(await (await fetch('/gesicht.json')).json())},300)</script>"""
            self.senden(200, "text/html; charset=utf-8", seite.encode())


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--test", action="store_true", help="ohne Kamera, künstliche Person")
    a.add_argument("--port", type=int, default=8081)
    a.add_argument("--kopf", action="store_true", help="pibs Kopf zur Person drehen (über rosbridge)")
    a.add_argument("--host", default="localhost", help="rosbridge für --kopf")
    a.add_argument("--blick-anteil", type=float, default=BLICK_ANTEIL,
                   help="wie weit die Augen der Person folgen (0 = immer geradeaus, 1 = voll; Mona-Lisa-Effekt)")
    a.add_argument("--blick-kalibrieren", action="store_true",
                   help="Höhe des Blicks im Terminal einstellen (zwei Abstände) und speichern")
    a.add_argument("--container", default=kamera_container.STANDARD,
                   help="isento-Kamera-Container, der vorübergehend angehalten wird (\"\" = nicht anfassen)")
    args = a.parse_args()
    if not args.test:
        kamera_container.kamera_freigeben(args.container)
    blick_anteil_setzen(args.blick_anteil)
    global korrektur
    korrektur = BlickKorrektur()
    threading.Thread(target=ThreadingHTTPServer(("", args.port), Ansicht).serve_forever, daemon=True).start()
    folger = None
    if args.kopf:
        from kopf_folgen import KopfFolger

        def ziel():
            with sperre:
                return stand["gesicht"] if time.time() - stand["zeit"] < 0.6 else None
        folger = KopfFolger(args.host)
        folger.starten(ziel)
        print("Kopf folgt der Person.")
    if args.blick_kalibrieren:
        threading.Thread(target=blick_kalibrieren, daemon=True).start()
    try:
        ohne_kamera() if args.test else mit_kamera()
    except KeyboardInterrupt:
        print("\nBeendet.")
    finally:
        if folger:
            folger.beenden()


if __name__ == "__main__":
    main()
