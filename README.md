# ESP32 Home Hub

Switch the lights, fans and sockets in your house from a web app, by voice (English, Hindi or Hinglish)
or from the existing wall switches. ESP32 boards drive the relays; an ordinary Ubuntu PC runs everything
else. Nothing goes through the cloud.

| | |
|---|---|
| ![Home](docs/screenshots/home.png) | ![Energy](docs/screenshots/energy.png) |
| ![Setup](docs/screenshots/setup.png) | ![Voice](docs/screenshots/voice.png) |

## Features

- **Control** every device from a web app that works on phones. Changes show up live on every open screen.
- **Voice, offline.** Say "hey buddy", then "bedroom ka pankha band karo" or "turn off all lights".
  Replies come back in the language you used.
- **Wall switches keep working** when the PC or Wi-Fi is down, because the board handles them itself.
- **Setup from the browser.** New boards appear on their own. Name each channel and pick its room, type
  and wattage. No code or config files to edit.
- **Energy tracking.** Run time, switch-ons, estimated kWh and cost per device, room and type, with
  charts, an on/off timeline and a usage heatmap.
- **Reports** as PDF or CSV for any date range, plus a full activity log of what was switched and from where.
- **Alexa and Google Home** bridges are included and switched off, ready for when you get one.

## How it works

```
 PC microphone ─► wake word → Whisper → intent ─┐
 Web app / REST API  (http://<pc>:8123) ────────┼─► Hub (Python) ◄─► Mosquitto ◄─ Wi-Fi ─► ESP32 + 8 relays
 Alexa (local Hue emulation) / Google Home ─────┘    SQLite history    (Docker)              + wall switches
```

The hub and the boards talk over MQTT. Each board publishes the state of its relays and accepts
`ON`/`OFF`/`TOGGLE` commands. The hub keeps the device list, records every change in SQLite and serves
the web app. Every board runs the same firmware and is configured from a phone the first time it powers up.

## What you need

- A PC running Ubuntu 22.04 or newer, with Docker, Python 3.10+ and Node 18+. A USB microphone if you
  want voice.
- One ESP32 dev board per 8 loads (ESP32-WROOM DevKit or similar).
- An 8-channel 5 V relay module with opto-isolation and a JD-VCC jumper, rated 10 A / 250 V.
- A separate 5 V, 1 A+ supply for the relay coils.

## Setup

### 1. MQTT broker

```bash
./tools/mqtt_passwd.sh hub   '<hub-password>'     # used by the hub
./tools/mqtt_passwd.sh esp32 '<board-password>'   # used by every board
docker compose up -d
```

Give the PC a fixed IP address (a DHCP reservation in your router), because the boards connect to it.

### 2. Hub

```bash
sudo apt install libportaudio2 espeak-ng
cd hub
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt -r requirements-voice.txt
../tools/download_models.sh        # voices for spoken replies + the wake-phrase model
```

Put the hub's broker password in `config/secrets.yaml`. That file is git-ignored and overrides `config/settings.yaml`:

```yaml
mqtt:
  password: "<hub-password>"
```

### 3. Web app

```bash
cd ui && npm install && npm run build      # the hub serves ui/dist
```

### 4. Run

```bash
cd hub
.venv/bin/python -m smarthome              # add --no-voice to run without the microphone
```

Open <http://localhost:8123>, or `http://<pc-ip>:8123` from a phone on the same network. The first start
imports the example rooms and devices from `config/devices.yaml`. After that, you edit everything in
the app.

> If you use ROS (or anything else that sets `PYTHONPATH`), run the hub as
> `env -u PYTHONPATH .venv/bin/python -m smarthome` so those packages don't leak in.

### 5. Try it without hardware

```bash
cd hub
.venv/bin/python ../tools/fake_node.py esp32-01 --user esp32 --password '<board-password>'
```

This behaves like a real board with 8 channels. Switch devices in the app and watch the terminal. To
simulate flipping a wall switch, type its channel number and press Enter.

### 6. Flash a board

```bash
pip install platformio
cd firmware/esp32-relay
pio run -e usb -t upload
```

1. Power the board and join the Wi-Fi network **SmartHome-Setup** from your phone. A setup page opens.
   If it doesn't, go to `192.168.4.1`.
2. Choose your home Wi-Fi and fill in the hub's IP address, port `1883`, user `esp32` and its password.
   The board ID defaults to `esp32-xxxxxx`, taken from the chip. Use `esp32-01` for the first board if
   you want it to pick up the example devices.
3. The board restarts and shows up under **Setup → Boards**. Give each channel a name, room, type and
   wattage. The power button on a channel switches it, which helps you find which bulb is which.

