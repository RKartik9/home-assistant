// ESP32 relay node: WiFi + MQTT control of 8 relays, wall switches,
// state persisted in NVS, OTA updates, watchdog.
//
// Zero-edit setup: every board runs the same binary. On first boot (or after
// holding BOOT for 5 s) it opens the Wi-Fi network "SmartHome-Setup"; the page
// that appears asks for home Wi-Fi, the hub's IP, MQTT login and a board ID
// (pre-filled with a unique ID from the chip). Settings are kept in flash.
// The board then shows up in the hub's Setup page, where channels are named.
//
// MQTT topics (N = channel 1..8):
//   home/<node>/relay/N/set    <- ON | OFF | TOGGLE
//   home/<node>/relay/N/state  -> ON | OFF   (retained)
//   home/<node>/status         -> online | offline (retained, LWT)
//   home/<node>/info           -> JSON heartbeat
//   home/<node>/cmd            <- "sync" (republish all states)

#include <Arduino.h>
#include <WiFi.h>
#include <WiFiManager.h>
#include <ESPmDNS.h>
#include <ArduinoOTA.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <Preferences.h>
#include <esp_task_wdt.h>

#include "config.h"
// Optional: secrets.h only pre-fills the setup page (handy while developing).
#if __has_include("secrets.h")
#include "secrets.h"
#endif
#ifndef MQTT_HOST
#define MQTT_HOST ""
#endif
#ifndef MQTT_PORT
#define MQTT_PORT 1883
#endif
#ifndef MQTT_USER
#define MQTT_USER "esp32"
#endif
#ifndef MQTT_PASSWORD
#define MQTT_PASSWORD ""
#endif
#ifndef OTA_PASSWORD
#define OTA_PASSWORD "smarthome"
#endif

// ---- settings kept in flash ------------------------------------------------
struct Settings {
  String nodeId, mqttHost, mqttUser, mqttPass, otaPass;
  uint16_t mqttPort = MQTT_PORT;
} cfg;

String BASE;  // "home/<nodeId>"

WiFiClient wifiClient;
PubSubClient mqtt(wifiClient);
Preferences relayPrefs;
Preferences cfgPrefs;
WiFiManager wm;

// Setup page fields (sizes include the terminating zero)
WiFiManagerParameter pNode("node", "Board ID (letters, digits, -)", "", 32);
WiFiManagerParameter pHost("host", "Hub IP address (MQTT broker)", "", 64);
WiFiManagerParameter pPort("port", "MQTT port", "1883", 6);
WiFiManagerParameter pUser("user", "MQTT username", "", 32);
WiFiManagerParameter pPass("pass", "MQTT password", "", 64);

bool relayState[NUM_CHANNELS] = {false};
bool dirty[NUM_CHANNELS] = {false};   // state changed, needs publishing

// Switch debounce
int swStable[NUM_CHANNELS];
int swLastRead[NUM_CHANNELS];
unsigned long swChangedAt[NUM_CHANNELS];

unsigned long lastMqttAttempt = 0;
unsigned long lastHeartbeat = 0;
unsigned long bootPressedAt = 0;
bool otaStarted = false;

// ---------------------------------------------------------------------------
String defaultNodeId() {
  if (strlen(NODE_ID) > 0) return String(NODE_ID);
  uint64_t mac = ESP.getEfuseMac();
  char buf[16];
  // last three MAC bytes, as printed on the board's label
  snprintf(buf, sizeof(buf), "esp32-%02x%02x%02x",
           (uint8_t)(mac >> 24), (uint8_t)(mac >> 32), (uint8_t)(mac >> 40));
  return String(buf);
}

String sanitizeId(String s) {
  String out;
  s.trim();
  s.toLowerCase();
  for (char c : s) {
    if (isalnum((unsigned char)c) || c == '-' || c == '_') out += c;
  }
  return out;
}

void loadSettings() {
  cfgPrefs.begin("cfg", true);
  cfg.nodeId = cfgPrefs.getString("node", defaultNodeId());
  cfg.mqttHost = cfgPrefs.getString("host", MQTT_HOST);
  cfg.mqttPort = cfgPrefs.getUShort("port", MQTT_PORT);
  cfg.mqttUser = cfgPrefs.getString("user", MQTT_USER);
  cfg.mqttPass = cfgPrefs.getString("pass", MQTT_PASSWORD);
  cfg.otaPass = cfgPrefs.getString("ota", OTA_PASSWORD);
  cfgPrefs.end();
  if (cfg.nodeId.length() == 0) cfg.nodeId = defaultNodeId();
  BASE = "home/" + cfg.nodeId;
}

void saveParams() {
  String node = sanitizeId(pNode.getValue());
  cfgPrefs.begin("cfg", false);
  cfgPrefs.putString("node", node.length() ? node : defaultNodeId());
  cfgPrefs.putString("host", String(pHost.getValue()));
  cfgPrefs.putUShort("port", (uint16_t)String(pPort.getValue()).toInt() ?: 1883);
  cfgPrefs.putString("user", String(pUser.getValue()));
  cfgPrefs.putString("pass", String(pPass.getValue()));
  cfgPrefs.end();
  Serial.println("Settings saved, restarting");
  delay(500);
  ESP.restart();
}

