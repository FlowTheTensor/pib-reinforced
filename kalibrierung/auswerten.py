"""
auswerten.py – bestimmt aus den Marker-Messungen, wie gut der Zwilling zum echten pib passt.

Für jede Haltung kennen wir
  - die Cerebra-Winkel (was pib fahren sollte) und
  - die gemessene Lage des Markers relativ zur Kamera.
Der Zwilling sagt voraus, wo die Hand sein müsste. Gesucht sind die Werte, mit denen
Vorhersage und Messung am besten übereinstimmen (Ausgleichsrechnung, kleinste Quadrate):
  - Nullpunkt-Versatz von shoulder_horizontal, upper_arm_rotation, elbow
  - Lage der Kamera im Kopf (bewegt sich der Kopf, wird seine Stellung mit eingerechnet;
    die Drehrichtung der Kopfmotoren wird dabei mit bestimmt)
  - Lage des Markers auf der Hand (er klebt nicht exakt dort, wo das Modell ihn vermutet)
Nicht trennbar und deshalb nicht bestimmt:
  - shoulder_vertical: dreht den ganzen Arm um die Schulterachse – das sieht für die Kamera
    genauso aus, als wäre die Kamera selbst etwas gekippt. Sein Versatz steckt in der Kameralage.
    (Festlegen ließe er sich mit einem zusätzlichen Marker fest auf der Brust.)
  - lower_arm_rotation und wrist: stecken in der Markerlage auf der Hand.

Aufruf im Repo-Ordner:
  python kalibrierung/auswerten.py kamera/messung_<datum>_beide/messung.json   # beide Arme gemeinsam
  python kalibrierung/auswerten.py messung_rechts.json messung_links.json      # mehrere Dateien zusammen
  python kalibrierung/auswerten.py --simulieren                  # Probe mit erfundenen Messfehlern (beide Arme)
  python kalibrierung/auswerten.py --simulieren --seite links

Beide Arme werden gemeinsam ausgewertet: Die Kameralage ist für beide gleich und wird aus allen
Messungen zusammen bestimmt; Versätze, Markerlage und Skalen gibt es je Arm. Haltungen mit beiden
Händen zugleich verbinden die Arme besonders fest, weil beide Marker im selben Bild liegen.
"""
import argparse
import json
import os
import sys

import cv2
import numpy as np
from scipy.optimize import least_squares

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HIER))
from gemeinsam.pib_gelenke import ARM as ARME, HANDFLAECHE, cerebra_zu_zwilling  # noqa: E402
from gemeinsam.pib_kinematik import Kinematik  # noqa: E402

MM_PRO_RAD = 100.0             # Gewichtung: 1 rad Drehfehler zählt wie 100 mm Lagefehler
kin = Kinematik()
kamerateil = kin.kette("urdf_camera_link")       # Kette bis zur Kamera (über die Kopfgelenke)
KOPF = {"turn_head_motor": "head_horizontal", "tilt_forward_motor": "head_vertical"}
VORZEICHEN_KOMBIS = [(-1, 1), (1, 1), (1, -1), (-1, -1)]   # zuerst die geprüfte (turn −1, tilt +1)


class ArmModell:
    """Was je Arm geschätzt wird: Nullpunkt-Versätze, Markerlage auf der Hand, ggf. Skalen."""

    def __init__(self, seite):
        self.seite = seite
        self.arm = list(ARME[seite])             # sv, sh, upper_arm, elbow, lower_arm, wrist
        self.mit_versatz = self.arm[1:4]
        self.skaliert = self.arm[:5]             # mit --skala: drehen diese Gelenke mehr/weniger als befohlen?
        self.handflaeche = kin.kette(HANDFLAECHE[seite])

    def hand(self, cerebra, versatz_grad, skala=()):
        """Lage der Handfläche (4x4, mm) für Cerebra-Winkel plus Nullpunkt-Versatz (und Skala)."""
        c = {m: cerebra[m] for m in self.arm if m in cerebra}
        for g, sk in zip(self.skaliert, skala):
            c[g] = c[g] * (1 + sk)               # echter Winkel = befohlener Winkel · (1 + s)
        for m, v in zip(self.mit_versatz, versatz_grad):
            c[m] = c[m] + v
        T = self.handflaeche(cerebra_zu_zwilling(c), grenzen_beachten=False).copy()
        T[:3, 3] *= 1000
        return T