Holding **BOOT** for 5 seconds clears the board's settings and brings the setup network back. Later
updates can go over Wi-Fi: set `upload_port` in `platformio.ini` to the board's IP and run
`pio run -e ota -t upload`.

### 7. Start on boot

```bash
mkdir -p ~/.config/systemd/user && cp deploy/smarthome.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now smarthome
sudo loginctl enable-linger $USER          # keep running when logged out
journalctl --user -u smarthome -f          # logs
```

The broker container restarts on its own.

## Wiring

| Relay | ESP32 GPIO | Wall switch (optional, other side to GND) |
|---|---|---|
| IN1 | 16 | 32 |
| IN2 | 17 | 33 |
| IN3 | 18 | 26 |
| IN4 | 19 | 27 |
| IN5 | 21 | 14 |
| IN6 | 22 | 13 |
| IN7 | 23 | 4 |
| IN8 | 25 | 5 |

- Relay module **VCC → ESP32 3.3 V** and **GND → ESP32 GND**. This is the opto-coupler (logic) side.
- Remove the **JD-VCC jumper** and power **JD-VCC / GND** from the separate 5 V supply. The coils are
  then isolated from the ESP32.
- Wall switches are low-voltage contacts between a GPIO and GND. Don't wire the existing mains switches
  to the board. Use separate low-voltage switches or push buttons, and set `SWITCH_MODE` in
  `firmware/esp32-relay/include/config.h` to match. If nothing is connected, set `ENABLE_SWITCHES false`.
- Most modules switch on when the input is pulled low (`RELAY_ACTIVE_LOW true`). If yours works the
  other way round, change it in `config.h`.

**Mains safety.** Each relay breaks the live (phase) wire of one load. Keep loads well under the relay
rating, and don't use these relays for heaters, geysers or ACs. A relay can turn a fan on or off but
can't change its speed. Put everything in a closed enclosure with a fuse. Test with an LED or a single
bulb first, and have an electrician make the final connection to your switchboard.

## Voice

Say **"hey buddy"**. It answers "हाँ जी?" (or "Yes?"). Then say the command:

```
turn off the bedroom fan             bedroom ka pankha band karo
hall ki light on kar do              सब लाइट बंद करो
turn on the hall light and the fan   kitchen ki batti jala do
is the kitchen light on?             isko band karo      (follow-up: acts on the last device)
```

The parser copes with:
- common speech-to-text slips ("bandkardo", "turn of the light", "bad room")
- room nicknames ("living room" for the hall)
- Hindi words it hasn't seen before

Instead of saying the wake phrase, you can tap **Talk** in the web app or type a command on the Home page.

