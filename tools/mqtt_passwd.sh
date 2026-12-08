#!/usr/bin/env bash
# Create/update an MQTT user in mosquitto/config/passwd.
# Usage: tools/mqtt_passwd.sh <username> <password>
set -euo pipefail
cd "$(dirname "$0")/.."
user="${1:?username}"; pass="${2:?password}"
touch mosquitto/config/passwd
docker run --rm -v "$PWD/mosquitto/config:/mosquitto/config" eclipse-mosquitto:2 \
  sh -c "mosquitto_passwd -b /mosquitto/config/passwd '$user' '$pass' && chown mosquitto:mosquitto /mosquitto/config/passwd && chmod 0700 /mosquitto/config/passwd"
echo "User '$user' saved. Restart the broker: docker compose restart mosquitto"
