"""
modell_erzeugen.py – baut das 3D-Modell für den Viewer aus dem Webots-Zwilling.

Liest protos/pib_original.proto (isentos Zwilling, passt laut Abgleich zum echten
pib 4) und schreibt:
  viewer/modell/pib4.json        Baum aus Körpern, Gelenken und 3D-Teilen (STL)
  viewer/modell/zuordnung.json   Cerebra-Motor -> Gelenke im Modell, mit Vorzeichen

Die STL-Dateien selbst bleiben in protos/resources/ (der Viewer lädt sie von dort).

Aufruf im Repo-Ordner:
  python viewer/modell_erzeugen.py
"""
import json
import math
import os
import re
import sys

HIER = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HIER)
sys.path.insert(0, REPO)
from gemeinsam.pib_gelenke import GRUNDPOSE, KOPF, LINKER_ARM, RECHTER_ARM  # noqa: E402  (Vorzeichen, rechts geprüft)

PROTO = os.path.join(REPO, "protos", "pib_original.proto")


# ---------------------------------------------------------------- Proto lesen
def woerter(text):
    """Zerlegt den Proto-Text in Wörter, Zeichenketten und Klammern."""
    text = re.sub(r"#[^\n]*", "", text)                  # Kommentare weg
    return re.findall(r'"[^"]*"|[{}\[\]]|[^\s{}\[\]"]+', text)


DEFS = {}                                                  # DEF-Name -> Knoten (für USE)


def aufloesen(k):
    return DEFS.get(k["name"], k) if isinstance(k, dict) and k.get("typ") == "USE" else k


def knoten_lesen(w, i):
    """Liest 'Typ { feld wert ... }' ab Position i. Gibt (knoten, neue Position)."""
    defname = None
    if w[i] == "DEF":
        defname, i = w[i + 1], i + 2
    if w[i] == "USE":
        return {"typ": "USE", "name": w[i + 1]}, i + 2
    typ = w[i]
    assert w[i + 1] == "{", f"erwartet '{{' nach {typ}"
    i += 2
    felder = {}
    while w[i] != "}":
        name = w[i]
        i += 1
        felder[name], i = wert_lesen(w, i)
    knoten = {"typ": typ, "def": defname, "felder": felder}
    if defname:
        DEFS[defname] = knoten
    return knoten, i + 1


def wert_lesen(w, i):
    if w[i] == "IS":                                      # Feld kommt aus dem PROTO-Kopf
        return None, i + 2
    if w[i] == "[":                                       # Liste aus Knoten oder Werten
        i += 1
        liste = []
        while w[i] != "]":
            if w[i] in ("DEF", "USE") or (i + 1 < len(w) and w[i + 1] == "{"):
                k, i = knoten_lesen(w, i)
                liste.append(k)
            else:
                liste.append(w[i].strip('"'))
                i += 1
        return liste, i + 1
    if w[i] in ("DEF", "USE") or (i + 1 < len(w) and w[i + 1] == "{"):
        return knoten_lesen(w, i)
    werte = []                                            # Zahlen/Wörter bis zum nächsten Feldnamen
    while True:
        werte.append(w[i].strip('"'))
        i += 1
        if w[i] in ("}", "]") or not re.fullmatch(r"[-+0-9.eE]+", w[i]) or not re.fullmatch(r"[-+0-9.eE]+", werte[0]):
            break
    return (werte if len(werte) > 1 else werte[0]), i


def zahlen(v, n, standard):
    if v is None:
        return standard
    v = v if isinstance(v, list) else [v]
    return [float(x) for x in v[:n]]


# ---------------------------------------------------------------- Baum bauen
def umwandeln(k):
    """Webots-Knoten -> schlanker JSON-Baum für three.js."""
    k = aufloesen(k)
    f = k.get("felder", {})
    typ = k["typ"]
    if typ in ("Solid", "Transform", "Robot"):
        teil = {"art": "koerper",
                "pos": zahlen(f.get("translation"), 3, [0, 0, 0]),
                "rot": zahlen(f.get("rotation"), 4, [0, 0, 1, 0]),
                "kinder": []}
        if "name" in f and typ == "Solid":
            teil["name"] = f["name"]
        for kind in f.get("children", []):
            u = umwandeln(kind)
            if u:
                teil["kinder"].append(u)
        return teil
    if typ == "Shape":
        geo = aufloesen(f.get("geometry", {}))
        if geo.get("typ") != "Mesh":
            return None
        farbe = [0.9, 0.9, 0.9]
        app = aufloesen(f.get("appearance", {}))
        if app.get("typ") == "PBRAppearance":
            farbe = zahlen(app["felder"].get("baseColor"), 3, farbe)
        url = geo["felder"]["url"]
        url = url[0] if isinstance(url, list) else url
        return {"art": "teil", "stl": os.path.basename(url), "farbe": farbe}
    if typ == "HingeJoint":
        p = f["jointParameters"]["felder"]
        motor = next(d for d in f["device"] if d["typ"] == "RotationalMotor")["felder"]
        return {"art": "gelenk",
                "name": motor["name"],
                "achse": zahlen(p.get("axis"), 3, [1, 0, 0]),
                "anker": zahlen(p.get("anchor"), 3, [0, 0, 0]),
                "min": float(motor.get("minPosition", 0)),
                "max": float(motor.get("maxPosition", 0)),
                "ende": umwandeln(f["endPoint"])}
    return None                                           # Physik, Sensoren, Kollision usw.


