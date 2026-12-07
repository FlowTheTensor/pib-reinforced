#!/usr/bin/env bash
# motoren_nach_start.sh – repariert nach dem Hochfahren den Motor-Container des pib-backend (v0.7.x).
#
# Problem: Beim Booten startet der Motor-Container oft vor der pib-API (flask-app). Seine Programme
# relay_control (Relais = Motorstrom), motor_control und rgb_button_control holen beim Start die
# Platinen-IDs von der API, bekommen „Connection refused“ und stürzen ab. Folge in Cerebra:
# „Error! SSR could not be set“ beim Schalter „motor current“.
#
# Ablauf: warten, bis API und Motor-Container laufen → im Protokoll des Motor-Containers nachsehen,
# ob relay_control läuft → wenn nicht: Motor-Container einmal neu starten (dann ist die API ja da).
# Läuft alles, wird nichts angefasst. Wird beim Booten vom Dienst pib-motoren ausgeführt
# (einrichten: pi/motoren_dienst_einrichten.sh), lässt sich aber auch jederzeit von Hand starten.

set -u
WARTEN_MAX=${WARTEN_MAX:-300}     # so lange höchstens auf die Container warten (Sekunden)
API_URL=${API_URL:-http://localhost:5000/}

log() { echo "[pib-motoren] $*"; }
name_von() { docker ps --format '{{.Names}}' | grep -m1 -- "$1"; }

# 1. Warten, bis beide Container laufen
start=$(date +%s)
while :; do
  MOTOREN=$(name_von ros-motors); API=$(name_von flask-app)
  [ -n "$MOTOREN" ] && [ -n "$API" ] && break
  if [ $(( $(date +%s) - start )) -gt "$WARTEN_MAX" ]; then
    log "Container nicht gefunden (ros-motors: '${MOTOREN:-}', flask-app: '${API:-}') – gebe auf."
    exit 1
  fi
  sleep 3
done
log "Container: $MOTOREN, $API"

# 2. Warten, bis die API antwortet (jede HTTP-Antwort zählt, auch 404) oder Docker sie „healthy“ meldet
while :; do
  code=$(curl -s -o /dev/null -m 3 -w '%{http_code}' "$API_URL" || true)
  gesund=$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$API" 2>/dev/null)
  if [ "${code:-000}" != "000" ] || [ "$gesund" = "healthy" ]; then
    log "API bereit (HTTP $code${gesund:+, $gesund})"
    break
  fi
  if [ $(( $(date +%s) - start )) -gt "$WARTEN_MAX" ]; then
    log "API antwortet nicht – starte den Motor-Container trotzdem neu."
    break
  fi
  sleep 3
done

# 3. Dem Motor-Container Zeit geben, seine Programme zu starten, dann das Protokoll seit dem Start prüfen
sleep 15
seit=$(docker inspect -f '{{.State.StartedAt}}' "$MOTOREN")
protokoll=$(docker logs --since "$seit" "$MOTOREN" 2>&1)
if echo "$protokoll" | grep -q "Now Running RELAY_CONTROL" \
   && ! echo "$protokoll" | grep -qi "failed to load bricklets"; then
  log "relay_control läuft – nichts zu tun."
  exit 0
fi
log "relay_control läuft nicht (Motor-Container startete vor der API) – starte $MOTOREN neu."
docker restart "$MOTOREN" > /dev/null
sleep 20
if docker logs --since 30s "$MOTOREN" 2>&1 | grep -q "Now Running RELAY_CONTROL"; then
  log "Fertig: relay_control läuft, „motor current“ lässt sich in Cerebra einschalten."
else
  log "Neu gestartet, aber „Now Running RELAY_CONTROL“ nicht gesehen – bitte prüfen:"
  log "  docker logs --tail 40 $MOTOREN"
fi
