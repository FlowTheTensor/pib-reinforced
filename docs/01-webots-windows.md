# 1. Webots unter Windows installieren

## Voraussetzungen

- Windows 10 oder 11 (64 Bit)
- Grafikkarte mit OpenGL 3.3, empfohlen NVIDIA (getestet: Quadro P1000)
- ca. 2 GB für Webots, ca. 3 GB für Python-Pakete (PyTorch)

## Webots

1. Von der [Webots-Release-Seite](https://github.com/cyberbotics/webots/releases) die
   Version **R2025a** für Windows herunterladen. Das pib-Paket ist auf R2025a ausgelegt.
2. In den Standardordner `C:\Program Files\Webots` installieren.
3. Beim ersten Start fragt die Windows-Firewall, ob Webots ins Netzwerk darf:
   **Zulassen** (privates Netzwerk). Wird das weggeklickt, legt Windows eine
   Block-Regel an, die später externe Controller blockiert. Prüfen in PowerShell:
   ```powershell
   Get-NetFirewallRule | Where-Object DisplayName -like "*ebots*" | Format-Table DisplayName, Direction, Action, Enabled
   ```

Hinweis: Webots öffnet beim Start die zuletzt geladene Welt. Eine alte pib-Welt mit
`controller "void"` bewegt sich nicht – das ist kein Fehler, dort fehlt nur der Controller.

## Python

1. Python 3.10 oder neuer von [python.org](https://www.python.org) installieren,
   beim Installer **„Add python.exe to PATH“** anhaken.
2. Prüfen: `python --version`

## Controller-Starter finden

Externe Controller (unsere Python-Skripte) werden mit `webots-controller.exe` gestartet:
```
where /r "C:\Program Files\Webots" webots-controller.exe
```
In **PowerShell** braucht ein Programmpfad in Anführungszeichen ein `&` davor,
sonst kommt „Unerwartetes Token“:
```powershell
& "C:\Program Files\Webots\msys64\mingw64\bin\webots-controller.exe" --robot-name=pib rl\test_umgebung.py
```
Bequem in PowerShell: `$WC = "<gefundener Pfad>"`, danach `& $WC --robot-name=pib rl\test_umgebung.py`.

Den Pfad merken, in den weiteren Anleitungen heißt er `WC`. In der Eingabeaufforderung (cmd):
```
set WC="<gefundener Pfad>"
```

Weiter mit [2. pib-Simulation mit ROS 2](02-pib-simulation-ros2-wsl.md) oder direkt mit
[3. Reinforcement Learning](03-reinforcement-learning.md).
