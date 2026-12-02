"""
marker_pdf_erzeugen.py – erzeugt eine druckfertige A4-Seite mit ArUco-Markern für pibs Handrücken.

  python kalibrierung/marker_pdf_erzeugen.py            # 40 mm, IDs 0 (rechts) und 1 (links)
  python kalibrierung/marker_pdf_erzeugen.py --mm 45

Wichtig beim Drucken: "Tatsächliche Größe" / 100 %, NICHT "An Seite anpassen".
Danach die Kontrolllinie (100 mm) und die Markerkante nachmessen.
"""
import argparse, os, tempfile
import cv2
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

WOERTERBUCH = cv2.aruco.DICT_4X4_50


def marker_png(marker_id, pfad):
    bild = cv2.aruco.generateImageMarker(cv2.aruco.getPredefinedDictionary(WOERTERBUCH), marker_id, 600)
    cv2.imwrite(pfad, bild)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--mm", type=float, default=40.0, help="Kantenlänge des schwarzen Quadrats")
    p.add_argument("--ausgabe", default=os.path.join(os.path.dirname(__file__), "aruco_marker_handruecken.pdf"))
    a = p.parse_args()
    k = a.mm * mm
    c = canvas.Canvas(a.ausgabe, pagesize=A4)
    b, h = A4
    c.setFont("Helvetica-Bold", 14)
    c.drawString(20 * mm, h - 20 * mm, "ArUco-Marker für pibs Handrücken (DICT_4X4_50)")
    c.setFont("Helvetica", 10)
    zeilen = [
        f"Kantenlänge des schwarzen Quadrats: {a.mm:.0f} mm. Drucken mit 100 % / tatsächlicher Größe.",
        "Nachmessen: Kontrolllinie unten muss genau 100 mm lang sein, sonst Druckeinstellung prüfen.",
        "Den weißen Rand rund um jeden Marker NICHT abschneiden (mind. 5 mm stehen lassen).",
        "Auf einen steifen, ebenen Träger kleben (Karton, Kunststoffplatte), matt, ohne Glanzfolie.",
        "ID 0 = rechte Hand, ID 1 = linke Hand. Ersatz-Marker: ID 2 und 3.",
    ]
    for i, z in enumerate(zeilen):
        c.drawString(20 * mm, h - (30 + 6 * i) * mm, z)
    tmp = tempfile.mkdtemp()
    positionen = [(30 * mm, h - 120 * mm), (120 * mm, h - 120 * mm),
                  (30 * mm, h - 200 * mm), (120 * mm, h - 200 * mm)]
    beschriftung = ["ID 0 – rechte Hand", "ID 1 – linke Hand", "ID 2 – Ersatz", "ID 3 – Ersatz"]
    for mid, (x, y) in enumerate(positionen):
        pfad = os.path.join(tmp, f"m{mid}.png"); marker_png(mid, pfad)
        rand = 8 * mm
        c.setStrokeColorRGB(0.7, 0.7, 0.7); c.setDash(2, 2)
        c.rect(x - rand, y - rand, k + 2 * rand, k + 2 * rand)     # Schnittlinie mit weißem Rand
        c.setDash()
        c.drawImage(pfad, x, y, width=k, height=k)
        c.setFillColorRGB(0, 0, 0); c.drawString(x - rand, y - rand - 5 * mm, beschriftung[mid])
    c.setLineWidth(1); c.line(20 * mm, 25 * mm, 120 * mm, 25 * mm)
    for xm in (20, 120):
        c.line(xm * mm, 22 * mm, xm * mm, 28 * mm)
    c.drawString(20 * mm, 17 * mm, "Kontrolllinie: genau 100 mm")
    c.save()
    print("geschrieben:", a.ausgabe)


if __name__ == "__main__":
    main()
