"""
marker_halter_erzeugen.py – druckfertiger Klemmhalter mit ArUco-Marker für pibs Handrücken (pib 4).

Der Halter liegt flach auf dem Handrücken und klemmt mit einem Bügel kurz unter
den Fingern um die Handfläche (Schnappverbindung). Der Marker ist eingedruckt:
die weißen Flächen liegen außen, die schwarzen Felder sind 0,6 mm vertieft.
  - halter_<seite>_1_weiss_vorne.stl    : 0–0,6 mm, weiß (mit Löchern für die Felder)
  - halter_<seite>_2_schwarz.stl        : 0,6–1,4 mm, schwarz
  - halter_<seite>_3_weiss_koerper.stl  : ab 1,4 mm, weiß (Platte und Bügel)
  - halter_<seite>.3mf                  : alle drei zusammen, Farben vorbelegt
  - passprobe_<seite>.stl               : 4 mm hoher Ring vom Bügel – erst damit die Passform testen

Drucken: Markerseite liegt auf dem Druckbett (so liegt die Datei bereits).
  Ein Extruder: weiß starten, Farbwechsel auf Schwarz bei 0,6 mm,
                zurück auf Weiß bei 1,4 mm (Schichthöhe 0,2 mm).
  Mehrfarbig (AMS/MMU): 3mf laden, Filamente zuweisen.

Aufruf (im Repo-Ordner):
  python kalibrierung/marker_halter_erzeugen.py --stls <Pfad zu pib-stls>
Benötigt: trimesh, manifold3d, shapely, opencv-python
"""
import argparse
import os

import cv2
import numpy as np
import trimesh
from trimesh.creation import box
from shapely.geometry import Polygon

HIER = os.path.dirname(os.path.abspath(__file__))

# ---- Maße in mm, im Koordinatensystem der Handflächen-STL von isento ----
RUECKEN_Y = -14.0        # Handrücken (flach)
VORNE_Y = 12.8           # Innenseite der Handfläche
MARKER = 40.0            # Kantenlänge des schwarzen Quadrats
RAND = 5.0               # weißer Rand rund um den Marker
PLATTE = 2.4             # Dicke der weißen Platte
RELIEF = 0.6             # Tiefe der schwarzen Markerfelder (weiße Deckschicht)
SCHWARZ = 1.4            # bis zu dieser Höhe wird schwarz gedruckt
BUEGEL_Z = (-38.0, -26.0)  # Höhe des Klemmbügels (zwischen Daumenwurzel und Fingern)
WAND = 1.8               # Wandstärke des Bügels
LIPPE = 2.0              # so weit greift der Bügel um die Innenkante
SPIEL = 0.3              # Luft zwischen Halter und Hand
ID = {"rechts": 0, "links": 1}
PALM = {"rechts": "D-Hand&Finger/D02-Palm_right.stl", "links": "D-Hand&Finger/D01-Palm_left.stl"}
DAUMEN = {"rechts": "D-Hand&Finger/D13-R-Thumb_rotator_right.stl", "links": "D-Hand&Finger/D13-Thumb_rotator.stl"}


