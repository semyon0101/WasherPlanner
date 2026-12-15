#include <Arduino.h>
#include <WiFi.h>
#include <atomic>
#include "radio_recovery.h"
#include <esp_now.h>
#include <esp_wifi.h>
#include <esp_timer.h>
#include "../../shared/protocol.h"
#include "../../shared/secrets.h"

#define WASHER_MODE 0
#define LAB_MODE 1
#define SENSOR_SIMULATION_MODE 2
#ifndef RUN_MODE
#define RUN_MODE WASHER_MODE
#endif
#if RUN_MODE == SENSOR_SIMULATION_MODE
#include "reference_signal.h"
#else
#include <Wire.h>
#endif
#ifndef ACCEL_RANGE
#define ACCEL_RANGE 0
#endif
static_assert(ACCEL_RANGE >= 0 && ACCEL_RANGE <= 3, "MPU range");
static_assert(RUN_MODE == WASHER_MODE || RUN_MODE == LAB_MODE || RUN_MODE == SENSOR_SIMULATION_MODE, "mode");
constexpr uint8_t address = 0x68;
constexpr int64_t period = 10000;
const uint8_t masterMac[] = LAB_MASTER_MAC;
QueueHandle_t frames;
lab::Frame frame{};
uint64_t slot = 0, lastUs = 0;
TaskHandle_t radioTask;
std::atomic<uint32_t> formed{0}, missedSlots{0}, sensorDrops{0}, i2cErrors{0};
bool ready = false;
int64_t deadline;

#if RUN_MODE != SENSOR_SIMULATION_MODE
constexpr int readyPin = 27;
portMUX_TYPE edgeLock = portMUX_INITIALIZER_UNLOCKED;
struct Edge {
    uint64_t count;
    int64_t us;
};
Edge latestEdge{};
uint64_t consumed = 0;
std::atomic<uint32_t> overtaken{0}, unconfirmed{0};

void IRAM_ATTR onReady() {
    portENTER_CRITICAL_ISR(&edgeLock);
    ++latestEdge.count;
    latestEdge.us = esp_timer_get_time();
    portEXIT_CRITICAL_ISR(&edgeLock);
}

Edge snapshot() {
    portENTER_CRITICAL(&edgeLock);
    Edge edge = latestEdge;
    portEXIT_CRITICAL(&edgeLock);
    return edge;
}

void printTiming() {
    Edge e = snapshot();
    Serial.printf("ready_edges=%llu edge_us=%lld overtaken=%u unconfirmed=%u\n",
                  e.count,e.us,overtaken.load(),unconfirmed.load());
}

bool readRegs(uint8_t reg, uint8_t *out, uint8_t n) {
    Wire.beginTransmission(address);
    Wire.write(reg);
    if (Wire.endTransmission(false) != 0 || Wire.requestFrom(uint16_t(address), n, true) != n) return false;
    for (uint8_t i=0; i<n; ++i) out[i] = Wire.read();
    return true;
}

bool setReg(uint8_t reg, uint8_t value) {
    Wire.beginTransmission(address);
    Wire.write(reg);
    Wire.write(value);
    if (Wire.endTransmission(true) != 0) return false;
    uint8_t back;
    return readRegs(reg,&back,1) && back==value;
}

#endif

void sentCallback(const uint8_t*, esp_now_send_status_t status) {
    xTaskNotify(radioTask, status == ESP_NOW_SEND_SUCCESS ? 1 : 2, eSetValueWithOverwrite);
}

bool selectChannel(int &previous) {
    const int networks = WiFi.scanNetworks(false, false, false, 120, 0, LAB_SSID);
    int strongest = 0, lowest = 0, nextHigher = 0;
    int bestRssi = INT32_MIN;
    for (int i = 0; i < networks; ++i) {
        if (WiFi.SSID(i) != LAB_SSID) continue;
        const int ch = WiFi.channel(i);
        if (!lowest || ch < lowest) lowest = ch;
        if (ch > previous && (!nextHigher || ch < nextHigher)) nextHigher = ch;
        if (WiFi.RSSI(i) > bestRssi) {
            strongest = ch;
            bestRssi = WiFi.RSSI(i);
        }
    }
    WiFi.scanDelete();
    int channel = recoveryChannel(previous, strongest, lowest, nextHigher);
    if (!channel || esp_wifi_set_channel(channel, WIFI_SECOND_CHAN_NONE) != ESP_OK
        || WiFi.channel() != channel) return false;
    previous = channel;
    return true;
}

bool setupPeer() {
    if (esp_now_init() != ESP_OK) return false;
    esp_now_peer_info_t peer{};
    memcpy(peer.peer_addr, masterMac, sizeof(peer.peer_addr));
    peer.channel = 0;
    peer.ifidx = WIFI_IF_STA;
    if (esp_now_register_send_cb(sentCallback) == ESP_OK && esp_now_add_peer(&peer) == ESP_OK)
        return true;
    esp_now_deinit();
    return false;
}