void factoryReset() {
  Serial.println("BOOT held: clearing Wi-Fi and hub settings");
  cfgPrefs.begin("cfg", false);
  cfgPrefs.clear();
  cfgPrefs.end();
  wm.resetSettings();
  delay(300);
  ESP.restart();
}

// ---------------------------------------------------------------------------
void writeRelayPin(int ch, bool on) {
  bool level = RELAY_ACTIVE_LOW ? !on : on;
  digitalWrite(RELAY_PINS[ch], level ? HIGH : LOW);
}

void saveState(int ch) {
  char key[4];
  snprintf(key, sizeof(key), "r%d", ch);
  relayPrefs.putBool(key, relayState[ch]);
}

void setRelay(int ch, bool on) {
  if (ch < 0 || ch >= NUM_CHANNELS) return;
  bool changed = relayState[ch] != on;
  relayState[ch] = on;
  writeRelayPin(ch, on);
  if (changed) saveState(ch);
  dirty[ch] = true;  // always confirm, even if unchanged, so the hub gets an echo
  Serial.printf("Relay %d -> %s\n", ch + 1, on ? "ON" : "OFF");
}

void publishState(int ch) {
  if (!mqtt.connected()) return;
  String topic = BASE + "/relay/" + String(ch + 1) + "/state";
  if (mqtt.publish(topic.c_str(), relayState[ch] ? "ON" : "OFF", true)) {
    dirty[ch] = false;
  }
}

void publishInfo() {
  if (!mqtt.connected()) return;
  JsonDocument doc;
  doc["node"] = cfg.nodeId;
  doc["fw"] = FW_VERSION;
  doc["ip"] = WiFi.localIP().toString();
  doc["rssi"] = WiFi.RSSI();
  doc["uptime_s"] = millis() / 1000;
  doc["channels"] = NUM_CHANNELS;
  char buf[256];
  size_t n = serializeJson(doc, buf, sizeof(buf));
  mqtt.publish((BASE + "/info").c_str(), (const uint8_t*)buf, n, false);
}

// ---------------------------------------------------------------------------
void onMessage(char* topic, byte* payload, unsigned int len) {
  String t(topic);
  String msg;
  msg.reserve(len);
  for (unsigned int i = 0; i < len; i++) msg += (char)payload[i];
  msg.trim();
  msg.toUpperCase();

  if (t == BASE + "/cmd") {
    if (msg == "SYNC") for (int i = 0; i < NUM_CHANNELS; i++) dirty[i] = true;
    return;
  }

  // Expect home/<node>/relay/<N>/set
  String prefix = BASE + "/relay/";
  if (!t.startsWith(prefix) || !t.endsWith("/set")) return;
  String num = t.substring(prefix.length(), t.length() - 4);
  int ch = num.toInt() - 1;
  if (ch < 0 || ch >= NUM_CHANNELS) return;

  if (msg == "ON" || msg == "1" || msg == "TRUE") setRelay(ch, true);
  else if (msg == "OFF" || msg == "0" || msg == "FALSE") setRelay(ch, false);
  else if (msg == "TOGGLE") setRelay(ch, !relayState[ch]);
}

void connectMqtt() {
  if (mqtt.connected() || WiFi.status() != WL_CONNECTED || cfg.mqttHost.length() == 0) return;
  if (millis() - lastMqttAttempt < MQTT_RETRY_MS && lastMqttAttempt != 0) return;
  lastMqttAttempt = millis();

  String statusTopic = BASE + "/status";
  String clientId = cfg.nodeId + "-" + String((uint32_t)ESP.getEfuseMac(), HEX);
  Serial.printf("MQTT connecting to %s:%u as %s ...\n", cfg.mqttHost.c_str(), cfg.mqttPort, cfg.nodeId.c_str());
  if (mqtt.connect(clientId.c_str(), cfg.mqttUser.c_str(), cfg.mqttPass.c_str(),
                   statusTopic.c_str(), 1, true, "offline")) {
    Serial.println("MQTT connected");
    mqtt.publish(statusTopic.c_str(), "online", true);
    mqtt.subscribe((BASE + "/relay/+/set").c_str(), 1);
    mqtt.subscribe((BASE + "/cmd").c_str());
    for (int i = 0; i < NUM_CHANNELS; i++) dirty[i] = true;
    publishInfo();
  } else {
    Serial.printf("MQTT failed, rc=%d\n", mqtt.state());
  }
}

