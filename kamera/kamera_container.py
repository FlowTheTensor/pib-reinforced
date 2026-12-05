"""kamera_container.py – gibt die OAK-Kamera für unsere Skripte frei.

Die OAK kann immer nur ein Programm gleichzeitig benutzen. Auf pib belegt sie normalerweise der
isento-Container (für Cerebra). Unsere Kameraskripte halten ihn deshalb beim Start an und starten
ihn beim Beenden wieder – auch nach Strg+C, Abbruch der SSH-Verbindung oder einem Fehler.
Nur wenn er vorher lief, wird er danach wieder gestartet.

Verwendung:  kamera_freigeben()          # am Anfang des Skripts, vor dem Öffnen der Kamera
Mit --container "" lässt sich das abschalten.
"""
import atexit
import shutil
import signal
import subprocess
import sys
import time

STANDARD = "multirepo-ros-camera-1"


def _docker(*argumente):
    return subprocess.run(["docker", *argumente], capture_output=True, text=True)


def kamera_freigeben(name=STANDARD):
    if not name:
        return
    if not shutil.which("docker"):
        print("Hinweis: docker nicht gefunden – Kamera-Container wird nicht angehalten.")
        return
    r = _docker("ps", "-q", "--filter", f"name=^{name}$")
    if r.returncode != 0:
        print(f"Hinweis: docker ps geht nicht ({r.stderr.strip()}).\n"
              "  Rechte fehlen? Einmalig: sudo usermod -aG docker $USER  (danach neu anmelden)")
        return
    if not r.stdout.strip():
        return                                        # läuft nicht – nichts zu tun
    print(f"Kamera-Container {name} wird angehalten (die OAK kann nur ein Programm gleichzeitig nutzen) …")
    _docker("stop", name)
    time.sleep(2)                                     # Kamera ein wenig Zeit geben, frei zu werden

    def wieder_starten():
        print(f"Kamera-Container {name} wird wieder gestartet …")
        _docker("start", name)

    atexit.register(wieder_starten)
    # Auch bei kill oder abgebrochener SSH-Verbindung ordentlich beenden (dann läuft atexit)
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda *_: sys.exit(0))
