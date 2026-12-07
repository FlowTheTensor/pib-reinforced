"""
posen_erzeugen.py – wählt Armhaltungen für die Marker-Kalibrierung (rechter oder linker Arm).

Im Zwilling werden zufällige Haltungen durchprobiert. Behalten werden nur solche, bei denen
  - der Marker auf dem Handrücken im Blickfeld der Kamera liegt (22–70 cm entfernt),
  - der Marker zur Kamera zeigt (höchstens 55° schräg),
  - der Arm weder Rumpf noch Kopf berührt (Punkte auf der Oberfläche, 1 cm Abstand wie im Viewer, Kopf in seiner
    jeweiligen Stellung) – auch nicht auf dem Weg dorthin,
  - die Haltung natürlich bleibt: Ellbogen nicht über Schulterhöhe, Hand nicht über Kopfhöhe, Drehgelenke (Oberarm, Unterarm)
    nicht näher als 20° am Anschlag (schont die schwachen Schulter-Servos und die Kabel; am Anschlag
    misst man außerdem eher Anstoßen als Kinematik).
Aus den gültigen Haltungen werden 15 möglichst verschiedene ausgesucht und in eine sichere
Reihenfolge gebracht. Ergebnis: kalibrierung/posen_<seite>.json (Cerebra-Grad).

Der Kopf folgt der Hand: Ist der Marker bei geradem Kopf nicht gut im Bild, dreht und neigt pib
den Kopf so, dass der Marker möglichst in die Bildmitte kommt (in 5°-Schritten, drehen ±35°,
neigen −25…+35°). Die Kopfstellung wird je Haltung gespeichert; kalibrierung_aufnehmen.py fährt sie
mit an, und die Auswertung rechnet sie ein. Vorteil: viel mehr Haltungen sind möglich, auch weit
außen – das macht die Kalibrierung genauer.

Annahmen (werden in der Kalibrierung selbst nachgemessen): Kamera blickt bei geradem Kopf geradeaus
nach vorn, Drehrichtung der Kopfmotoren wie KOPF in gemeinsam/pib_gelenke.py, Handgelenk bleibt auf 0 (es hat Spiel).

Aufruf im Repo-Ordner:
  python kalibrierung/posen_erzeugen.py                 # rechter Arm
  python kalibrierung/posen_erzeugen.py --seite links   # linker Arm (Marker-ID 1)
  python kalibrierung/posen_erzeugen.py --seite beide   # beide Hände zugleich vor der Kamera → posen_beide.json

Linker Arm: Drehrichtungen aus LINKER_ARM in gemeinsam/pib_gelenke.py (noch nicht am echten pib geprüft –
vor dem ersten Lauf einzelne Gelenke in Cerebra testen). Der Marker liegt gespiegelt zur rechten Hand.
"""
import argparse
import json
import os
import sys

import numpy as np
import trimesh

HIER = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HIER)
sys.path.insert(0, REPO)
from gemeinsam.pib_gelenke import GRUNDPOSE as GRUNDPOSEN, KOPF as KOPF_VZ, cerebra_zu_zwilling  # noqa: E402
from gemeinsam.pib_kinematik import Kinematik, transform  # noqa: E402

