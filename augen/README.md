# pib – Augen

Zwei Augen für pibs Gesichts-Bildschirm: weißer Hintergrund, Augäpfel mit Iris, Pupille und
Glanzpunkten (three.js), Iris in der Schulfarbe Rot. Blickwinkel in natürlichen Grenzen (seitlich ±25°,
oben 17°, unten 20°, weich begrenzt). Die Augen schauen auf einen Punkt im Raum, blinzeln von selbst, machen
kleine Mikrobewegungen und sehen sich um, wenn niemand da ist.

**Lider:** Ober- und Unterlid sind weiß wie der Bildschirm und gehen mit weichem Rand, leichtem Schatten und
feinem Lidstrich ins Auge über – die Augen wirken eingebettet (Mandelform) statt glubschig. Die Lider folgen
dem Blick (nach oben schauen hebt sie, nach unten senkt sie), blinzeln (manchmal doppelt) und zeigen
**Stimmungen**: neutral, freundlich, müde, skeptisch, erstaunt, angestrengt. Eine Quelle kann die Stimmung
vorgeben (Feld `"stimmung"` in `gesicht.json`) – so schaut pib bei der Kalibrierung angestrengt, erstaunt, wenn er
seine Hand findet, und skeptisch, wenn nicht. Die Iris läuft am Rand weich ins Weiß aus.
Gezeichnet wird das von einem kleinen Shader (`lidMaterial()` in `lider.js`) – gut zum Nachlesen, wie eine
Fläche Bildpunkt für Bildpunkt entscheidet, ob sie Lid oder offenes Auge ist. `lider.js` nutzt auch der
Viewer: Der digitale Zwilling zeigt auf seinem Bildschirm dieselben Lider und Stimmungen. Nachfolger von
[pib-eyes-facetrack](https://github.com/FlowTheTensor/pib-eyes-facetrack) (Pygame).

Ausprobieren: `python -m http.server 8000` im Repo-Ordner, dann `http://localhost:8000/augen/` –
die Augen folgen der Maus. Online: <https://flowthetensor.github.io/pib-reinforced/augen/>

| Taste | Wirkung |
| --- | --- |
| `E` oder Doppelklick | Einstellungen: Irisfarbe, Abstand, Größe, Höhe (werden im Browser gespeichert) |
| `B` | blinzeln |
| `1` … `5` | Stimmung: neutral, freundlich, müde, skeptisch, erstaunt (auch `?stimmung=muede`) |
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

## Auf dem pib: beim Hochfahren automatisch

Einmal auf dem Pi im Repo-Ordner ausführen:

```bash
cd ~/pib-reinforced && bash augen/kiosk_einrichten.sh
```

Das Skript richtet den Webserver-Dienst `pib-viewer` (Port 8000, liefert Augen und Viewer aus dem
Repo-Ordner, braucht kein Internet) ein, falls er fehlt, und legt einen Autostart an. Nach jedem
Hochfahren öffnen sich die Augen dann im Vollbild auf pibs Bildschirm – mit zwei Blickquellen:

- **Port 8080** – während der Kalibrierung (`kalibrierung_aufnehmen.py`) oder mit `marker_live.py`:
  Die Augen schauen auf die Hand mit dem Marker.
- **Port 8081** – mit `kamera/personen_folgen.py`: Die Augen schauen auf die nächste Person.
- Läuft keins von beiden oder sieht die Kamera niemanden, sehen sich die Augen in Ruhe um.

Die Kameraskripte startest du wie gewohnt per SSH; die Augen merken von selbst, wenn eine Quelle da
ist. Rückgängig: `rm ~/.config/autostart/pib-augen.desktop`.

Von Hand öffnen geht auch (mehrere Quellen mit Komma, die erste, die jemanden sieht, zählt):

```bash
chromium-browser --kiosk --noerrdialogs "http://localhost:8000/augen/?quelle=http://localhost:8080/gesicht.json,http://localhost:8081/gesicht.json"
```

Im Viewer (`viewer/`) zeigt pibs Bildschirm dieselben Augen; dort folgen sie dem Mauszeiger.

In der Browser-Konsole: `augen.stimmungSetzen("freundlich")`, `augen.lidFest = 0` (Augen zu, z. B. „pib schläft“),
`augen.lidFest = null` (wieder normal blinzeln).
