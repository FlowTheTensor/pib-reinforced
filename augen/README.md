# pib – Augen

Zwei Augen für pibs Gesichts-Bildschirm: weißer Hintergrund, Augäpfel mit Iris, Pupille und
Glanzpunkten (three.js), Iris in der Schulfarbe Rot. Blickwinkel in natürlichen Grenzen (seitlich ±25°,
oben 17°, unten 20°, weich begrenzt). Die Augen schauen auf einen Punkt im Raum, blinzeln von selbst, machen
kleine Mikrobewegungen und sehen sich um, wenn niemand da ist. Nachfolger von
[pib-eyes-facetrack](https://github.com/FlowTheTensor/pib-eyes-facetrack) (Pygame).

Ausprobieren: `python -m http.server 8000` im Repo-Ordner, dann `http://localhost:8000/augen/` –
die Augen folgen der Maus. Online: <https://flowthetensor.github.io/pib-reinforced/augen/>

| Taste | Wirkung |
| --- | --- |
| `E` oder Doppelklick | Einstellungen: Irisfarbe, Abstand, Größe, Höhe (werden im Browser gespeichert) |
| `B` | blinzeln |
| `F` | Vollbild |

## Wohin die Augen schauen

1. **Gesichtsquelle** (Kamera): `http://…/augen/?quelle=http://localhost:8080/gesicht.json`
   Die Seite fragt die Adresse ca. 15-mal pro Sekunde ab und erwartet
   ```json
   {"gesicht": {"u": -0.2, "v": 0.1, "abstand_m": 1.3}}
   ```
   oder `{"gesicht": null}`. `u`, `v` = Lage im Kamerabild von −1 bis 1 (u nach rechts, v nach oben),
   `abstand_m` = Entfernung (optional, z. B. aus der Tiefe der OAK-D). Mit Entfernung schielen die
   Augen bei nahen Personen leicht nach innen – wie echte Augen.
2. **Maus oder Finger**, solange keine Gesichtsquelle etwas meldet.
3. **Niemand da** (4 s ohne Meldung): ruhiges Umsehen.

## Auf dem pib

Die Seite läuft im Browser auf dem Raspberry Pi und braucht kein Internet (three.js liegt in
`viewer/lib/`). Der Webserver läuft im Repo-Ordner `~/pib-reinforced` (wie beim Viewer, siehe
`viewer/README.md`), dann im Vollbild öffnen:

```bash
chromium-browser --kiosk --noerrdialogs --disable-infobars http://localhost:8000/augen/
```

Die Kamera-Seite liefert `kamera/personen_folgen.py` (Personenerkennung auf der OAK-D, Port 8081):

```bash
chromium-browser --kiosk --noerrdialogs "http://localhost:8000/augen/?quelle=http://localhost:8081/gesicht.json"
```

**Während der Kalibrierung** schauen die Augen auf die Hand mit dem Marker. `kalibrierung_aufnehmen.py`
(und `marker_live.py`) liefern dafür auf Port 8080 ebenfalls `/gesicht.json` – nur ist das „Gesicht“ hier
der Marker auf dem Handrücken:

```bash
chromium-browser --kiosk --noerrdialogs "http://localhost:8000/augen/?quelle=http://localhost:8080/gesicht.json"
```
Ist der Marker länger als 2 Sekunden nicht zu sehen, sehen sich die Augen wieder um.

Im Viewer (`viewer/`) zeigt pibs Bildschirm dieselben Augen; dort folgen sie dem Mauszeiger.