ANZAHL = 15
# Je Seite: Motoren (Handgelenk bleibt 0), Markermitte im Handflächen-Bauteil, Armteile für die Kollision.
# Das linke Handflächen-Bauteil ist gespiegelt zum rechten, seine z-Achse zeigt andersherum.
SEITEN = {
    "rechts": {"schulter": "urdf_shoulder_vertical_2", "ellbogen": "urdf_elbow-lower_2", "motoren": ["shoulder_vertical_right", "shoulder_horizontal_right", "upper_arm_right_rotation",
                           "elbow_right", "lower_arm_right_rotation"], "handgelenk": "wrist_right",
               "hand": "urdf_palm_right", "marker": [-0.014, -0.047, -0.026],
               "armteile": ["urdf_elbow-upper_2", "urdf_elbow-lower_2", "urdf_forearm_2", "urdf_palm_right",
                            "urdf_finger_distal_6", "urdf_finger_distal_7", "urdf_finger_distal_8",
                            "urdf_finger_distal_9", "urdf_finger_distal_10", "urdf_thumb_rotator_right"]},
    "links": {"schulter": "urdf_shoulder_vertical", "ellbogen": "urdf_elbow-lower", "motoren": ["shoulder_vertical_left", "shoulder_horizontal_left", "upper_arm_left_rotation",
                          "elbow_left", "lower_arm_left_rotation"], "handgelenk": "wrist_left",
              "hand": "urdf_palm_left", "marker": [-0.014, -0.047, 0.026],
              "armteile": ["urdf_elbow-upper", "urdf_elbow-lower", "urdf_forearm", "urdf_palm_left",
                           "urdf_finger_distal", "urdf_finger_distal_2", "urdf_finger_distal_3",
                           "urdf_finger_distal_4", "urdf_finger_distal_5", "urdf_thumb_rotator_left"]},
}
SEITE = "rechts"                                     # wird in main() aus --seite gesetzt
MOTOREN = SEITEN[SEITE]["motoren"]
ARMTEILE = SEITEN[SEITE]["armteile"]
MARKER_IN_HAND = np.array(SEITEN[SEITE]["marker"])  # Markermitte im Handflächen-Bauteil (Handrücken = −x)
GRENZEN = [(-90, 60), (-90, 60), (-70, 70), (-60, 60), (-70, 70)]   # Ellbogen: nicht überstrecken
ELLBOGEN_UEBER_SCHULTER = 0.03                       # m: Oberarm höchstens waagerecht (Ellbogen-Bauteil liegt dann 2 cm über der Schulter)
MARKER_NORMALE = np.array([-1.0, 0, 0])
BLICK = np.array([0, -1.0, 0])                       # Kamera schaut nach vorn
HALB_FOV_H, HALB_FOV_V = np.radians(31), np.radians(24)   # etwas enger als die OAK (69° x 55°)
GRUNDPOSE = [GRUNDPOSEN[SEITE][m] for m in MOTOREN]  # Arm hängt (wie Cerebra-Grundpose)
KOPF_GRENZEN = {"turn_head_motor": (-50, 50), "tilt_forward_motor": (-30, 40)}   # wie KOPF_GRENZE/KOPF_NEIGEN in kalibrierung_aufnehmen.py
ABSTAND = 0.01                                       # Sicherheitsabstand zu Rumpf und Kopf (m), wie im Viewer (der hängende Arm der Grundpose ist nur 1–1,5 cm vom Rumpf entfernt)
HAND_UEBER_SCHULTER = 0.15                           # m: Hand höchstens so weit über der Schulter (nicht über den Kopf)

kin = Kinematik()


def punkte(name):
    """Alle Eckpunkte eines Bauteils in Nullstellung (Weltkoordinaten)."""
    def finde(t, W):
        if t["art"] == "koerper":
            W = W @ transform(t["pos"], t["rot"])
            if t.get("name") == name:
                pts = []
                for k in t["kinder"]:
                    if k["art"] == "koerper":
                        for c in k["kinder"]:
                            if c["art"] == "teil":
                                m = trimesh.load(os.path.join(REPO, "protos", "resources", c["stl"]))
                                m.apply_transform(W @ transform(k["pos"], k["rot"]))
                                pts.append(m.vertices)
                return np.vstack(pts)
            for k in t["kinder"]:
                r = finde(k, W)
                if r is not None:
                    return r
        elif t["art"] == "gelenk":
            return finde(t["ende"], W)
        return None
    return finde(kin.baum, np.eye(4))


def kasten(name):
    """Achsenparalleler Quader (min, max) um ein Bauteil in Nullstellung."""
    v = punkte(name)
    return v.min(0) - ABSTAND, v.max(0) + ABSTAND


def im_teil(name, anzahl=None, seed=0):
    """Eckpunkte eines Bauteils in seinem eigenen Koordinatensystem (optional zufällig ausgedünnt)."""
    v = punkte(name)
    if anzahl and len(v) > anzahl:
        v = v[np.random.default_rng(seed).choice(len(v), anzahl, replace=False)]
    W0 = kin.lagen()[name]
    return (np.linalg.inv(W0) @ np.c_[v, np.ones(len(v))].T).T[:, :3]