Everything runs locally:
- [Vosk](https://alphacephei.com/vosk/) listens for the wake phrase.
- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) turns speech into text.
- [Piper](https://github.com/rhasspy/piper) speaks the replies.

Settings live under `voice:` in `config/settings.yaml`:

| Setting | Default | |
|---|---|---|
| `wake_word` | `hey buddy` | Any short phrase, no training needed. Also accepts openWakeWord models (`hey_jarvis`, `alexa`, …). |
| `stt_model` | `small` | `base` is about 3× faster on CPU but less reliable for Hindi. |
| `stt_device` | `cpu` | `cuda` for an NVIDIA GPU with free memory (needs the CUDA 12 cuBLAS and cuDNN libraries). |
| `end_silence_ms` | `700` | How long a pause ends a command. |
| `input_device` | system default | List microphones with `python -m smarthome.voice.check --list`. |
| `tts.voice_model_hi` | `hi_IN-pratham-medium` | Hindi reply voice. `hi_IN-priyamvada-medium` is a female alternative. |

Add the words you actually use for a device ("pankha", "tubelight", "बड़ी लाइट") under **Other names**
when you edit it in Setup.

## Energy and reports

Energy is estimated as rated watts × time on. Set each device's wattage in Setup and your tariff per kWh
under **Setup → Home**. The hub writes a heartbeat to the database, so on-time isn't over-counted if the
PC loses power.

- **Energy:** totals, energy per day by room, run time per device, share by device type, a per-room
  table, an on/off timeline and a weekday × hour heatmap.
- **Activity:** every switch with its time and source (app, voice, wall switch, Alexa, Google).
- **Reports:** a PDF summary with charts and tables, a summary CSV and the raw activity CSV.

History is kept in `data/smarthome.db` (SQLite). To back it up, copy that file while the hub is stopped.

## Alexa (optional, local)

The hub can pose as a Philips Hue bridge on your network, the same approach as Home Assistant's
`emulated_hue`. An Echo then finds your devices without a skill or cloud account.

1. Set `bridges.alexa_hue.enabled: true` in `config/settings.yaml`.
2. Allow the hub to bind port 80:
   ```bash
   echo 'net.ipv4.ip_unprivileged_port_start=80' | sudo tee /etc/sysctl.d/99-smarthome.conf
   sudo sysctl --system
   ```
3. Restart the hub and say "Alexa, discover devices".

## Google Home (optional)

Google only calls public HTTPS endpoints, so this one needs a tunnel. Expose **only** `/api/google/*`,
never the whole app.

1. Run a [Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/)
   to `http://localhost:8123`, with an ingress rule limited to `/api/google/`.
2. In the [Google Home Developer Console](https://console.home.google.com/), create a cloud-to-cloud
   integration:
   - fulfillment URL `https://<tunnel>/api/google/fulfillment`
   - authorization URL `https://<tunnel>/api/google/oauth/authorize`
   - token URL `https://<tunnel>/api/google/oauth/token`
3. Under `bridges.google_home`:
   - put `project_id` and `client_id` in `settings.yaml`, and set `enabled: true`
   - put `client_secret` and a `link_pin` in `secrets.yaml`
4. In the Google Home app, go to *Add device → Works with Google →* your project, then enter the PIN.

## Configuration files

| File | Purpose |
|---|---|
| `config/settings.yaml` | Broker address, API port, voice and bridge settings. Safe to commit. |
| `config/secrets.yaml` | Passwords and keys, merged over `settings.yaml`. Git-ignored. |
| `config/devices.yaml` | Example rooms and devices, imported once on first start. |
| `data/smarthome.db` | Devices, rooms, boards, settings and the full on/off history. Git-ignored. |

The environment variables `SMARTHOME_MQTT_PASSWORD`, `SMARTHOME_GOOGLE_CLIENT_SECRET` and
`SMARTHOME_GOOGLE_LINK_PIN` override both files.

## MQTT topics

```
home/<board>/relay/<n>/set     ON | OFF | TOGGLE         hub → board
home/<board>/relay/<n>/state   ON | OFF (retained)       board → hub
home/<board>/status            online | offline (LWT)
home/<board>/info              {"ip", "rssi", "fw", "channels", ...} every 30 s
home/<board>/cmd               sync                      board republishes all states
```

To watch the traffic:
`docker exec -it smarthome-mqtt mosquitto_sub -u hub -P '<hub-password>' -t 'home/#' -v`

## HTTP API

Interactive docs are at `http://<pc>:8123/docs`. The main endpoints:

| Endpoint | |
|---|---|
| `GET /api/devices` | Devices and their current state |
| `POST /api/devices/{id}` | `{"action": "on" \| "off" \| "toggle"}` |
| `POST /api/command` | `{"text": "bedroom ka pankha band karo"}`, same parser as voice |
| `POST /api/voice/listen` | Listen for one command without the wake phrase |
| `/api/config/devices`, `/api/config/rooms`, `/api/nodes` | Setup (create, edit, delete) |
| `GET /api/stats/summary`, `/timeseries`, `/timeline` | Monitoring; `start` and `end` in epoch seconds |
| `GET /api/reports/summary.pdf`, `summary.csv`, `events.csv` | Reports |
| `WS /api/ws` | Live device, board and voice events |

## Development

```bash
cd hub && .venv/bin/pip install -r requirements-dev.txt && .venv/bin/python -m pytest tests
cd ui && npm run dev            # http://localhost:5173, proxies /api to the hub on :8123
```

```
firmware/esp32-relay/   ESP32 firmware (PlatformIO, Arduino)
hub/smarthome/          hub: MQTT link, device registry, API, history, stats, reports
hub/smarthome/voice/    wake phrase, recording, speech to text, spoken replies
hub/smarthome/bridges/  Alexa (Hue emulation) and Google Home
hub/tests/              pytest suite
ui/                     web app (Vite, React, TypeScript, Recharts)
tools/                  broker users, model download, fake board
deploy/                 systemd unit
```

To add another integration (Matter, a Telegram bot, …), subclass `Bridge` in `hub/smarthome/bridges/`.
It calls `registry.command(device_id, "on" | "off")` and receives `on_state_change(device)`.

## Limitations

- Energy figures are estimates from rated wattage, not measurements. A PZEM-004T meter per circuit
  would make them real, but that isn't implemented.
- Relays only switch loads on and off. Fan speed and dimming need different hardware.
- Voice listens through the PC's microphone, so you need to be within earshot of the PC. On a CPU,
  a command takes 2–3 seconds to be recognised.
- The offline Hindi voice is understandable but sounds synthetic.
