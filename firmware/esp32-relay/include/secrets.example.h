// OPTIONAL. Normally you set Wi-Fi and the hub address on the board's setup page
// (join the "SmartHome-Setup" Wi-Fi). Copy this to secrets.h only to pre-fill
// those values, e.g. when flashing many boards. secrets.h is git-ignored.
#pragma once

#define WIFI_SSID      "your-wifi-name"
#define WIFI_PASSWORD  "your-wifi-password"

// IP address of the Ubuntu PC running Mosquitto (give the PC a fixed IP in your router)
#define MQTT_HOST      "192.168.1.10"
#define MQTT_PORT      1883
#define MQTT_USER      "esp32"
#define MQTT_PASSWORD  "change-me"

#define OTA_PASSWORD   "change-me-too"