void radio(void*) {
    radioTask = xTaskGetCurrentTaskHandle();
    RadioRecovery recovery{};
    bool peerReady = false, channelReady = false, firstScan = true;
    bool pending = false, timedOut = false, stopping = false;
    int selectedChannel = 0;
    uint32_t started = 0, aborted = 0;
    uint32_t attempts = 0, ok = 0, failed = 0, immediate = 0, timeouts = 0;
    uint32_t rescans = 0, lastSeq = 0, diagnostic = 0;
    for (;;) {
        const uint32_t now = millis();
        if (now - diagnostic >= 5000) {
            wifi_ps_type_t ps;
            const int powerSave = esp_wifi_get_ps(&ps) == ESP_OK ? int(ps) : -1;
            Serial.printf("ms=%u channel=%d ps=%d formed=%u attempts=%u cb_ok=%u cb_fail=%u immediate=%u "
                          "timeouts=%u aborted=%u pending=%u last_tx=%u missed=%u dropped=%u i2c=%u rescans=%u queue=%u\n",
                now, WiFi.channel(), powerSave, formed.load(), attempts, ok, failed, immediate, timeouts, aborted, pending,
                lastSeq, missedSlots.load(), sensorDrops.load(), i2cErrors.load(), rescans,
                unsigned(uxQueueMessagesWaiting(frames)));
            diagnostic = now;
#if RUN_MODE != SENSOR_SIMULATION_MODE
            printTiming();
#endif
        }
        if (stopping) {
            // Stop the old Wi-Fi driver before discarding its last notification.
            if (!WiFi.mode(WIFI_OFF)) { delay(500); continue; }
            uint32_t late;
            if (xTaskNotifyWait(0, UINT32_MAX, &late, 0) == pdTRUE) {
                if (late == 1) ++ok;
                else ++failed;
                recovery = recovery.completed(late == 1);
            } else {
                ++aborted;
                recovery = recovery.completed(false);
            }
            pending = stopping = false;
            channelReady = false;
            if (WiFi.mode(WIFI_STA)) {
                channelReady = esp_wifi_set_channel(selectedChannel, WIFI_SECOND_CHAN_NONE) == ESP_OK
                    && WiFi.channel() == selectedChannel;
            }
            continue;
        }
        if (pending) {
            uint32_t result;
            if (xTaskNotifyWait(0, UINT32_MAX, &result, pdMS_TO_TICKS(500)) == pdTRUE) {
                pending = false;
                if (result == 1) ++ok;
                else ++failed;
                recovery = recovery.completed(result == 1);
            } else if (!timedOut) {
                // A late callback has no packet ID. Keep this attempt outstanding.
                ++timeouts;
                timedOut = true;
            } else if (callbackExpired(millis(), started)) {
                esp_now_deinit();
                peerReady = false;
                stopping = true;
            }
            continue;
        }
        if (firstScan || (!channelReady && recovery.cooldownElapsed(now)) || recovery.shouldScan(now)) {
            if (!firstScan) ++rescans;
            firstScan = false;
            channelReady = selectChannel(selectedChannel);
            recovery = recovery.scanned(millis());
        }
        if (!channelReady) { delay(100); continue; }
        if (!peerReady) {
            peerReady = setupPeer();
            if (!peerReady) { delay(1000); continue; }
        }
        lab::Frame tx;
        if (xQueueReceive(frames, &tx, pdMS_TO_TICKS(500)) != pdTRUE) continue;
        ++attempts;
        lastSeq = tx.seq;
        if (esp_now_send(masterMac, reinterpret_cast<const uint8_t*>(&tx), tx.size) == ESP_OK) {
            started = millis();
            pending = true;
            timedOut = false;
        } else {
            ++immediate;
            recovery = recovery.completed(false);
        }
    }
}

void flushFrame() {
    if (!frame.count) return;
    frame.size=lab::header+frame.count*sizeof(lab::Sample);
    if (xQueueSend(frames,&frame,0)!=pdTRUE) ++frame.dropped;
    ++frame.seq;
    formed.store(frame.seq);
    sensorDrops.store(frame.dropped);
    frame.count=0;
}