# Kollision wie im Viewer: Stichpunkte auf der Oberfläche der Armteile gegen Quader um Rumpf und Kopf.
# Der Kopf-Quader wird für die jeweilige Kopfstellung neu berechnet (der Kopf dreht sich zur Hand).
STICHPUNKTE = {}
KOPF_PUNKTE = None


def kollision(L):
    """Berührt ein Armteil (mit Sicherheitsabstand) Rumpf oder Kopf?"""
    global KOPF_PUNKTE
    if KOPF_PUNKTE is None:
        KOPF_PUNKTE = im_teil("urdf_head", 3000)
    k = L["urdf_head"][:3, :3] @ KOPF_PUNKTE.T + L["urdf_head"][:3, 3:4]
    hindernisse = [RUMPF, (k.min(1) - ABSTAND, k.max(1) + ABSTAND)]
    for teil in ARMTEILE:
        if teil not in STICHPUNKTE:
            STICHPUNKTE[teil] = im_teil(teil, 80)
        p = (L[teil][:3, :3] @ STICHPUNKTE[teil].T).T + L[teil][:3, 3]
        for lo, hi in hindernisse:
            if np.any(np.all((p > lo) & (p < hi), axis=1)):
                return True
    return False


RUMPF = kasten("urdf_body")


kamerakette = kin.kette("urdf_camera_link")
KAMERA_0 = kamerakette({}, grenzen_beachten=False)


def kamera(kopf):
    """Lage und Achsen der Kamera für Kopfwinkel {Cerebra-Motor: Grad}: Ort, vorn, rechts, oben."""
    w = {g: v * np.radians(kopf.get(m, 0)) for m, (g, v) in KOPF_VZ.items()}
    T = kamerakette(w, grenzen_beachten=False)
    R = T[:3, :3] @ KAMERA_0[:3, :3].T          # Drehung gegenüber geradem Kopf
    return T[:3, 3], R @ BLICK, R @ np.array([-1.0, 0, 0]), R @ np.array([0, 0, 1.0])


def bildwinkel(m, kopf):
    """Wo liegt der Punkt m im Bild? (waagerecht, senkrecht) in rad, Abstand, Kameraort."""
    c, vorn, rechts, oben = kamera(kopf)
    d = m - c
    return np.arctan2(d @ rechts, d @ vorn), np.arctan2(d @ oben, d @ vorn), np.linalg.norm(d), d @ vorn, c


def kopf_ausrichten(m):
    """Kopfwinkel, die den Punkt m in die Bildmitte holen (Newton-Verfahren, 3 Runden, auf 5° gerundet)."""
    k = np.zeros(2)
    namen = list(KOPF_VZ)
    for _ in range(3):
        f = np.array(bildwinkel(m, dict(zip(namen, k)))[:2])
        J = np.zeros((2, 2))
        for j in range(2):
            kk = k.copy(); kk[j] += 2.0
            J[:, j] = (np.array(bildwinkel(m, dict(zip(namen, kk)))[:2]) - f) / 2.0
        try:
            k = k - np.linalg.solve(J, f)
        except np.linalg.LinAlgError:
            break
        k = np.array([np.clip(k[j], *KOPF_GRENZEN[n]) for j, n in enumerate(namen)])
    return {n: float(np.round(v / 5) * 5) + 0.0 for n, v in zip(namen, k)}