def kasten(x0, x1, y0, y1, z0, z1):
    b = box(extents=[x1 - x0, y1 - y0, z1 - z0])
    b.apply_translation([(x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2])
    return b


def kante(palm, z):
    """Linke und rechte Außenkante der Handfläche auf Höhe z."""
    s = palm.section(plane_origin=[0, 0, z], plane_normal=[0, 0, 1])
    return s.vertices[:, 0].min(), s.vertices[:, 0].max()


def bauen(seite, stls, druckausrichtung=True):
    palm = trimesh.load(os.path.join(stls, PALM[seite]))
    daumen = trimesh.load(os.path.join(stls, DAUMEN[seite]))

    # Markerplatte mittig auf der breiten Fläche des Handrückens
    lo, hi = kante(palm, -75.0)
    mitte_x = (lo + hi) / 2
    seite_platte = MARKER + 2 * RAND
    z_oben = BUEGEL_Z[1]                     # Platte endet oben am Bügel
    z_unten = z_oben - seite_platte
    y_innen = RUECKEN_Y - SPIEL
    weiss = [kasten(mitte_x - seite_platte / 2, mitte_x + seite_platte / 2,
                    y_innen - PLATTE - RELIEF, y_innen, z_unten, z_oben)]

    # Klemmbügel: Rückenteil, zwei Seitenwände, zwei Lippen um die Innenkante.
    # Die Handfläche wird nach oben breiter – Wände und Lippen folgen der Kante schräg.
    za, zb = BUEGEL_Z
    links_a, rechts_a = kante(palm, za)
    links_b, rechts_b = kante(palm, zb)
    y_vorne = VORNE_Y + SPIEL
    y_hinten = y_innen - PLATTE - RELIEF

    def prisma(punkte_xz, y0, y1):
        """Vieleck in der x-z-Ebene, entlang y von y0 bis y1 ausgedehnt."""
        m = trimesh.creation.extrude_polygon(Polygon(punkte_xz), y1 - y0)
        T = np.eye(4)
        T[:3, :3] = [[1, 0, 0], [0, 0, 1], [0, 1, 0]]   # (X, Y, h) -> (x=X, y=h, z=Y)
        m.apply_transform(T)
        m.apply_translation([0, y0, 0])
        return m

    la, lb = links_a - SPIEL, links_b - SPIEL      # Innenseite linke Wand
    ra, rb = rechts_a + SPIEL, rechts_b + SPIEL    # Innenseite rechte Wand
    weiss.append(prisma([(la - WAND, za), (ra + WAND, za), (rb + WAND, zb), (lb - WAND, zb)],
                        y_hinten, y_innen))
    weiss.append(prisma([(la - WAND, za), (la, za), (lb, zb), (lb - WAND, zb)], y_hinten, y_vorne + WAND))
    weiss.append(prisma([(ra, za), (ra + WAND, za), (rb + WAND, zb), (rb, zb)], y_hinten, y_vorne + WAND))
    # Lippen als Klötze vor der Innenseite; die Hand wird danach herausgeschnitten,
    # so schmiegen sich die Lippen an die abgerundete Kante (Schnappverbindung).
    tief = SPIEL + LIPPE + 4.0
    weiss.append(prisma([(la, za), (la + tief, za), (lb + tief, zb), (lb, zb)], -10.0, y_vorne + WAND))
    weiss.append(prisma([(ra - tief, za), (ra, za), (rb, zb), (rb - tief, zb)], -10.0, y_vorne + WAND))

    halter = trimesh.boolean.union(weiss, engine="manifold")
    # Was die Hand oder den Daumen berührt, wird weggeschnitten (mit Spiel)
    for teil in (palm, daumen):
        # Spiel: Teil in alle Richtungen um SPIEL verschoben abziehen
        for d in np.vstack([np.eye(3), -np.eye(3), np.zeros((1, 3))]):
            verschoben = teil.copy()
            verschoben.apply_translation(d * SPIEL)
            halter = trimesh.boolean.difference([halter, verschoben], engine="manifold")

    # Marker: 6x6 Felder (4x4 Daten + schwarzer Rahmen), von außen lesbar
    woerterbuch = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    bild = cv2.aruco.generateImageMarker(woerterbuch, ID[seite], 6)   # 6x6 Pixel
    feld = MARKER / 6
    x0 = mitte_x - MARKER / 2
    z_top = (z_oben + z_unten) / 2 + MARKER / 2
    y_aussen = y_innen - PLATTE
    schwarz = []
    for r in range(6):
        for c in range(6):
            if bild[r, c] == 0:
                # Blick von außen (+y-Richtung): rechts = +x, oben = +z
                schwarz.append(kasten(x0 + c * feld, x0 + (c + 1) * feld, y_aussen - RELIEF, y_aussen,
                                      z_top - (r + 1) * feld, z_top - r * feld))
    schwarz = trimesh.boolean.union(schwarz, engine="manifold")

    if not druckausrichtung:
        return halter, schwarz, palm, daumen
    # Druckausrichtung: Markerseite aufs Bett (Außenseite -y wird z = 0)
    T = np.eye(4)
    T[:3, :3] = [[1, 0, 0], [0, 0, -1], [0, 1, 0]]   # Drehung: y wird z (Außenseite unten)
    for m in (halter, schwarz):
        m.apply_transform(T)
    verschiebung = -halter.bounds[0]
    for m in (halter, schwarz):
        m.apply_translation(verschiebung)

    # In drei Farbschichten zerlegen:
    #   0 … RELIEF        weiß, mit Löchern an den schwarzen Markerfeldern
    #   RELIEF … SCHWARZ  schwarz (schaut durch die Löcher = schwarze Felder)
    #   darüber           weiß (Platte und Bügel)
    b0, b1 = halter.bounds

    def schicht(z0, z1):
        return kasten(b0[0] - 1, b1[0] + 1, b0[1] - 1, b1[1] + 1, z0, z1)

    vorne = trimesh.boolean.intersection([halter, schicht(-1, RELIEF)], engine="manifold")
    vorne = trimesh.boolean.difference([vorne, schwarz], engine="manifold")
    mitte = trimesh.boolean.intersection([halter, schicht(RELIEF, SCHWARZ)], engine="manifold")
    rest = trimesh.boolean.intersection([halter, schicht(SCHWARZ, b1[2] + 1)], engine="manifold")
    return vorne, mitte, rest


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--stls", required=True, help="Ordner mit den pib-4-STLs (pib-rocks/pib-stls)")
    p.add_argument("--ausgabe", default=os.path.join(HIER, "halter"))
    a = p.parse_args()
    os.makedirs(a.ausgabe, exist_ok=True)
    farben = {"1_weiss_vorne": [245, 245, 245, 255], "2_schwarz": [20, 20, 20, 255],
              "3_weiss_koerper": [245, 245, 245, 255]}
    for seite in ("rechts", "links"):
        teile = dict(zip(farben, bauen(seite, a.stls)))
        for name, m in teile.items():
            m.export(os.path.join(a.ausgabe, f"halter_{seite}_{name}.stl"))
            m.visual.face_colors = farben[name]
        trimesh.Scene(teile).export(os.path.join(a.ausgabe, f"halter_{seite}.3mf"))
        b = np.vstack([m.bounds for m in teile.values()])
        print(f"{seite}: {np.round(b.max(0) - b.min(0), 1)} mm, wasserdicht "
              f"{all(m.is_watertight for m in teile.values())}")


if __name__ == "__main__":
    main()
