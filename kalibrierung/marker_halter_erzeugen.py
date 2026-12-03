"""
marker_halter_erzeugen.py – druckfertiger Klemmhalter mit ArUco-Marker für pibs Handrücken (pib 4).

Der Halter liegt flach auf dem Handrücken und klemmt mit einem Bügel kurz unter
den Fingern um die Handfläche (Schnappverbindung). Damit er nicht Richtung
Handgelenk rutscht, reicht eine Zunge bis zu den beiden Schrauben am Handgelenk;
zwei flache Zapfen greifen in deren Senkungen (über den Schraubenköpfen ist ca.
1,5 mm Platz, die Zapfen sind 1,2 mm hoch).
Der Marker liegt bündig in der Oberfläche: Nur die ersten zwei Schichten sind
zweifarbig (schwarze Felder + weißer Rest), alles darüber ist weiß.
  - halter_<seite>_1_weiss.stl    : Platte, Zunge, Bügel (weiß)
  - halter_<seite>_2_schwarz.stl  : Markerfelder, 0–0,4 mm (schwarz)
  - halter_<seite>.3mf            : beide zusammen, Farben vorbelegt
  - passprobe_<seite>.stl         : 4 mm hoher Ring vom Bügel – erst damit die Passform testen

Drucken: Markerseite liegt auf dem Druckbett (so liegt die Datei bereits).
  WICHTIG: im Slicer nicht drehen/automatisch ausrichten. Steht die Platte hoch,
  wechselt die Farbe in jeder Schicht.
  Mehrfarbig (AMS/MMU): 3mf laden, Filamente zuweisen. Farbwechsel nur in den
  ersten zwei Schichten (Schichthöhe 0,2 mm), danach durchgehend weiß.
  Stützen sind nicht nötig: die Lippen des Bügels haben 45°-Fasen.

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
RELIEF = 0.4             # Dicke der schwarzen Markerfelder (2 Schichten à 0,2 mm)
BUEGEL_Z = (-38.0, -26.0)  # Höhe des Klemmbügels (zwischen Daumenwurzel und Fingern)
WAND = 1.8               # Wandstärke des Bügels
LIPPE = 2.0              # so weit greift der Bügel um die Innenkante
SPIEL = 0.3              # Luft zwischen Halter und Hand
FASE_START = 5.0         # so weit unterhalb der Handinnenseite beginnt die 45°-Fase der Lippe
ZAPFEN_HOEHE = 1.2       # Zapfen in den Schraubensenkungen am Handgelenk (Senkung 6 mm, ca. 1,5 mm frei)
ZUNGE_RAND = 6.0         # so weit reicht die Zunge seitlich über die Schraubenlöcher hinaus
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


def schraubenloecher(palm):
    """Mittelpunkte (x, z) der beiden Schraubensenkungen am Handgelenk (Handrücken)."""
    s = palm.section(plane_origin=[0, RUECKEN_Y + 1.0, 0], plane_normal=[0, 1, 0])
    flaeche, _ = s.to_2D(to_2D=np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]]))
    loecher = []
    for poly in flaeche.polygons_full:
        for ring in poly.interiors:
            loch = Polygon(ring)
            x, z = np.array(ring.coords).mean(0)
            if 20 < loch.area < 40 and z < -100:        # 6-mm-Senkung nahe am Handgelenk
                loecher.append((x, z))
    assert len(loecher) == 2, f"Schraubenlöcher nicht gefunden: {loecher}"
    return sorted(loecher)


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

    # Zunge bis zu den Schrauben am Handgelenk, mit zwei Zapfen in den Senkungen
    loecher = schraubenloecher(palm)
    xs = [x for x, _ in loecher]
    z_loch = loecher[0][1]
    weiss.append(kasten(min(xs) - ZUNGE_RAND, max(xs) + ZUNGE_RAND,
                        y_innen - PLATTE - RELIEF, y_innen, z_loch - ZUNGE_RAND, z_unten + 1))
    for x, z in loecher:
        zapfen = trimesh.creation.cylinder(radius=3.0, height=ZAPFEN_HOEHE + SPIEL, sections=48)
        zapfen.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0]))
        zapfen.apply_translation([x, y_innen + (ZAPFEN_HOEHE + SPIEL) / 2, z])
        weiss.append(zapfen)   # Durchmesser wird unten beim Abziehen der Hand auf 5,4 mm gekürzt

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
    # Unterseite 45° schräg: beim Drucken (Markerseite unten) hängt nichts in der Luft.
    tief = SPIEL + LIPPE + 4.0
    y_oben = y_vorne + WAND
    y_fase = y_vorne - FASE_START        # ab hier ragt die Lippe schräg nach innen
    lippe_l = prisma([(la, za), (la + tief, za), (lb + tief, zb), (lb, zb)], y_fase, y_oben)
    lippe_r = prisma([(ra - tief, za), (ra, za), (rb, zb), (rb - tief, zb)], y_fase, y_oben)
    # Ebene: Abstand zur Wand-Innenseite <= Höhe über y_fase (45°). Wand ist schräg (x hängt von z ab).
    for lippe, (a, b, vz) in ((lippe_l, (la, lb, 1)), (lippe_r, (ra, rb, -1))):
        steig = (b - a) / (zb - za)                      # x der Wand = a + steig*(z - za)
        normale = np.array([-vz, 1.0, vz * steig])       # behalten: vz*(x - wand) <= y - y_fase
        ursprung = np.array([a, y_fase, za])
        weiss.append(trimesh.intersections.slice_mesh_plane(lippe, normale, ursprung, cap=True))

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
                # 0,1 mm größer: Felder, die sich nur an einer Ecke berühren, überlappen
                # sauber (sonst entstehen unsaubere Ecken im Netz)
                u = 0.05
                schwarz.append(kasten(x0 + c * feld - u, x0 + (c + 1) * feld + u, y_aussen - RELIEF, y_aussen,
                                      z_top - (r + 1) * feld - u, z_top - r * feld + u))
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

    # In zwei Farben zerlegen: schwarze Felder (nur 0 … RELIEF), alles andere weiß
    b0, b1 = halter.bounds
    felder = trimesh.boolean.intersection([halter, schwarz], engine="manifold")
    koerper = trimesh.boolean.difference([halter, schwarz], engine="manifold")
    # Passprobe: 4 mm breiter Streifen aus der Mitte des Bügels (einfarbig)
    mitte_buegel = (BUEGEL_Z[1] - BUEGEL_Z[0]) / 2
    streifen = kasten(b0[0] - 1, b1[0] + 1, mitte_buegel - 2, mitte_buegel + 2, -1, b1[2] + 1)
    probe = trimesh.boolean.intersection([halter, streifen], engine="manifold")
    return (koerper, felder), probe


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--stls", required=True, help="Ordner mit den pib-4-STLs (pib-rocks/pib-stls)")
    p.add_argument("--ausgabe", default=os.path.join(HIER, "halter"))
    a = p.parse_args()
    os.makedirs(a.ausgabe, exist_ok=True)
    farben = {"1_weiss": [245, 245, 245, 255], "2_schwarz": [20, 20, 20, 255]}
    for seite in ("rechts", "links"):
        farbteile, probe = bauen(seite, a.stls)
        probe.export(os.path.join(a.ausgabe, f"passprobe_{seite}.stl"))
        teile = dict(zip(farben, farbteile))
        for name, m in teile.items():
            m.export(os.path.join(a.ausgabe, f"halter_{seite}_{name}.stl"))
            m.visual.face_colors = farben[name]
        trimesh.Scene(teile).export(os.path.join(a.ausgabe, f"halter_{seite}.3mf"))
        b = np.vstack([m.bounds for m in teile.values()])
        print(f"{seite}: {np.round(b.max(0) - b.min(0), 1)} mm, wasserdicht "
              f"{all(m.is_watertight for m in teile.values())}")


if __name__ == "__main__":
    main()
