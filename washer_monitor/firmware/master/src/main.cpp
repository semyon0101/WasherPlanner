#include <Arduino.h>
#include <WiFi.h>
#include <atomic>
#include <esp_now.h>
#include <esp_wifi.h>
#include <PubSubClient.h>
#include "../../shared/protocol.h"
#include "../../shared/secrets.h"

const uint8_t sensorMac[] = LAB_SENSOR_MAC;
constexpr unsigned depth=64;
QueueHandle_t frames;
WiFiClient socketClient;
PubSubClient mqtt(socketClient);
std::atomic<uint32_t> received{0}, accepted{0}, badMac{0}, badSize{0}, badFrame{0};
std::atomic<uint32_t> drops{0}, highWater{0}, lastAccepted{0};
uint32_t published=0, publishFailures=0, gatewayFailures=0, connections=0, lastPublished=0;
uint64_t publishedBoot=0;
bool ready=false;
const char *setupStatus="mac";

void receive(const uint8_t* mac,const uint8_t* data,int size) {
    ++received;
    if (memcmp(mac, sensorMac, 6)) { ++badMac; return; }
    lab::Frame f{};
    if (size<int(lab::header) || size>int(sizeof(f))) { ++badSize; return; }
    memcpy(&f,data,size);
    if (!lab::valid(f,size)) { ++badFrame; return; }
    ++accepted;
    lastAccepted.store(f.seq);
    if (xQueueSend(frames,&f,0)!=pdTRUE) ++drops;
    auto used=uxQueueMessagesWaiting(frames);
    if (used>highWater.load()) highWater.store(used);
}

void setup() {
    Serial.begin(115200);
    frames=xQueueCreate(depth,sizeof(lab::Frame));
    WiFi.mode(WIFI_STA);
    WiFi.setSleep(false);
    Serial.printf("Master STA MAC %s\n",WiFi.macAddress().c_str());
    Serial.printf(
    "Expected Sensor MAC: %02X:%02X:%02X:%02X:%02X:%02X\n",
    sensorMac[0], sensorMac[1], sensorMac[2],
    sensorMac[3], sensorMac[4], sensorMac[5]
);
    if (!(sensorMac[0]|sensorMac[1]|sensorMac[2]|sensorMac[3]|sensorMac[4]|sensorMac[5]) || (sensorMac[0]&1)) {
        Serial.println("Set LAB_SENSOR_MAC to the sensor STA address and rebuild.");
        return;
    }
    WiFi.setAutoReconnect(true);
    WiFi.begin(LAB_SSID,LAB_WIFI_PASSWORD);
    setupStatus = "queue";
    if (!frames) return;
    setupStatus = "esp_now_init";
    if (esp_now_init()!=ESP_OK) return;
    setupStatus = "recv_cb";
    if (esp_now_register_recv_cb(receive)!=ESP_OK) return;
    setupStatus = "mqtt_buffer";
    mqtt.setServer(LAB_MQTT_HOST,LAB_MQTT_PORT);
    mqtt.setSocketTimeout(2);
    if (!mqtt.setBufferSize(512 + sizeof(LAB_TOPIC "/gateway") + 8) || strlen(LAB_TOPIC)+sizeof(lab::Frame)+8>512) return;
    setupStatus = "ok";
    ready=true;
}

void loop() {
    static uint32_t attempt=millis()-3000, diagnostic=0;
    if (millis()-diagnostic >= 5000) {
        diagnostic = millis();
        const auto mac = badMac.load(), size = badSize.load(), protocol = badFrame.load();
        wifi_ps_type_t ps;
        const int powerSave = esp_wifi_get_ps(&ps) == ESP_OK ? int(ps) : -1;
        char data[512];
        snprintf(data, sizeof(data),
            "{\"ps\":%d,\"ready\":%d,\"setup\":\"%s\",\"ms\":%u,\"wifi\":%d,\"mqtt\":%d,\"state\":%d,\"channel\":%d,"
            "\"received\":%u,\"accepted\":%u,\"rejected\":%u,\"mac\":%u,\"size\":%u,\"protocol\":%u,"
            "\"queue\":%u,\"high_water\":%u,\"drops\":%u,\"published\":%u,\"publish_failures\":%u,"
            "\"gateway_failures\":%u,\"connections\":%u,\"last_rx\":%u,\"last_pub\":%u,\"pub_boot\":\"%llu\"}",
            powerSave, ready, setupStatus, diagnostic, WiFi.status(), mqtt.connected(), mqtt.state(), WiFi.channel(),
            received.load(), accepted.load(), mac+size+protocol, mac, size, protocol,
            frames ? unsigned(uxQueueMessagesWaiting(frames)) : 0, highWater.load(), drops.load(),
            published, publishFailures, gatewayFailures, connections, lastAccepted.load(), lastPublished, publishedBoot);
        Serial.println(data);
        if (ready && WiFi.status()==WL_CONNECTED && mqtt.connected() && !mqtt.publish(LAB_TOPIC "/gateway",data))
            ++gatewayFailures;
    }
    if (!ready || WiFi.status()!=WL_CONNECTED) {delay(50);return;}
    if (!mqtt.connected()) {
        if (millis()-attempt>=3000) {
            String id="washer-"+WiFi.macAddress();
            if (mqtt.connect(id.c_str(),LAB_MQTT_USER,LAB_MQTT_PASSWORD)) ++connections;
            attempt=millis();
        }
        delay(10);return;
    }
    mqtt.loop();
    lab::Frame f;
    if (xQueuePeek(frames,&f,0)==pdTRUE) {
        if (mqtt.publish(LAB_TOPIC,(uint8_t*)&f,f.size)) {
            ++published;
            lastPublished = f.seq;
            publishedBoot = f.boot;
            xQueueReceive(frames,&f,0);
        }
        else {++publishFailures; mqtt.disconnect(); return;}
    } else delay(2);
}