def bewerten(grad):
    """Prüft eine Haltung (Kopf darf sich zur Hand drehen). Gibt (gültig, Info) zurück."""
    cer = dict(zip(MOTOREN, grad))
    L = kin.lagen(cerebra_zu_zwilling(cer))
    schulter_z = L[SEITEN[SEITE]["schulter"]][2, 3]
    if L[SEITEN[SEITE]["ellbogen"]][2, 3] > schulter_z + ELLBOGEN_UEBER_SCHULTER:
        return False, None                        # Oberarm über die Waagerechte gehoben: unnatürlich, belastet
    if L[SEITEN[SEITE]["hand"]][2, 3] > schulter_z + HAND_UEBER_SCHULTER:
        return False, None                        # Hand über Kopfhöhe
    if kollision(L):                              # erst grob mit geradem Kopf …
        return False, None
    H = L[SEITEN[SEITE]["hand"]]
    m = H[:3, :3] @ MARKER_IN_HAND + H[:3, 3]
    n = H[:3, :3] @ MARKER_NORMALE
    # Kopf immer so, dass der Marker in der Bildmitte liegt – genau das macht beim echten Lauf auch
    # zentrieren(). Früher blieb der Kopf gerade, solange die Hand irgendwo im Bild war (auch am Rand);
    # dann musste der echte Kopf jedes Mal 10–15° nachdrehen (Messung 07.12.2026).
    kopf = kopf_ausrichten(m)
    wh, wv, abstand, vor, c = bildwinkel(m, kopf)
    if vor <= 0 or abs(wh) > HALB_FOV_H or abs(wv) > HALB_FOV_V or not 0.22 < abstand < 0.70:
        return False, None
    schraeg = np.degrees(np.arccos(np.clip(n @ (c - m) / abstand, -1, 1)))
    if schraeg > 55:
        return False, None
    if any(kopf.values()):                        # … dann mit zur Hand gedrehtem Kopf
        w = {g: v * np.radians(kopf[mk]) for mk, (g, v) in KOPF_VZ.items()}
        if kollision(kin.lagen({**cerebra_zu_zwilling(cer), **w})):
            return False, None
    return True, {"kopf": kopf, "abstand_cm": round(abstand * 100, 1), "schraeg_grad": round(schraeg, 1)}


def weg_frei(a, b, schritte=25):
    """Kollisionsfrei auf direktem Weg (alle Gelenke gleichzeitig, gleichmäßig)?"""
    for s in np.linspace(0, 1, schritte):
        g = (1 - s) * np.asarray(a) + s * np.asarray(b)
        L = kin.lagen(cerebra_zu_zwilling(dict(zip(MOTOREN, g))))
        if kollision(L):
            return False
    return True


def seite_setzen(seite):
    """Stellt die globalen Angaben (Motoren, Armteile, Marker, Grundpose) auf einen Arm ein."""
    global SEITE, MOTOREN, ARMTEILE, MARKER_IN_HAND, GRUNDPOSE
    SEITE = seite
    MOTOREN, ARMTEILE = SEITEN[seite]["motoren"], SEITEN[seite]["armteile"]
    MARKER_IN_HAND = np.array(SEITEN[seite]["marker"])
    GRUNDPOSE = [GRUNDPOSEN[seite][m] for m in MOTOREN]


def armpunkte(L):
    """Stichpunkte auf der Oberfläche des aktuellen Arms (für den Abstand der Arme zueinander)."""
    pkt = []
    for teil in ARMTEILE:
        if teil not in STICHPUNKTE:
            STICHPUNKTE[teil] = im_teil(teil, 80)
        pkt.append((L[teil][:3, :3] @ STICHPUNKTE[teil].T).T + L[teil][:3, 3])
    return np.vstack(pkt)


def armabstand(pa, pb):
    """Kleinster Abstand zwischen zwei Punktwolken (m)."""
    return float(np.sqrt(np.min(np.sum((pa[:, None, :] - pb[None, :, :]) ** 2, axis=2))))


ARME_ABSTAND = 0.05      # m: so weit müssen die beiden Arme mindestens voneinander entfernt bleiben


def zugleich_kandidaten(seite, rng, anzahl=30000):
    """Haltungen eines Arms, bei denen die Hand grob vor der Kamera liegt (Kopf wird später ausgerichtet)."""
    seite_setzen(seite)
    lo, hi = np.array(GRENZEN).T
    aus = []
    for _ in range(anzahl):
        g = rng.uniform(lo, hi).round()
        L = kin.lagen(cerebra_zu_zwilling(dict(zip(MOTOREN, g))))
        schulter_z = L[SEITEN[seite]["schulter"]][2, 3]
        if (L[SEITEN[seite]["ellbogen"]][2, 3] > schulter_z + ELLBOGEN_UEBER_SCHULTER
                or L[SEITEN[seite]["hand"]][2, 3] > schulter_z + HAND_UEBER_SCHULTER or kollision(L)):
            continue
        H = L[SEITEN[seite]["hand"]]
        m, n = H[:3, :3] @ MARKER_IN_HAND + H[:3, 3], H[:3, :3] @ MARKER_NORMALE
        c, vorn, _, _ = kamera({})
        if (m - c) @ vorn < 0.15:                    # hinter oder neben dem Kopf
            continue
        aus.append({"g": g, "m": m, "n": n, "punkte": armpunkte(L)})
    return aus


