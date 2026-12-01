"""
kollisionskoerper_erzeugen.py – ersetzt pibs Kollisionsformen durch einfache Quader.

isentos Modell nutzt als Kollisionsform die kompletten 3D-Netze (bis 60.000
Dreiecke). Das ist langsam und für Selbstkollision unzuverlässig. Dieses Skript
legt um jedes Bauteil einen Quader (achsparallel im Bauteil-Koordinatensystem)
und vergrößert ihn um einen Sicherheitsabstand.

Aufruf (im Repo-Ordner):
  python werkzeuge/kollisionskoerper_erzeugen.py               # Abstand 1 cm
  python werkzeuge/kollisionskoerper_erzeugen.py --abstand 0.015

Liest  protos/pib_original.proto  (unverändert von isento, nur Mesh-Pfade korrigiert)
Schreibt protos/pib.proto         (gleiches Aussehen, einfache Kollisionsquader)
Hand und Finger werden leicht verkleinert, damit sich Nachbarfinger nicht dauernd berühren.
"""

import argparse
import os
import re
import struct

import numpy as np

# Rumpf in Höhenscheiben (z im Bauteil-System, Meter): (unten, oben, Faktor für Zuschlag).
# Schulterband ohne Zuschlag, sonst berührt der Oberarm den Rumpf schon in Ruhe.
RUMPF_SCHEIBEN = {
    "urdf_body": [(-0.90, -0.50, 1.0, None), (-0.50, -0.17, 1.0, None), (-0.17, 0.04, 0.0, 0.135)],
}
# Letzter Wert: halbe Breite in x begrenzen (Schulterhalterungen gehören zum Arm-Spielraum)

# Eigene Zuschläge für einzelne Teile (Meter je Seite)
ZUSCHLAG = {"urdf_forearm": 0.003, "urdf_forearm_2": 0.003}

HIER = os.path.dirname(os.path.abspath(__file__))
PROTOS = os.path.join(HIER, "..", "protos")


def stl_eckpunkte(pfad):
    with open(pfad, "rb") as f:
        daten = f.read()
    if daten[:5] == b"solid" and b"facet" in daten[:400]:
        zahlen = re.findall(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", daten)
        return np.array(zahlen, dtype=float)
    anzahl = struct.unpack("<I", daten[80:84])[0]
    roh = np.frombuffer(daten, dtype=np.uint8, count=anzahl * 50, offset=84).reshape(anzahl, 50)
    punkte = roh[:, 12:48].copy().view("<f4").reshape(anzahl * 3, 3)
    return punkte.astype(float)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--abstand", type=float, default=0.01, help="Zuschlag je Seite in Metern")
    args = p.parse_args()

    quelle = os.path.join(PROTOS, "pib_original.proto")
    text = open(quelle, encoding="utf-8").read()

    netze = dict(re.findall(r'DEF (urdf_[\w-]+) Mesh \{\s*url "([^"]+)"', text))

    def drehmatrix(achse, winkel):
        a = np.asarray(achse, dtype=float)
        a = a / np.linalg.norm(a)
        k = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
        return np.eye(3) + np.sin(winkel) * k + (1 - np.cos(winkel)) * (k @ k)

    def quader(t, drehung, lo, hi, zuschlag):
        """Ein Quader als Pose: Webots erlaubt keine Pose in einer Pose, also verrechnen."""
        mitte = (lo + hi) / 2
        pos = t + drehmatrix(drehung[:3], drehung[3]) @ mitte
        groesse = np.maximum((hi - lo) + 2 * zuschlag, 0.002)
        return (f"Pose {{ translation {pos[0]:.6f} {pos[1]:.6f} {pos[2]:.6f} "
                f"rotation {drehung[0]:.6f} {drehung[1]:.6f} {drehung[2]:.6f} {drehung[3]:.6f} "
                f"children [ Box {{ size {groesse[0]:.6f} {groesse[1]:.6f} {groesse[2]:.6f} }} ] }}")

    def ersetze(treffer):
        t = np.array(treffer.group(1).split(), dtype=float)
        drehung = np.array((treffer.group(2) or "0 0 1 0").split(), dtype=float)
        name = treffer.group(3)
        punkte = stl_eckpunkte(os.path.join(PROTOS, netze[name]))
        if name in RUMPF_SCHEIBEN:
            # Der Rumpf ist oben breiter (Schultern) als unten: mehrere Quader übereinander
            teile = []
            for z_unten, z_oben, faktor, breite in RUMPF_SCHEIBEN[name]:
                s = punkte[(punkte[:, 2] >= z_unten) & (punkte[:, 2] < z_oben)]
                lo, hi = s.min(axis=0), s.max(axis=0)
                if breite is not None:
                    lo[0], hi[0] = max(lo[0], -breite), min(hi[0], breite)
                teile.append(quader(t, drehung, lo, hi, args.abstand * faktor))
            return f"boundingObject Group {{ children [ {' '.join(teile)} ] }}  # Kollisionsquader {name}"
        lo, hi = punkte.min(axis=0), punkte.max(axis=0)
        if "finger" in name or "thumb" in name:
            zuschlag = -0.003       # Finger etwas schlanker: Nachbarfinger berühren sich sonst
        elif "palm" in name:
            zuschlag = -0.002       # Handfläche ohne Zuschlag, sonst klemmt sie die Finger ein
        else:
            zuschlag = ZUSCHLAG.get(name, args.abstand)
        return f"boundingObject {quader(t, drehung, lo, hi, zuschlag)}  # Kollisionsquader {name}"

    muster = (r"boundingObject Transform \{\s*translation ([-\d.e ]+?)\s*(?:rotation ([-\d.e ]+?)\s*)?"
              r"children \[\s*USE (urdf_[\w-]+)\s*\]\s*\}")
    neu, anzahl = re.subn(muster, ersetze, text)
    if anzahl == 0:
        raise SystemExit("Keine Kollisionsformen gefunden.")
    neu = neu.replace("field  SFBool      selfCollision   FALSE", "field  SFBool      selfCollision   TRUE")
    neu = neu.replace("# This is a proto file for Webots for the pib",
                      "# This is a proto file for Webots for the pib\n"
                      "# Kollisionsformen: einfache Quader, erzeugt von werkzeuge/kollisionskoerper_erzeugen.py")
    with open(os.path.join(PROTOS, "pib.proto"), "w", encoding="utf-8") as f:
        f.write(neu)
    print(f"{anzahl} Kollisionsquader geschrieben, Sicherheitsabstand {args.abstand * 100:.1f} cm.")


if __name__ == "__main__":
    main()
