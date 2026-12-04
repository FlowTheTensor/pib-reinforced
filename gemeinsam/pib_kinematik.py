"""
pib_kinematik.py – Vorwärtskinematik des Zwillings ohne Webots.

Liest viewer/modell/pib4.json (aus protos/pib_original.proto erzeugt) und berechnet für
gegebene Gelenkwinkel, wo jedes Bauteil von pib sitzt.

Koordinaten wie im Zwilling: Meter, x = pibs linke Seite, vorne = −y, z = oben.

Beispiel:
    from gemeinsam.pib_kinematik import Kinematik
    from gemeinsam.pib_gelenke import cerebra_zu_zwilling
    k = Kinematik()
    lagen = k.lagen(cerebra_zu_zwilling({"elbow_right": 30}))
    print(lagen["urdf_palm_right"][:3, 3])      # Position der rechten Handfläche
"""
import json
import os

import numpy as np

HIER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # Repo-Hauptordner


def drehung(achse, winkel):
    """Drehmatrix um eine Achse (Rodrigues)."""
    a = np.asarray(achse, float)
    a = a / np.linalg.norm(a)
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + np.sin(winkel) * K + (1 - np.cos(winkel)) * K @ K


def transform(pos, rot):
    T = np.eye(4)
    T[:3, :3] = drehung(rot[:3], rot[3]) if np.linalg.norm(rot[:3]) > 0 else np.eye(3)
    T[:3, 3] = pos
    return T


class Kinematik:
    def __init__(self, modell=os.path.join(HIER, "viewer", "modell", "pib4.json")):
        d = json.load(open(modell, encoding="utf-8"))
        self.baum = d["baum"]
        self.grenzen = d["gelenke"]

    def lagen(self, winkel=None, grenzen_beachten=True):
        """winkel: {Gelenkname im Zwilling: Radiant}. Gibt {Bauteilname: 4x4-Matrix} zurück."""
        winkel = winkel or {}
        aus = {}

        def lauf(t, W):
            if t["art"] == "koerper":
                W = W @ transform(t["pos"], t["rot"])
                if "name" in t:
                    aus[t["name"]] = W
                for k in t["kinder"]:
                    lauf(k, W)
            elif t["art"] == "gelenk":
                q = winkel.get(t["name"], 0.0)
                if grenzen_beachten:
                    q = min(t["max"], max(t["min"], q))
                G = np.eye(4)
                G[:3, :3] = drehung(t["achse"], q)
                anker = np.array(t["anker"])
                G[:3, 3] = anker - G[:3, :3] @ anker            # Drehung um den Ankerpunkt
                lauf(t["ende"], W @ G)

        lauf(self.baum, np.eye(4))
        return aus

    def kette(self, ziel):
        """Schnelle Kinematik nur bis zu einem Bauteil. Gibt eine Funktion winkel -> 4x4 zurück."""
        def suche(t, weg):
            if t["art"] == "koerper":
                weg = weg + [("T", transform(t["pos"], t["rot"]))]
                if t.get("name") == ziel:
                    return weg
                for k in t["kinder"]:
                    r = suche(k, weg)
                    if r:
                        return r
            elif t["art"] == "gelenk":
                return suche(t["ende"], weg + [("G", t["name"], np.array(t["achse"]), np.array(t["anker"]),
                                                t["min"], t["max"])])
            return None
        schritte = suche(self.baum, [])
        if schritte is None:
            raise KeyError(ziel)

        def rechnen(winkel=None, grenzen_beachten=True):
            winkel = winkel or {}
            W = np.eye(4)
            for s in schritte:
                if s[0] == "T":
                    W = W @ s[1]
                else:
                    _, name, achse, anker, lo, hi = s
                    q = winkel.get(name, 0.0)
                    if grenzen_beachten:
                        q = min(hi, max(lo, q))
                    G = np.eye(4)
                    G[:3, :3] = drehung(achse, q)
                    G[:3, 3] = anker - G[:3, :3] @ anker
                    W = W @ G
            return W
        return rechnen