void setup() {
    Serial.begin(115200);
    pinMode(32,OUTPUT);
    digitalWrite(32,LOW);
#if RUN_MODE == LAB_MODE
    ledcSetup(0,5000,8);
    ledcAttachPin(32,0);
    ledcWrite(0,206);
#endif
    WiFi.mode(WIFI_STA);
    WiFi.setSleep(false);
    Serial.printf("Sensor STA MAC %s\n",WiFi.macAddress().c_str());
#if RUN_MODE == SENSOR_SIMULATION_MODE
    Serial.println("HARDWARE_SIMULATED 100 Hz");
#else
    Wire.begin();
    Wire.setClock(100000);
    Wire.setTimeOut(5);
    uint8_t id;
    if (!readRegs(0x75,&id,1) || (id!=0x68 && id!=0x70) || !setReg(0x6b,1)) {Serial.println("MPU identity/power error");return;}
    delay(100);
    if (!setReg(0x1a,3) || !setReg(0x19,9) || !setReg(0x1c,ACCEL_RANGE<<3)) {Serial.println("MPU configuration error");return;}
    if (id == 0x70 && !setReg(0x1d, 3)) {
        Serial.println("MPU6500 accel filter error");
        return;
    }
    Serial.printf("MPU WHO_AM_I=0x%02X\n", id);
    uint8_t power2, gyro, pinConfig;
    if (!readRegs(0x6c,&power2,1) || !readRegs(0x1b,&gyro,1) || !readRegs(0x37,&pinConfig,1)) {
        Serial.println("MPU profile readback error");
        return;
    }
    Serial.printf("MPU power2=0x%02X gyro_config=0x%02X int_pin_cfg=0x%02X range_g=%u\n",
        power2,gyro,pinConfig,2u<<ACCEL_RANGE);
    if ((power2 & 0x3f) || (id==0x70 && (gyro & 3))) {
        Serial.println("Unexpected MPU power/clock profile");
        return;
    }
    if (!setReg(0x38,0) || !setReg(0x37,0)) return;
    uint8_t stale;
    if (!readRegs(0x3a,&stale,1)) return;
    pinMode(readyPin,INPUT_PULLDOWN);
    attachInterrupt(digitalPinToInterrupt(readyPin),onReady,RISING);
#endif
    frames=xQueueCreate(32,sizeof(lab::Frame));
    if (!frames || xTaskCreatePinnedToCore(radio,"radio",6144,nullptr,1,nullptr,0)!=pdPASS) return;
    memcpy(frame.magic,"WL",2);
    frame.version=2; frame.scale=ACCEL_RANGE; frame.dlpf=3;
    frame.sensor=ESP.getEfuseMac(); frame.boot=(uint64_t(esp_random())<<32)|esp_random();
    Serial.printf("boot=%llu\n", frame.boot);
    deadline=esp_timer_get_time()+period;
#if RUN_MODE != SENSOR_SIMULATION_MODE
    if (!setReg(0x38,1)) {Serial.println("DATA_RDY enable failed");return;}
#endif
    ready=true;
}

void loop() {
    if (!ready) {delay(1000);return;}
#if RUN_MODE == SENSOR_SIMULATION_MODE
    int64_t now=esp_timer_get_time();
    if (now<deadline) {if (deadline-now>1500) delay(1); return;}
    uint64_t skipped=(now-deadline)/period;
    if (skipped) {flushFrame();frame.missed+=skipped;missedSlots.store(frame.missed);slot+=skipped;}
    deadline+=(skipped+1)*period;
    auto current=slot++;
    lab::Sample sample=referenceSample(current,ACCEL_RANGE);
#else
    const Edge edge = snapshot();
    if (edge.count == consumed) {delay(1);return;}
    const uint64_t skipped = edge.count-consumed-1;
    consumed = edge.count;
    const uint64_t current = edge.count-1;
    const int64_t now = edge.us;
    if (skipped) {
        flushFrame();
        frame.missed += skipped;
        missedSlots.store(frame.missed);
    }
    uint8_t burst[7];
    const bool readOk=readRegs(0x3a,burst,7);
    const bool raced=snapshot().count!=edge.count;
    if (raced || !readOk || !(burst[0]&1)) {
        flushFrame();
        if (raced) ++overtaken;
        if (!readOk) {++frame.errors;i2cErrors.store(frame.errors);}
        else if (!(burst[0]&1)) ++unconfirmed;
        ++frame.missed;
        missedSlots.store(frame.missed);
        return;
    }
    const uint8_t* raw=burst+1;
    lab::Sample sample{};
    sample.x=(uint16_t(raw[0])<<8)|raw[1];
    sample.y=(uint16_t(raw[2])<<8)|raw[3];
    sample.z=(uint16_t(raw[4])<<8)|raw[5];
#endif
    if (frame.count && now-lastUs>UINT16_MAX) flushFrame();
    if (!frame.count) {frame.index=current; frame.us=now;}
    sample.dt=frame.count ? now-lastUs : 0;
    frame.samples[frame.count++]=sample;
    lastUs=now;
    if (frame.count==lab::capacity) flushFrame();
}