def zugleich_erzeugen(anzahl=4):
    """Haltungen, bei denen BEIDE Hände gleichzeitig vor der Kamera sind (beide Marker im Bild).
    Geprüft: Kopf auf die Mitte zwischen den Markern, beide im Bild und höchstens 55° schräg, kein Arm
    berührt Rumpf oder Kopf, die Arme bleiben mindestens 5 cm voneinander entfernt – auch auf dem Weg
    aus der Grundpose (beide Arme fahren gleichzeitig) und zurück sowie direkt von Haltung zu Haltung."""
    rng = np.random.default_rng(2)
    R, L_ = zugleich_kandidaten("rechts", rng), zugleich_kandidaten("links", rng)
    print(f"Kandidaten: {len(R)} rechts, {len(L_)} links")
    ML = np.array([l["m"] for l in L_])
    gut = []
    for _ in range(40000):
        r = R[rng.integers(len(R))]
        # nur linke Hände, die zusammen mit der rechten ins Bild passen können (12–30 cm Abstand, ähnliche Höhe)
        d = ML - r["m"]
        passend = np.flatnonzero((np.linalg.norm(d, axis=1) > 0.12) & (np.linalg.norm(d, axis=1) < 0.30)
                                 & (np.abs(d[:, 2]) < 0.15))
        if not len(passend):
            continue
        l = L_[rng.choice(passend)]
        kopf = kopf_ausrichten((r["m"] + l["m"]) / 2)
        info = []
        for a in (r, l):
            wh, wv, abstand, vor, c = bildwinkel(a["m"], kopf)
            schraeg = np.degrees(np.arccos(np.clip(a["n"] @ (c - a["m"]) / abstand, -1, 1)))
            if vor <= 0 or abs(wh) > HALB_FOV_H or abs(wv) > HALB_FOV_V or not 0.22 < abstand < 0.70 or schraeg > 55:
                break
            info.append((round(abstand * 100, 1), round(schraeg, 1)))
        else:
            if armabstand(r["punkte"], l["punkte"]) < ARME_ABSTAND:
                continue
            w = {g: v * np.radians(kopf[mk]) for mk, (g, v) in KOPF_VZ.items()}
            ok = True
            for seite, a in (("rechts", r), ("links", l)):      # mit zur Mitte gedrehtem Kopf
                seite_setzen(seite)
                if kollision(kin.lagen({**cerebra_zu_zwilling(dict(zip(MOTOREN, a["g"]))), **w})):
                    ok = False
            if ok and zugleich_weg_frei(r["g"], l["g"]):
                gut.append((r, l, kopf, info))
                if len(gut) >= 60:
                    break
    if len(gut) < anzahl:
        raise SystemExit(f"Nur {len(gut)} Haltungen mit beiden Händen gefunden")
    X = np.array([np.concatenate([r["g"], l["g"]]) for r, l, _, _ in gut]) / 90.0
    # Kette: jede Haltung direkt aus der vorigen erreichbar (beide Arme fahren gleichzeitig, ohne Umweg über
    # die Grundpose – sonst laufen alle Servos jedes Mal neu an). Unter den erreichbaren die verschiedenste.
    wahl = [0]
    while len(wahl) < anzahl:
        d = np.min(np.linalg.norm(X[:, None] - X[wahl][None], axis=2), axis=1)
        akt = gut[wahl[-1]]
        for i in np.argsort(-d):
            if i in wahl or d[i] < 0.3:
                continue
            if zugleich_weg_frei(gut[i][0]["g"], gut[i][1]["g"], 16, von=(akt[0]["g"], akt[1]["g"])):
                wahl.append(int(i))
                break
        else:
            raise SystemExit(f"Keine direkt erreichbare {len(wahl) + 1}. Haltung gefunden")
    posen = []
    for i in wahl:
        r, l, kopf, info = gut[i]
        p = {}
        for seite, a in (("rechts", r), ("links", l)):
            p.update({mo: int(v) for mo, v in zip(SEITEN[seite]["motoren"], a["g"])})
            p[SEITEN[seite]["handgelenk"]] = 0
        p.update({"kopf": kopf, "abstand_cm": [info[0][0], info[1][0]], "schraeg_grad": [info[0][1], info[1][1]],
                  "direkt": bool(posen)})       # erste aus der Grundpose, die übrigen direkt nacheinander
        posen.append(p)
    ziel = os.path.join(HIER, "posen_beide.json")
    json.dump({"seite": "beide", "hinweis": "Cerebra-Grad, beide Arme gleichzeitig, Kopf unter 'kopf'. 'direkt': von "
                                            "der vorigen Haltung aus ohne Umweg über die Grundpose; die erste kommt aus "
                                            "der Grundpose, nach der letzten geht es dorthin zurück (Wege im Zwilling "
                                            "geprüft, Arme mind. 5 cm auseinander).",
               "posen": posen}, open(ziel, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    for p in posen:
        print({k: v for k, v in p.items() if k not in ("kopf", "abstand_cm", "schraeg_grad")}, "Kopf", p["kopf"],
              p["abstand_cm"], "cm")
    print(f"{len(posen)} Haltungen mit beiden Händen gespeichert: {ziel}")


def zugleich_weg_frei(gr, gl, schritte=12, von=None):
    """Beide Arme fahren gleichzeitig von `von` = (rechts, links) – Standard: Grundpose – zur Haltung
    (und zurück): frei? Geprüft werden zwei Verläufe, weil die echten Servos nicht genau linear fahren:
    alle Gelenke kommen gleichzeitig an (linear) oder alle fahren gleich schnell (kurze Wege sind früher fertig)."""
    if von is None:
        von = (np.array([GRUNDPOSEN["rechts"][m] for m in SEITEN["rechts"]["motoren"]], float),
               np.array([GRUNDPOSEN["links"][m] for m in SEITEN["links"]["motoren"]], float))
    weg_max = max(np.max(np.abs(np.asarray(gr) - von[0])), np.max(np.abs(np.asarray(gl) - von[1])), 1e-6)
    for verlauf in ("linear", "gleich_schnell"):
        if not _weg_frei_verlauf(von, (gr, gl), schritte, verlauf, weg_max):
            return False
    return True


def _weg_frei_verlauf(von, nach, schritte, verlauf, weg_max):
    for s in np.linspace(0, 1, schritte)[1:]:
        punkte = []
        for seite, a, g in (("rechts", von[0], nach[0]), ("links", von[1], nach[1])):
            seite_setzen(seite)
            a, g = np.asarray(a, float), np.asarray(g, float)
            if verlauf == "linear":
                q = (1 - s) * a + s * g
            else:                                    # gleiche Winkelgeschwindigkeit für alle Gelenke
                q = a + np.clip(g - a, -s * weg_max, s * weg_max)
            L = kin.lagen(cerebra_zu_zwilling(dict(zip(MOTOREN, q))))
            if kollision(L):
                return False
            punkte.append(armpunkte(L))
        if armabstand(*punkte) < ARME_ABSTAND:
            return False
    return True


def kopf_neu(seite):
    """Behält die Armhaltungen einer vorhandenen Datei, berechnet nur die Kopfwinkel neu."""
    ziel = os.path.join(HIER, f"posen_{seite}.json")
    daten = json.load(open(ziel, encoding="utf-8"))
    posen = daten["posen"]
    if seite == "beide":
        vorher = None
        for nr, p in enumerate(posen, 1):
            g = {}
            for s in SEITEN:
                seite_setzen(s)
                g[s] = np.array([p[m] for m in MOTOREN], float)
            # direkt von der vorigen Haltung aus erreichbar? (sonst fährt die Aufnahme über die Grundpose)
            p["direkt"] = bool(vorher is not None and zugleich_weg_frei(g["rechts"], g["links"], 16, von=vorher))
            print(f"Haltung {nr}: direkt von der vorigen = {p['direkt']}, Kopf {p['kopf']}")
            vorher = (g["rechts"], g["links"])
        daten["hinweis"] = ("Cerebra-Grad, beide Arme gleichzeitig, Kopf unter 'kopf'. 'direkt': von der vorigen "
                            "Haltung aus ohne Umweg über die Grundpose (Wege im Zwilling geprüft, Arme mind. 5 cm "
                            "auseinander); die erste kommt aus der Grundpose, nach der letzten geht es dorthin zurück.")
    else:
        seite_setzen(seite)
        for nr, p in enumerate(posen, 1):
            alt = p["kopf"]
            ok, info = bewerten(np.array([p[m] for m in MOTOREN], float))
            if ok:
                p.update(info)
            print(f"Haltung {nr}: Kopf {alt} -> {p['kopf']}" + ("" if ok else "  (neu nicht gültig, alter Kopf bleibt)"))
    json.dump(daten, open(ziel, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print(f"gespeichert: {ziel}")


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--seite", choices=[*SEITEN, "beide"], default="rechts",
                   help="beide = Haltungen, bei denen beide Hände gleichzeitig vor der Kamera sind")
    a.add_argument("--kopf-neu", action="store_true",
                   help="vorhandene Haltungen behalten, nur die Kopfwinkel neu berechnen (Marker in die Bildmitte) "
                        "und bei beide prüfen, welche Haltungen direkt nacheinander angefahren werden können")
    args = a.parse_args()
    seite = args.seite
    if args.kopf_neu:
        return kopf_neu(seite)
    if seite == "beide":
        return zugleich_erzeugen()
    seite_setzen(seite)
    rng = np.random.default_rng(1)
    lo, hi = np.array(GRENZEN).T
    gueltig = []
    for _ in range(80000):
        g = rng.uniform(lo, hi).round()
        ok, info = bewerten(g)
        if ok:
            gueltig.append((g, info))
    print(f"{len(gueltig)} gültige Haltungen gefunden")
    X = np.array([g for g, _ in gueltig]) / 90.0

    # Start: Haltung nahe der Mitte, die von der Grundpose aus und zurück frei erreichbar ist
    for mitte in np.argsort(np.linalg.norm(X - X.mean(0), axis=1)):
        if weg_frei(GRUNDPOSE, gueltig[mitte][0]) and weg_frei(gueltig[mitte][0], GRUNDPOSE):
            break
    else:
        raise SystemExit("Keine Haltung von der Grundpose aus frei erreichbar")
    # möglichst verschiedene Haltungen: immer die nehmen, die am weitesten von den bisherigen weg ist
    wahl = [mitte]
    while len(wahl) < ANZAHL:
        d = np.min(np.linalg.norm(X[:, None] - X[wahl][None], axis=2), axis=1)
        wahl.append(int(np.argmax(d)))

    # Reihenfolge: jeweils die nächstgelegene Haltung, deren Weg frei ist; sonst über die Startpose
    start = gueltig[mitte][0]
    rest = wahl[1:]
    folge = [mitte]
    while rest:
        akt = gueltig[folge[-1]][0]
        rest.sort(key=lambda i: np.linalg.norm(gueltig[i][0] - akt))
        for i in rest:
            if weg_frei(akt, gueltig[i][0]):
                folge.append(i)
                rest.remove(i)
                break
        else:
            i = next(i for i in rest if weg_frei(start, gueltig[i][0]) and weg_frei(akt, start))
            folge += [mitte, i]
            rest.remove(i)

    if not weg_frei(gueltig[folge[-1]][0], GRUNDPOSE):     # Rückweg zur Grundpose über die Startpose
        folge.append(mitte)
    posen = []
    for i in folge:
        g, info = gueltig[i]
        p = {m: int(v) for m, v in zip(MOTOREN, g)}
        p[SEITEN[SEITE]["handgelenk"]] = 0
        p.update(info)
        posen.append(p)
    ziel = os.path.join(HIER, f"posen_{SEITE}.json")
    json.dump({"seite": SEITE, "hinweis": f"Cerebra-Grad, {dict(rechts='rechter', links='linker')[SEITE]} Arm; Kopf je Haltung unter 'kopf' (Cerebra-Grad, mit anfahren). "
                          "Start und Ende in der Grundpose, Reihenfolge einhalten "
                          "(Wege im Zwilling auf Kollision geprüft).",
               "posen": posen}, open(ziel, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    for p in posen:
        print({k: p[k] for k in MOTOREN}, "Kopf", p["kopf"], p["abstand_cm"], "cm,", p["schraeg_grad"], "° schräg")
    print(f"{len(posen)} Haltungen gespeichert: {ziel}")


if __name__ == "__main__":
    main()
