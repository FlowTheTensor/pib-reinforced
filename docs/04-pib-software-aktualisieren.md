# pib-Software aktualisieren (alte Installation → v0.7.19)

Erfahrungsbericht vom 06.12.2026: pib 4 Edu mit pib-backend **v0.6.0** (August 2026) auf **v0.7.19**
(November 2026) gebracht. Ein einfaches `update-pib` reicht dafür nicht – es hat rund drei Stunden
gedauert. Hier steht, was schiefging, warum, und wie es in der richtigen Reihenfolge klappt.

Ein frisch eingerichteter pib hat diese Probleme nicht. Sie entstehen nur beim Sprung von einer alten
Installation.

## Kurzfassung: so geht es in einem Rutsch

Alles auf dem Pi, per SSH, am besten in `tmux` (`tmux new -s update`). Bildlauf in tmux: Strg+b, dann `[`,
Pfeiltasten, `q` zum Beenden.

```bash
# 0. Welche Version läuft? (Code und Container können verschieden alt sein)
cd ~/app/pib-backend && git describe --tags
docker ps --format "{{.Names}}\t{{.Image}}\t{{.CreatedAt}}"

# 1. Sichern: Datenbank und alte Docker-Abbilder (zweiter Name, kostet keinen Platz)
cp ~/app/data/pibdata.db ~/pibdata-vor-update.db
for i in ros_motors flask_api multirepo-angular-app multirepo-rosbridge-ws; do docker tag $i $i:vor-update; done
#    Außerdem in Cerebra die Motoreinstellungen fotografieren (vor allem „invertieren“).

# 2. Code auf den aktuellen Stand – trotz umgeschriebener Git-Geschichte
cd ~/app/pib-backend && git status        # muss "working tree clean" melden
git fetch origin && git reset --hard origin/main
cd ~/app/cerebra && git status            # ebenso
git fetch origin && git reset --hard origin/main && git submodule update --init --recursive

# 3. Alte Container entfernen (alter Projektname "multirepo", belegen sonst Port 9090 usw.)
docker ps -a --format '{{.Names}}' | grep '^multirepo-' | xargs -r docker rm -f

# 4. Von Docker falsch angelegte Ordner/Rechte in /home/pib reparieren
[ -d ~/.local/bin/hermes ] && sudo rmdir ~/.local/bin/hermes
sudo chown -R pib:pib ~/.local ~/.hermes

# 5. Einrichtung neu – UNBEDINGT mit der richtigen Variante (Standard wäre pib5edu!)
bash ~/app/pib-backend/setup/setup-pib.sh --pib4edu

# 6. Prüfen, dann neu starten (rosbridge muss Port 9090 freigeben, sonst steuert Cerebra nichts)
docker port pib-backend-rosbridge-ws-1    # 9090/tcp -> 0.0.0.0:9090, sonst: docker compose up -d --force-recreate rosbridge-ws
cat /etc/pib_hardware_variant             # pib4edu
docker ps -a --format "{{.Names}}\t{{.Status}}"
sudo reboot
```

Beim ersten Start fährt pib langsam seine gespeicherte Startpose („Startup/Resting“) an – das war schon
in der alten Version so. Trotzdem in der Nähe des Schalters für die Servo-Spannung bleiben.

## Was schiefging und warum

### 1. `update-pib` brach still ab – isento hat die Git-Geschichte umgeschrieben

- Beobachtung: Ein Update im November schien durchgelaufen zu sein, der Code stand aber weiter auf
  v0.6.0 (`git describe --tags` → `v0.6.0-3-gd2945d45`). `git fetch` zeigte `main … (forced update)`.
- Ursache: isento hat die Versionsgeschichte nachträglich neu geschrieben (gleiche Commit-Nachrichten,
  andere Kennungen). `update-pib` holt den Code mit `git pull --ff-only` – das geht dann nicht und das
  Skript bricht mit „backend git pull error“ ab, bevor es etwas neu baut.
- Täuschend: Die Container hatten trotzdem ein neues Datum (26.10.). `docker ps` zeigt, wann ein
  Container *erzeugt* wurde, nicht wann sein Abbild gebaut wurde.
- Lösung: `git reset --hard origin/main` (nur wenn `git status` sauber ist – sonst gehen eigene
  Änderungen verloren). Eigene, nicht versionierte Dateien bleiben dabei erhalten.

### 2. Neue Version braucht Einrichtung außerhalb der Container

- Beobachtung: `update-pib` scheiterte mit
  `bind source path does not exist: /var/lib/pib-voice-egress/view`.
- Ursache: Seit August hat isento Dienste eingeführt, die auf dem Pi selbst eingerichtet werden
  (Sprachassistenz, Hermes-Agent, Netzwerkregeln, Hardware-Variante in `/etc/pib_hardware_variant`).
  Das erledigt nur `setup-pib.sh`, nicht `update-pib`.
- Lösung: `setup-pib.sh --pib4edu` erneut laufen lassen. **Ohne `--pib4edu` nimmt das Skript
  `pib5edu`** – der pib 5 hat andere Motoren (Feetech statt Tinkerforge).

### 3. Alte und neue Container gleichzeitig

- Beobachtung: `Bind for 0.0.0.0:9090 failed: port is already allocated`; neue Container nur „Created“.
- Ursache: Der Docker-Projektname hat sich geändert (`multirepo-…` → `pib-backend-…`). Die alten
  Container liefen weiter und belegten die Ports (9090 rosbridge usw.).
- Lösung: alte `multirepo-…`-Container entfernen (siehe Schritt 3). Die Abbilder bleiben.

