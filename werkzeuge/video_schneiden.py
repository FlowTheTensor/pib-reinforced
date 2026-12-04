"""Beschriftet die Einzelbilder und baut daraus ein MP4 (Titel, Übergaben, Abspann)."""
# Aufruf: video_schneiden.py <bildordner> <ausgabeordner> <video.mp4>
import json, os, subprocess, sys
from PIL import Image, ImageDraw, ImageFont

ein, aus, video = sys.argv[1], sys.argv[2], sys.argv[3]
os.makedirs(aus, exist_ok=True)
meta = json.load(open(f"{ein}/meta.json"))
ROT, DUNKEL, WEISS = (200, 16, 46), (21, 33, 45), (255, 255, 255)
F = "/usr/share/fonts/truetype/dejavu/DejaVuSans"
gross, mittel, klein = ImageFont.truetype(F + "-Bold.ttf", 46), ImageFont.truetype(F + "-Bold.ttf", 28), ImageFont.truetype(F + ".ttf", 24)
laeufe = max(m["lauf"] for m in meta)
ergebnisse = {m["lauf"]: m["phase"][5:] for m in meta if m["phase"].startswith("ende_")}
TEXT = {"start": "Mensch hält den Würfel hin", "mensch": "pib greift zu – der Mensch hält noch",
        "gehalten": "Mensch hat losgelassen – pib hält den Würfel",
        "ende_erfolg": "Geschafft: 3 Sekunden gehalten", "ende_gefallen": "Würfel heruntergefallen",
        "ende_kollision": "Abbruch: Hand stößt an den Körper", "ende_zeit": "Zeit abgelaufen"}
n = 0
def speichern(bild):
    global n
    bild.save(f"{aus}/b{n:05d}.jpg", quality=92); n += 1

def karte(zeilen, dauer_bilder):
    b = Image.new("RGB", (1280, 720), (247, 245, 240)); d = ImageDraw.Draw(b)
    d.rectangle([0, 0, 1280, 12], fill=ROT)
    y = (720 - sum(f.size + 28 for _, f, _ in zeilen)) / 2
    for text, font, farbe in zeilen:
        w = d.textlength(text, font=font); d.text(((1280 - w) / 2, y), text, font=font, fill=farbe); y += font.size + 28
    for _ in range(dauer_bilder): speichern(b)

karte([("pib lernt die Übergabe", gross, DUNKEL),
       ("Reinforcement Learning im Webots-Zwilling · 200.000 Übungsschritte", klein, DUNKEL),
       ("Der Arm hängt unter seinem Gewicht durch, die Servos haben Spiel.", klein, (82, 99, 116)),
       ("pib kennt seine echten Gelenkwinkel nicht – er sieht nur Hand und Würfel.", klein, (82, 99, 116))], 70)

for m in meta:
    b = Image.open(f"{ein}/b{m['bild']:05d}.jpg").convert("RGB"); d = ImageDraw.Draw(b, "RGBA")
    erg = m["phase"][5:] if m["phase"].startswith("ende_") else None
    farbe = (30, 140, 70) if erg == "erfolg" else ROT if erg else DUNKEL
    d.rectangle([24, 24, 700, 116], fill=(255, 255, 255, 225)); d.rectangle([24, 24, 32, 116], fill=ROT)
    d.text((48, 32), f"Übergabe {m['lauf']} von {laeufe}", font=mittel, fill=ROT)
    d.text((48, 74), TEXT[m["phase"]], font=klein, fill=farbe)
    d.rectangle([24, 600, 700, 696], fill=(255, 255, 255, 225))
    d.text((44, 610), f"Arm hängt {m['durchhang_cm']:.1f} cm durch – pib gleicht das aus".replace(".", ","), font=klein, fill=DUNKEL)
    d.text((44, 652), "Griff", font=klein, fill=DUNKEL)
    d.rectangle([120, 658, 420, 680], outline=DUNKEL, width=2); d.rectangle([122, 660, 122 + int(296 * m["griff"]), 678], fill=ROT)
    d.text((436, 652), f"{round(m['griff'] * 100)} %", font=klein, fill=DUNKEL)
    speichern(b)

erfolg = sum(1 for e in ergebnisse.values() if e == "erfolg")
karte([(f"{erfolg} von {laeufe} Übergaben geschafft", gross, DUNKEL),
       ("Gelernt mit SAC (stable-baselines3) in 200.000 Schritten (≈ 1,7 Stunden)", klein, DUNKEL),
       ("Nächster Schritt: Übertragung auf den echten pib", klein, ROT)], 70)
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", "125/8", "-i", f"{aus}/b%05d.jpg",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-r", "30",
                "-movflags", "+faststart", video], check=True)
print("Bilder:", n, "Ergebnisse:", ergebnisse)