def matrix(rvec, t):
    T = np.eye(4)
    T[:3, :3] = cv2.Rodrigues(np.asarray(rvec, float))[0]
    T[:3, 3] = t
    return T


def kopf(messung, vz):
    """Lage des Kamera-Bauteils (4x4, mm) für die Kopfstellung einer Messung."""
    grad = messung.get("kopf_grad", {})
    w = {KOPF[m]: v * np.radians(grad.get(m, 0.0)) for m, v in zip(KOPF, vz)}
    T = kamerateil(w, grenzen_beachten=False).copy()
    T[:3, 3] *= 1000
    return T


def kamera_geschaetzt():
    """Startwert: Kamera am Kamera-Bauteil des Modells, Blick nach vorn (OpenCV: x rechts, y unten, z vorn)."""
    T = kin.lagen()["urdf_camera_link"].copy()
    T[:3, 3] *= 1000
    T[:3, :3] = np.array([[-1, 0, 0], [0, 0, -1], [0, -1, 0]]).T    # Spalten: Bild-x, Bild-y, Blickrichtung
    return T


# Aufbau des Parametervektors x:
#   [0:6]   Kamera im Kamera-Bauteil (Drehvektor, Verschiebung mm) – gemeinsam für beide Arme
#   je Arm: 3 Versätze (Grad), 6 Markerlage auf der Hand, ggf. 5 Skalen
def zerlegen(x, arme, mit_skala):
    T_tk = matrix(x[0:3], x[3:6])
    teile, i = {}, 6
    for a in arme:
        n = 9 + (len(a.skaliert) if mit_skala else 0)
        p = x[i:i + n]
        teile[a.seite] = (p[:3], matrix(p[3:6], p[6:9]), p[9:])
        i += n
    return T_tk, teile


def fehler(x, messungen, arme, mit_skala, vz):
    T_tk, teile = zerlegen(x, arme, mit_skala)
    modell = {a.seite: a for a in arme}
    r = []
    for m in messungen:
        versatz, T_hm, skala = teile[m["seite"]]
        vorhersage = modell[m["seite"]].hand(m["cerebra_grad"], versatz, skala) @ T_hm
        gemessen = kopf(m, vz) @ T_tk @ matrix(m["rvec"], m["tvec_mm"])
        r.extend(vorhersage[:3, 3] - gemessen[:3, 3])
        dR = vorhersage[:3, :3].T @ gemessen[:3, :3]
        r.extend(cv2.Rodrigues(dR)[0].ravel() * MM_PRO_RAD)
    for _, _, skala in teile.values():
        r.extend(np.asarray(skala) * 20)        # sanft bei 1 halten: 1 % Abweichung kostet 0,2 mm
    return np.array(r)


def startwerte(messungen, arme, mit_skala, vz):
    T_tk = np.linalg.inv(kopf({}, vz)) @ kamera_geschaetzt()
    x = [cv2.Rodrigues(T_tk[:3, :3])[0].ravel(), T_tk[:3, 3]]
    for a in arme:
        # Marker auf der Hand: aus jeder Messung dieses Arms zurückrechnen und mitteln
        Ts = [np.linalg.inv(a.hand(m["cerebra_grad"], np.zeros(3))) @ kopf(m, vz) @ T_tk @ matrix(m["rvec"], m["tvec_mm"])
              for m in messungen if m["seite"] == a.seite]
        u, _, vt = np.linalg.svd(np.mean([T[:3, :3] for T in Ts], axis=0))
        x += [np.zeros(3), cv2.Rodrigues(u @ vt)[0].ravel(), np.mean([T[:3, 3] for T in Ts], axis=0)]
        if mit_skala:
            x.append(np.zeros(len(a.skaliert)))
    return np.concatenate(x)