### 4. Ordner und Dateien in /home/pib gehören root

- Beobachtung: `Permission denied` bei `~/.local/bin/f2py`, `~/.hermes/config.yaml` u. a.;
  „Install Hermes CLI“ scheiterte nach 3 Sekunden.
- Ursache: Fehlt die Quelle einer Docker-Einbindung, legt Docker an ihrer Stelle einen **leeren Ordner
  als root** an. So wurde `~/.local/bin/hermes` (eigentlich ein Programm) zu einem Ordner – schon im
  August durch die alte Version. Das Einrichtungsskript hält Hermes dann für installiert, die Prüfung
  scheitert; pib-sdk, pib_mcp_server und Marimo können nicht nach `~/.local` schreiben.
- Folgefehler: ohne Hermes kein `~/.hermes/hermes-agent` → ein Container lässt sich nicht bauen,
  Hermes-View-Dienst „read-only“, Sprachassistenz nicht gesund.
- Lösung: falschen Ordner löschen, Besitz zurück an pib (Schritt 4).

### 5. Nach dem Neustart: Schalter „motor current“ bleibt grau, nichts bewegt sich

- Beobachtung: In Cerebra lässt sich „motor current“ einschalten, der Schalter wird grau und bleibt so;
  die Motoren reagieren nicht.
- Ursache: Beim Hochfahren startete der Motor-Container vor der pib-API (Container `flask-app`). Seine
  Programme `relay_control` (Relais für die Motorspannung), `motor_control` (Bewegungsbefehle) und
  `rgb_button_control` holen beim Start die Platinen-IDs von der API, bekamen „Connection refused“ und
  stürzten ab („failed to load bricklets from pib-api“). Neu gestartet wurde nur `motor_current`.
- Prüfen: `docker logs --since 3m pib-backend-ros-motors-1 2>&1 | grep -iE "error|died|RELAY_CONTROL"`
- Lösung: `docker restart pib-backend-ros-motors-1` (wenn die API läuft). Danach „Now Running
  RELAY_CONTROL“. Das passiert nicht nur einmal, sondern **nach fast jedem Hochfahren** (auch am
  07.12., in Cerebra: „Error! SSR could not be set“). Dauerhafte Abhilfe: der Dienst `pib-motoren`
  (`bash ~/pib-reinforced/pi/motoren_dienst_einrichten.sh`), der das nach dem Booten prüft und den
  Motor-Container nur bei Bedarf neu startet. Die Meldung „0 adapters, 0 servo names mapped“ betrifft nur die Feetech-Motoren des
  pib 5 und ist beim pib 4 normal.

### 6. Cerebra kann pib nicht steuern: Port 9090 (rosbridge) nicht erreichbar

- Beobachtung: Schalter „motor current“ wird grau und springt nach dem Neuladen zurück; Posen fahren
  nicht. Das Relais per Befehl direkt im Container zu schalten klappt aber:
  `docker exec pib-backend-ros-motors-1 bash -lc "source /opt/ros/jazzy/setup.bash && source
  /app/ros2_ws/install/setup.bash && ros2 service call /set_solid_state_relay_state
  datatypes/srv/SetSolidStateRelay '{solid_state_relay_state: {turned_on: true}}'"`
- Ursache: Cerebra verbindet sich aus dem Browser mit `ws://<Adresse>:9090` (rosbridge). Der
  rosbridge-Container lief („Up“), aber Docker hatte seinen Port nicht freigegeben – er war beim ersten
  Lauf angelegt worden, als die alte rosbridge Port 9090 noch belegte, und später ohne Portfreigabe
  gestartet. `sudo ss -ltnp | grep 9090` zeigte nichts, vom PC: `Test-NetConnection pib.local -Port 9090`
  → `TcpTestSucceeded : False`. Im rosbridge-Protokoll nur die Gesundheitsprüfung alle 30 s, nie ein Browser.
- Lösung: `cd ~/app/pib-backend && docker compose up -d --force-recreate rosbridge-ws`, prüfen mit
  `docker port pib-backend-rosbridge-ws-1` (→ `9090/tcp -> 0.0.0.0:9090`). Klemmt noch mehr: alle neu
  anlegen mit `docker compose --profile all up -d --force-recreate`.

### 7. Was sich für eigene Programme ändert (v0.6.0 → v0.7.19)

- `/apply_joint_trajectory` erwartet **Radiant** statt Hundertstel Grad.
- Eine Nachricht kann alle Gelenke enthalten (Standard-`JointTrajectory`); die Antwort meldet jeden
  Motor einzeln. Fahrten mit Zeitplan (mehrere Wegpunkte mit `time_from_start`) fährt das Backend selbst
  weich ab (100 Hz).
- `/joint_states` liefert die befohlenen Stellungen.
- Das Häkchen „invertieren“ heißt jetzt `upper_endpoint` (`min`/`max`). Die Datenbank-Umstellung
  übernimmt die alte Richtung (invertiert → `min`). Trotzdem nach dem Update die Drehrichtungen prüfen.
- Neu auf dem Pi: lokale KI-Dienste (Whisper-Spracherkennung, ONNX-Modelle, Hermes-Agent, MCP-Server).
  Sie brauchen Speicherplatz: `df -h /` im Blick behalten.

## Aufräumen, wenn alles läuft

```bash
docker images | grep vor-update            # alte Abbilder
docker rmi ros_motors:vor-update flask_api:vor-update multirepo-angular-app:vor-update multirepo-rosbridge-ws:vor-update
rm ~/pibdata-vor-update.db                 # erst, wenn Cerebra mit allen Posen läuft
```