void setupWifi() {
  WiFi.mode(WIFI_STA);
  WiFi.setHostname(cfg.nodeId.c_str());
  WiFi.setAutoReconnect(true);

  // Pre-fill the setup page with what we have
  pNode.setValue(cfg.nodeId.c_str(), 32);
  pHost.setValue(cfg.mqttHost.c_str(), 64);
  pPort.setValue(String(cfg.mqttPort).c_str(), 6);
  pUser.setValue(cfg.mqttUser.c_str(), 32);
  pPass.setValue(cfg.mqttPass.c_str(), 64);
  wm.addParameter(&pNode);
  wm.addParameter(&pHost);
  wm.addParameter(&pPort);
  wm.addParameter(&pUser);
  wm.addParameter(&pPass);
  wm.setSaveParamsCallback(saveParams);
  wm.setTitle("Smart Home relay board");
  wm.setConfigPortalBlocking(false);   // relays and wall switches keep working during setup
  wm.setConnectTimeout(20);
  wm.setConfigPortalTimeout(0);

#if defined(WIFI_SSID) && defined(WIFI_PASSWORD)
  if (!wm.getWiFiIsSaved()) WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
#endif
  // No saved Wi-Fi or no hub address -> open the setup network
  if (cfg.mqttHost.length() == 0) {
    Serial.println("No hub configured: opening setup network SmartHome-Setup");
    wm.startConfigPortal(SETUP_AP_NAME);
  } else if (!wm.autoConnect(SETUP_AP_NAME)) {
    Serial.println("Wi-Fi not available: setup network SmartHome-Setup is open");
  } else {
    Serial.printf("Wi-Fi connected, IP %s\n", WiFi.localIP().toString().c_str());
  }
}

void setupOta() {
  ArduinoOTA.setHostname(cfg.nodeId.c_str());
  ArduinoOTA.setPassword(cfg.otaPass.c_str());
  ArduinoOTA.onStart([]() { esp_task_wdt_delete(NULL); });
  ArduinoOTA.begin();
  otaStarted = true;
}

void handleSwitches() {
#if ENABLE_SWITCHES
  unsigned long now = millis();
  for (int i = 0; i < NUM_CHANNELS; i++) {
    int r = digitalRead(SWITCH_PINS[i]);
    if (r != swLastRead[i]) {
      swLastRead[i] = r;
      swChangedAt[i] = now;
    }
    if (r != swStable[i] && now - swChangedAt[i] > DEBOUNCE_MS) {
      swStable[i] = r;
#if SWITCH_MODE == SWITCH_MODE_BUTTON
      if (r == LOW) setRelay(i, !relayState[i]);   // pressed
#else
      setRelay(i, !relayState[i]);                 // any flip
#endif
    }
  }
#endif
}

void handleBootButton() {
  // Hold BOOT (GPIO0) for 5 s to wipe Wi-Fi/hub settings and reopen the setup network.
  if (digitalRead(BOOT_BUTTON_PIN) == LOW) {
    if (bootPressedAt == 0) bootPressedAt = millis();
    else if (millis() - bootPressedAt > 5000) factoryReset();
  } else {
    bootPressedAt = 0;
  }
}

// ---------------------------------------------------------------------------
void setup() {
  Serial.begin(115200);
  delay(100);

  relayPrefs.begin("relays", false);
  for (int i = 0; i < NUM_CHANNELS; i++) {
    char key[4];
    snprintf(key, sizeof(key), "r%d", i);
    relayState[i] = relayPrefs.getBool(key, false);
    writeRelayPin(i, relayState[i]);   // set level before enabling output: no glitch
    pinMode(RELAY_PINS[i], OUTPUT);
    writeRelayPin(i, relayState[i]);
  }

#if ENABLE_SWITCHES
  for (int i = 0; i < NUM_CHANNELS; i++) {
    pinMode(SWITCH_PINS[i], INPUT_PULLUP);
    delay(2);
    swStable[i] = swLastRead[i] = digitalRead(SWITCH_PINS[i]);
    swChangedAt[i] = millis();
  }
#endif
  pinMode(BOOT_BUTTON_PIN, INPUT_PULLUP);

  loadSettings();
  Serial.printf("\nRelay board %s, firmware %s\n", cfg.nodeId.c_str(), FW_VERSION);

  esp_task_wdt_init(WDT_TIMEOUT_S, true);
  esp_task_wdt_add(NULL);

  setupWifi();
  mqtt.setServer(cfg.mqttHost.c_str(), cfg.mqttPort);
  mqtt.setCallback(onMessage);
  mqtt.setKeepAlive(15);
  mqtt.setBufferSize(512);
}

void loop() {
  esp_task_wdt_reset();
  handleSwitches();
  handleBootButton();
  wm.process();   // serves the setup page while it is open

  if (WiFi.status() == WL_CONNECTED) {
    if (!otaStarted) setupOta();
    ArduinoOTA.handle();
    connectMqtt();
    mqtt.loop();
    for (int i = 0; i < NUM_CHANNELS; i++) {
      if (dirty[i]) publishState(i);
    }
    if (millis() - lastHeartbeat > HEARTBEAT_MS) {
      lastHeartbeat = millis();
      publishInfo();
    }
  }
  delay(5);
}