def auswerten(messungen, mit_skala=False):
    seiten = [s for s in ("rechts", "links") if any(m["seite"] == s for m in messungen)]
    arme = [ArmModell(s) for s in seiten]
    # Hat sich der Kopf bewegt, alle vier Drehrichtungen der Kopfmotoren ausprobieren (Kontrolle)
    kopf_bewegt = any(any(v != 0 for v in m.get("kopf_grad", {}).values()) for m in messungen)
    beste = None
    for vz in (VORZEICHEN_KOMBIS if kopf_bewegt else VORZEICHEN_KOMBIS[:1]):
        x0 = startwerte(messungen, arme, mit_skala, vz)
        los = least_squares(fehler, x0, args=(messungen, arme, mit_skala, vz), loss="soft_l1", f_scale=10.0)
        if kopf_bewegt:
            print(f"  Kopf-Drehrichtungen {vz}: Restfehler {los.cost:.0f}")
        if beste is None or los.cost < beste[0].cost:
            beste = (los, vz)
    los, vz = beste
    T_tk, teile = zerlegen(los.x, arme, mit_skala)
    T_bk = kopf({}, vz) @ T_tk                  # Kameralage bei geradem Kopf
    r = fehler(los.x, messungen, arme, mit_skala, vz)[:6 * len(messungen)].reshape(-1, 6)
    s2 = np.sum(los.fun ** 2) / max(1, len(los.fun) - len(los.x))
    try:                                        # Unsicherheit aus der Jacobi-Matrix (grobe Schätzung)
        unsicher = np.sqrt(np.diag(np.linalg.inv(los.jac.T @ los.jac) * s2))
    except np.linalg.LinAlgError:
        unsicher = np.full(len(los.x), np.nan)
    ergebnis = {"kopf_vorzeichen": dict(zip(KOPF, vz)) if kopf_bewegt else "Kopf nicht bewegt",
                "kamera_in_basis_mm (Kopf gerade)": np.round(T_bk[:3, 3], 1).tolist(),
                "kamera_drehung": np.round(T_bk[:3, :3], 4).tolist()}
    i = 6
    for a in arme:
        versatz, T_hm, skala = teile[a.seite]
        idx = [k for k, m in enumerate(messungen) if m["seite"] == a.seite]
        ergebnis[a.seite] = {
            "haltungen": len(idx),
            "versatz_grad": dict(zip(a.mit_versatz, np.round(versatz, 1).tolist())),
            "unsicherheit_grad": dict(zip(a.mit_versatz, np.round(unsicher[i:i + 3], 1).tolist())),
            "skala": dict(zip(a.skaliert, np.round(1 + np.asarray(skala), 3).tolist())) if mit_skala else "nicht geschätzt",
            "marker_in_hand_mm": np.round(T_hm[:3, 3], 1).tolist(),
            "restfehler_lage_mm": np.round(np.linalg.norm(r[idx, :3], axis=1), 1).tolist(),
            "restfehler_drehung_grad": np.round(np.degrees(np.linalg.norm(r[idx, 3:], axis=1) / MM_PRO_RAD), 1).tolist()}
        i += 9 + (len(a.skaliert) if mit_skala else 0)
    zugleich = [k for k, m in enumerate(messungen) if m.get("zugleich")]
    if zugleich:
        ergebnis["beide_haende_zugleich"] = {"markerlagen": len(zugleich),
                                             "restfehler_lage_mm": np.round(np.linalg.norm(r[zugleich, :3], axis=1), 1).tolist()}
    return ergebnis