def gelenke_sammeln(t, aus):
    if t["art"] == "gelenk":
        aus[t["name"]] = (t["min"], t["max"])
        gelenke_sammeln(t["ende"], aus)
    for k in t.get("kinder", []):
        gelenke_sammeln(k, aus)
    return aus


# ---------------------------------------------------------------- Zuordnung Cerebra
# Cerebra-Motor -> Gelenke im Zwilling (wie pib-backend pibsim_webots/pib_driver.py)
MOTOREN = {
    "turn_head_motor": ["head_horizontal"], "tilt_forward_motor": ["head_vertical"],
    "shoulder_vertical_right": ["shoulder_vertical_right"],
    "shoulder_horizontal_right": ["shoulder_horizontal_right"],
    "upper_arm_right_rotation": ["upper_arm_right"], "elbow_right": ["elbow_right"],
    "lower_arm_right_rotation": ["forearm_right"], "wrist_right": ["wrist_right"],
    "shoulder_vertical_left": ["shoulder_vertical_left"],
    "shoulder_horizontal_left": ["shoulder_horizontal_left"],
    "upper_arm_left_rotation": ["upper_arm_left"], "elbow_left": ["elbow_left"],
    "lower_arm_left_rotation": ["forearm_left"], "wrist_left": ["wrist_left"],
}
for s in ("right", "left"):
    MOTOREN[f"thumb_{s}_opposition"] = [f"thumb_{s}_opposition"]
    for finger in ("thumb", "index", "middle", "ring", "pinky"):
        MOTOREN[f"{finger}_{s}_stretch"] = [f"{finger}_{s}_proximal", f"{finger}_{s}_distal"]

GRUPPEN = [("Kopf", ["turn_head_motor", "tilt_forward_motor"]),
           ("Rechter Arm", ["shoulder_vertical_right", "shoulder_horizontal_right", "upper_arm_right_rotation",
                            "elbow_right", "lower_arm_right_rotation", "wrist_right"]),
           ("Rechte Hand", [m for m in MOTOREN if m.endswith("_right_stretch") or m == "thumb_right_opposition"]),
           ("Linker Arm", ["shoulder_vertical_left", "shoulder_horizontal_left", "upper_arm_left_rotation",
                           "elbow_left", "lower_arm_left_rotation", "wrist_left"]),
           ("Linke Hand", [m for m in MOTOREN if m.endswith("_left_stretch") or m == "thumb_left_opposition"])]


def zuordnung(gelenke):
    motoren = {}
    for motor, namen in MOTOREN.items():
        finger = motor.endswith("_stretch") or motor.endswith("_opposition")
        geprueft = motor in RECHTER_ARM or motor in LINKER_ARM or motor in KOPF
        vz = (RECHTER_ARM.get(motor) or LINKER_ARM.get(motor) or KOPF.get(motor) or (None, 1))[1]
        motoren[motor] = {
            "gelenke": [n for n in namen if n in gelenke],
            # Zwilling-Winkel = vorzeichen * Cerebra + versatz (Grad); Finger: −90 offen … +90 zu -> 0 … 90
            "vorzeichen": vz if not finger else 0.5,
            "versatz": 0 if not finger else 45,
            "geprueft": geprueft,
        }
    return {
        "hinweis": "Cerebra-Grad -> Zwilling: winkel = vorzeichen * cerebra + versatz. "
                   "Nur 'geprueft' = am echten pib getestet (rechter Arm, 03.12.2026); linker Arm: Servos drehen wie "
                   "rechts, gespiegelt nur über Cerebra-Invertierungen (geprüft 04.12.2026, wrist angenommen). Cerebra: rechts nur elbow_right "
                   "invertiert, links shoulder_vertical_left und shoulder_horizontal_left invertiert.",
        "grundpose": {m: w for seite in GRUNDPOSE.values() for m, w in seite.items() if w != 0},
        "gruppen": [{"name": n, "motoren": m} for n, m in GRUPPEN],
        "motoren": motoren,
    }


def main():
    w = woerter(open(PROTO, encoding="utf-8").read())
    i = w.index("Robot")
    robot, _ = knoten_lesen(w, i)
    baum = umwandeln(robot)
    gelenke = gelenke_sammeln(baum, {})
    ziel = os.path.join(HIER, "modell")
    os.makedirs(ziel, exist_ok=True)
    with open(os.path.join(ziel, "pib4.json"), "w", encoding="utf-8") as d:
        json.dump({"quelle": "protos/pib_original.proto (isento, pibsim_webots)",
                   "einheit": "Meter, Webots-Achsen (z oben, vorne = -y)",
                   "stl_ordner": "../protos/resources/",
                   "gelenke": {n: {"min": a, "max": b} for n, (a, b) in gelenke.items()},
                   "baum": baum}, d, indent=1)
    with open(os.path.join(ziel, "zuordnung.json"), "w", encoding="utf-8") as d:
        json.dump(zuordnung(gelenke), d, indent=1, ensure_ascii=False)
    print(f"{len(gelenke)} Gelenke, Modell und Zuordnung geschrieben nach {ziel}")


if __name__ == "__main__":
    main()
