"""
pib_gelenke.py – Umrechnung zwischen Cerebra-Winkeln (echter pib) und dem Zwilling.

Abgleich am 03.12.2026 (rechter Arm, pib 4 Edu):
  - Die Nullstellung passt: Bei 0° steht der Oberarm waagerecht zur Seite, der
    Unterarm zeigt schräg nach oben, die Handfläche nach vorn – echt wie im Zwilling.
  - Einige Gelenke drehen im Zwilling andersherum. Die Vorzeichen unten stammen aus
    Einzeltests (jedes Gelenk +30°) und wurden mit einer ganzen Pose bestätigt.
  - Bestätigt mit der Grundpose (Cerebra: shoulder_vertical −90, shoulder_horizontal −90,
    elbow 55, Rest 0): Arm hängt fast gestreckt, Handfläche zum Körper – im Zwilling ebenso.
  - Ellbogen: Gestreckt ist der echte Arm bei ca. Cerebra +55…65°, im Zwilling bei −45°
    (Unterarm bei 0 dort 45° schräg hoch, echt eher 55–65°). Möglicher Versatz 10–20°,
    noch nicht eingerechnet – klärt die Marker-Kalibrierung.
  - Achtung Handgelenk: Am echten pib bewegt sich die Hand bis ca. ±30° kaum
    (Spiel in der Mechanik), sichtbar erst ab ca. 60°. Das ist hier NICHT
    eingerechnet – das klärt die Kalibrierung mit dem ArUco-Marker.

Gilt für die Cerebra-Einstellungen des Nutzers: alle Armmotoren −90…+90°,
rechts nur elbow_right invertiert, links shoulder_vertical_left und shoulder_horizontal_left. Wer dort etwas umstellt, muss die
Vorzeichen hier anpassen.
"""

import math

# Cerebra-Motorname -> (Gelenkname im Zwilling, Vorzeichen)
RECHTER_ARM = {
    "shoulder_vertical_right": ("shoulder_vertical_right", +1),
    "shoulder_horizontal_right": ("shoulder_horizontal_right", -1),
    "upper_arm_right_rotation": ("upper_arm_right", -1),
    "elbow_right": ("elbow_right", -1),           # in Cerebra invertiert
    "lower_arm_right_rotation": ("forearm_right", -1),
    "wrist_right": ("wrist_right", +1),
}


# Linker Arm (04.12.2026, am echten pib geprüft): Die Servos drehen links und rechts gleich herum; gespiegelt
# wird nur dort, wo ein Motor auf genau einer Seite in Cerebra invertiert ist.
#   - shoulder_vertical/horizontal: links invertiert, rechts nicht → gespiegelt (geprüft: sv −90 hängt, +30 vorn)
#   - elbow: rechts invertiert, links nicht → gespiegelt (Grundpose 55 wie rechts)
#   - upper_arm, lower_arm_rotation, wrist: auf keiner Seite invertiert → NICHT gespiegelt
#     (geprüft: mit gespiegelten Richtungen drehten Ober- und Unterarm falsch herum; wrist nach derselben Regel)
LINKER_ARM = {
    "shoulder_vertical_left": ("shoulder_vertical_left", -1),
    "shoulder_horizontal_left": ("shoulder_horizontal_left", +1),
    "upper_arm_left_rotation": ("upper_arm_left", -1),
    "elbow_left": ("elbow_left", -1),
    "lower_arm_left_rotation": ("forearm_left", -1),
    "wrist_left": ("wrist_left", -1),                              # nach der Regel, noch nicht einzeln getestet
}

# Grundpose in Cerebra-Grad (Arme hängen). Rechts bestätigt; links gleiche Werte (sv −90 bestätigt).
GRUNDPOSE = {
    "rechts": {"shoulder_vertical_right": -90, "shoulder_horizontal_right": -90, "upper_arm_right_rotation": 0,
               "elbow_right": 55, "lower_arm_right_rotation": 0, "wrist_right": 0},
    "links": {"shoulder_vertical_left": -90, "shoulder_horizontal_left": -90, "upper_arm_left_rotation": 0,
              "elbow_left": 55, "lower_arm_left_rotation": 0, "wrist_left": 0},
}


# Kopf: Cerebra-Motor -> (Gelenk im Zwilling, Vorzeichen). Neigen am 03.12. geprüft; Drehen aus der linken
# Kalibrierung vom 04.12. (eindeutig: Restfehler 7649 gegenüber ≥ 23895 mit der anderen Richtung).
KOPF = {
    "turn_head_motor": ("head_horizontal", -1),
    "tilt_forward_motor": ("head_vertical", +1),
}

BEIDE_ARME = {**RECHTER_ARM, **LINKER_ARM}
ARM = {"rechts": RECHTER_ARM, "links": LINKER_ARM}               # Motoren je Seite (Cerebra-Namen)
HANDFLAECHE = {"rechts": "urdf_palm_right", "links": "urdf_palm_left"}   # Bauteil im Zwilling


def cerebra_zu_zwilling(grad):
    """{Cerebra-Motor: Grad} -> {Zwilling-Gelenk: Radiant}  (beide Arme)"""
    return {BEIDE_ARME[m][0]: BEIDE_ARME[m][1] * math.radians(w) for m, w in grad.items()}


def zwilling_zu_cerebra(rad):
    """{Zwilling-Gelenk: Radiant} -> {Cerebra-Motor: Grad}  (beide Arme)"""
    rueck = {g: (m, v) for m, (g, v) in BEIDE_ARME.items()}
    return {rueck[g][0]: rueck[g][1] * math.degrees(w) for g, w in rad.items()}


if __name__ == "__main__":
    # Abgleich 1: Arm vorn-unten, Handfläche oben, Finger vorn
    abgleich_1 = {"shoulder_horizontal_right": -85, "shoulder_vertical_right": -52,
                  "upper_arm_right_rotation": 0, "elbow_right": 0,
                  "lower_arm_right_rotation": 83, "wrist_right": 59}
    for gelenk, w in cerebra_zu_zwilling(abgleich_1).items():
        print(f"{gelenk:28s} {math.degrees(w):6.1f}°")