def simulieren(seiten):
    """Erfundene Messungen mit bekannten Fehlern – prüft, ob die Auswertung sie wiederfindet."""
    rng = np.random.default_rng(0)
    wahr = {"rechts": np.array([-3.0, 5.0, 15.0]), "links": np.array([-8.0, -2.0, 6.0])}
    T_bk = kamera_geschaetzt() @ matrix([0.03, -0.05, 0.02], [15, -10, 20])
    vz_wahr = (-1, 1)
    T_tk = np.linalg.inv(kopf({}, vz_wahr)) @ T_bk
    plan = [(s, json.load(open(os.path.join(HIER, f"posen_{s}.json"), encoding="utf-8"))["posen"]) for s in seiten]
    if len(seiten) == 2 and os.path.exists(os.path.join(HIER, "posen_beide.json")):
        plan.append(("beide", json.load(open(os.path.join(HIER, "posen_beide.json"), encoding="utf-8"))["posen"]))
    messungen = []
    for abschnitt, posen in plan:
        for i, p in enumerate(posen, 1):
            for s in (seiten if abschnitt == "beide" else [abschnitt]):
                a = ArmModell(s)
                T_hm = matrix([0, -np.pi / 2, 0], [-14, -47, -26 if s == "rechts" else 26]) @ matrix([0, 0, 0.2], [3, -5, 2])
                c = {m: p[m] for m in a.arm}
                k = p["kopf"]
                T_km = np.linalg.inv(kopf({"kopf_grad": k}, vz_wahr) @ T_tk) @ a.hand(c, wahr[s]) @ T_hm
                T_km = T_km @ matrix(rng.normal(0, np.radians(1.0), 3), rng.normal(0, 2.0, 3))   # Messrauschen
                eintrag = {"seite": s, "cerebra_grad": c, "kopf_grad": k,
                           "rvec": cv2.Rodrigues(T_km[:3, :3])[0].ravel().tolist(), "tvec_mm": T_km[:3, 3].tolist()}
                if abschnitt == "beide":
                    eintrag["zugleich"] = i
                messungen.append(eintrag)
    for s in seiten:
        print(f"wahrer Versatz {s} (Grad):", dict(zip(ArmModell(s).mit_versatz, wahr[s])))
    print("wahre Kopf-Drehrichtungen:", vz_wahr)
    return messungen


def main():
    a = argparse.ArgumentParser()
    a.add_argument("messung", nargs="*", help="eine oder mehrere messung.json von kalibrierung_aufnehmen.py "
                                               "(auch ältere einzelne Arme – werden zusammen ausgewertet)")
    a.add_argument("--simulieren", action="store_true")
    a.add_argument("--seite", choices=["rechts", "links", "beide"], default=None,
                   help="für --simulieren (Standard beide) und alte Messdateien ohne Seitenangabe (dann rechts)")
    a.add_argument("--skala", action="store_true",
                   help="zusätzlich schätzen, ob Gelenke mehr oder weniger drehen als befohlen (braucht viele Haltungen)")
    args = a.parse_args()
    if args.simulieren:
        s = args.seite or "beide"
        messungen = simulieren(["rechts", "links"] if s == "beide" else [s])
    else:
        messungen = []
        for datei in args.messung:
            daten = json.load(open(datei, encoding="utf-8"))
            for m in daten["messungen"]:        # alte Dateien: Seite steht nur einmal oben
                m.setdefault("seite", args.seite if args.seite in ("rechts", "links") else daten.get("seite", "rechts"))
            messungen += daten["messungen"]
    print(f"{len(messungen)} Markerlagen: " + ", ".join(f"{s} {sum(m['seite'] == s for m in messungen)}"
                                                         for s in ("rechts", "links")))
    e = auswerten(messungen, args.skala)
    print(json.dumps(e, indent=1, ensure_ascii=False))
    if not args.simulieren:
        ziel = os.path.join(os.path.dirname(os.path.abspath(args.messung[0])), "ergebnis.json")
        json.dump(e, open(ziel, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
        print("gespeichert:", ziel)


if __name__ == "__main__":
    main()
