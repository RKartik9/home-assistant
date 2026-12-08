#pragma once

// ---- Board identity ------------------------------------------------------
// Leave empty: each board picks a unique ID from its chip (e.g. "esp32-a1b2c3"),
// which you can change on the setup page. Set it only to force a fixed ID.
#define NODE_ID        ""
#define FW_VERSION     "1.1.0"

// Wi-Fi network the board opens for setup (first boot, or BOOT held 5 s)
#define SETUP_AP_NAME   "SmartHome-Setup"
#define BOOT_BUTTON_PIN 0

// ---- Relays ----------------------------------------------------------------
#define NUM_CHANNELS   8
// Most cheap opto-isolated relay boards switch ON when the input is pulled LOW.
#define RELAY_ACTIVE_LOW  true
static const uint8_t RELAY_PINS[NUM_CHANNELS] = {16, 17, 18, 19, 21, 22, 23, 25};

// ---- Wall switches (optional) ---------------------------------------------
// Wire each switch between the pin and GND (internal pull-up is used).
// Set ENABLE_SWITCHES to false if nothing is connected to these pins.
#define ENABLE_SWITCHES   true
// SWITCH_MODE_TOGGLE: normal latching wall switch — any flip toggles the relay.
// SWITCH_MODE_BUTTON: momentary push button — each press toggles the relay.
#define SWITCH_MODE_TOGGLE 0
#define SWITCH_MODE_BUTTON 1
#define SWITCH_MODE        SWITCH_MODE_TOGGLE
static const uint8_t SWITCH_PINS[NUM_CHANNELS] = {32, 33, 26, 27, 14, 13, 4, 5};
#define DEBOUNCE_MS       50

// ---- Timing ----------------------------------------------------------------
#define HEARTBEAT_MS        30000
#define MQTT_RETRY_MS       5000
#define WDT_TIMEOUT_S       30
