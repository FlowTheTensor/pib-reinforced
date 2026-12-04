"""Exportiert das Steuer-Netz (Actor) eines trainierten SAC-Modells für den Viewer.

Aufruf:  python werkzeuge/netz_exportieren.py checkpoints/cloudtest_200000.zip
Ergebnis: viewer/modell/uebergabe_netz.json

Das Netz ist klein: 23 Eingänge → 256 → 256 → 7 Ausgänge (ReLU dazwischen, tanh am Ende).
Der Viewer rechnet es selbst nach (ohne Bibliothek), siehe viewer/uebergabe.js.
Gewichte als Float32 in Base64 (kleiner als Zahlenlisten), Zeilen = Ausgänge.
"""
import base64, json, os, sys
import numpy as np
from stable_baselines3 import SAC

HIER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pfad = sys.argv[1]
actor = SAC.load(pfad, device="cpu").policy.actor
schichten = [actor.latent_pi[0], actor.latent_pi[2], actor.mu]

def b64(t):
    return base64.b64encode(t.detach().numpy().astype("<f4").tobytes()).decode()

# Prüfwert: gleiche Eingabe im Viewer muss dieselbe Aktion ergeben
probe = np.linspace(-1, 1, 23).astype(np.float32)
aktion, _ = SAC.load(pfad, device="cpu").predict(probe, deterministic=True)

netz = {"quelle": os.path.basename(pfad),
        "schichten": [{"eingaenge": s.in_features, "ausgaenge": s.out_features, "W": b64(s.weight), "b": b64(s.bias)}
                      for s in schichten],
        "probe": {"eingabe": probe.tolist(), "aktion": [round(float(a), 6) for a in aktion]}}
ziel = os.path.join(HIER, "viewer", "modell", "uebergabe_netz.json")
json.dump(netz, open(ziel, "w"))
print(ziel, os.path.getsize(ziel) // 1024, "KB, Probe-Aktion", netz["probe"]["aktion"])
