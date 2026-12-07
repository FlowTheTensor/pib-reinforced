# pi/ – Dienste für den Raspberry Pi am pib

## pib-motoren: Motorstrom nach dem Hochfahren

**Problem:** Bei pib-backend v0.7.x startet der Motor-Container (`pib-backend-ros-motors-1`) beim Booten
oft vor der pib-API (`pib-backend-flask-app-1`). Seine Programme `relay_control` (Relais für den
Motorstrom), `motor_control` und `rgb_button_control` holen beim Start die Platinen-IDs von der API,
bekommen keine Antwort und stürzen ab. In Cerebra erscheint beim Schalter „motor current“:
**„Error! SSR could not be set“** (SSR = Solid State Relay, das Relais für den Motorstrom).

**Lösung:** `motoren_nach_start.sh` wartet nach dem Hochfahren, bis beide Container laufen und die API
antwortet, sieht im Protokoll des Motor-Containers nach, ob `relay_control` läuft („Now Running
RELAY_CONTROL“), und startet den Motor-Container **nur dann** einmal neu, wenn nicht.

Einrichten (einmal):

```bash
bash ~/pib-reinforced/pi/motoren_dienst_einrichten.sh
```

| Was | Befehl |
|---|---|
| jetzt gleich ausführen | `sudo systemctl start pib-motoren` |
| was er beim letzten Booten getan hat | `journalctl -u pib-motoren -b --no-pager` |
| von Hand, ohne Dienst | `docker restart pib-backend-ros-motors-1` |
| Dienst entfernen | `sudo systemctl disable --now pib-motoren && sudo rm /etc/systemd/system/pib-motoren.service` |

Der Dienst ist ein einmaliger Lauf (`Type=oneshot`) nach `docker.service`, wartet höchstens 5 Minuten
auf die Container und braucht Docker-Rechte (läuft als root). Hintergrund: Abschnitt 5 in
[docs/04-pib-software-aktualisieren.md](../docs/04-pib-software-aktualisieren.md).
