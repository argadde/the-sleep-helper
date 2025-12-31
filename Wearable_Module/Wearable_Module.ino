#include <Wire.h>
#include "MAX30105.h"
#include "heartRate.h"
#include <Adafruit_MPU6050.h>
#include <Adafruit_Sensor.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <PubSubClient.h>

// ================= WiFi Setup =================
const char* ssid = "INSERT_SSID"; 
const char* password = "INSERT_PASS"; 

// ================= AWS IoT Core Setup =================
const char* awsEndpoint = "INSERT_ENDPOINT";
const int mqttPort = 8883;
const char* mqttTopic = "sleep/user"; // Topic to publish data

// ========== Certificates ==========
static const char root_ca[] PROGMEM = R"EOF(
-----BEGIN CERTIFICATE-----
<INSERT_CERTIFICATE>
-----END CERTIFICATE-----
)EOF";

static const char device_cert[] PROGMEM = R"KEY(
-----BEGIN CERTIFICATE-----
<INSERT_CERTIFICATE>
-----END CERTIFICATE-----
)KEY";

static const char private_key[] PROGMEM = R"KEY(
-----BEGIN RSA PRIVATE KEY-----
<INSERT_CERTIFICATE>
-----END RSA PRIVATE KEY-----
)KEY";

// =================== Network Clients ===================
WiFiClientSecure net;
PubSubClient client(net);

// =================== Sensors ===================
MAX30105 particleSensor;
Adafruit_MPU6050 mpu;

// HR vars
const byte RATE_SIZE = 4;
byte rates[RATE_SIZE];
byte rateSpot = 0;
long lastBeat = 0;
float beatsPerMinute;
int beatAvg;
float hrSum = 0;
int hrCount = 0;
int hrMin = 999;
int hrMax = 0;

// Accel vars
float axSum = 0, aySum = 0, azSum = 0;
int accelCount = 0;
unsigned long lastAccelRead = 0;
const unsigned long ACCEL_INTERVAL = 200;  // Read accel every 200ms instead of every loop

// Tracking control
bool trackingActive = true;

// 10s window
unsigned long windowStart = 0;
const unsigned long WINDOW_DURATION = 30000;

// =================== WiFi + AWS ===================
void connectWiFi() {
  Serial.print("Connecting to WiFi...");
  WiFi.begin(ssid, password);
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }
  Serial.println(" connected!");
}

void connectAWS() {
  net.setCACert(root_ca);
  net.setCertificate(device_cert);
  net.setPrivateKey(private_key);
  client.setServer(awsEndpoint, mqttPort);
  
  while (!client.connected()) {
    Serial.print("Connecting to AWS IoT...");
    if (client.connect("ESP32_Wearable")) {
      Serial.println(" connected!");
    } else {
      Serial.print(" failed, rc=");
      Serial.println(client.state());
      delay(3000);
    }
  }
}

// =================== Publisher ===================
void publishData(float avgHR, int minHR, int maxHR, int samples, float avgAx, float avgAy, float avgAz) {
  char payload[256];
  snprintf(payload, sizeof(payload), 
           "{\"bpm\":%.1f,\"min\":%d,\"max\":%d,\"samples\":%d,\"ax\":%.3f,\"ay\":%.3f,\"az\":%.3f}", 
           avgHR, minHR, maxHR, samples, avgAx, avgAy, avgAz);
  client.publish(mqttTopic, payload);
  Serial.print("Published: ");
  Serial.println(payload);
}

// =================== Setup ===================
void setup() {
  Serial.begin(115200);
  delay(1000);
  
  connectWiFi();
  connectAWS();
  
  // Initialize HR sensor first (higher priority)
  if (!particleSensor.begin(Wire, I2C_SPEED_FAST)) {
    Serial.println("MAX30102 not found!");
    while (1);
  }
  particleSensor.setup();
  particleSensor.setPulseAmplitudeRed(0x0A);
  particleSensor.setPulseAmplitudeGreen(0);
  
  // Initialize accelerometer
  if (!mpu.begin()) {
    Serial.println("MPU6050 not found!");
    while (1);
  }
  mpu.setAccelerometerRange(MPU6050_RANGE_2_G);
  mpu.setFilterBandwidth(MPU6050_BAND_21_HZ);
  
  Serial.println("Sensors initialized!");
  windowStart = millis();
  lastAccelRead = millis();
}

// =================== Main Loop ===================
void loop() {
  client.loop();
  
  // --- HR data (READ EVERY LOOP - HIGH PRIORITY) ---
  long irValue = particleSensor.getIR();
  
  // Debug output occasionally
  static unsigned long lastDebug = 0;
  if (millis() - lastDebug > 2000) {
    Serial.print("IR Value: ");
    Serial.print(irValue);
    Serial.print(" | HR Count: ");
    Serial.println(hrCount);
    lastDebug = millis();
  }
  
  if (checkForBeat(irValue)) {
    long delta = millis() - lastBeat;
    lastBeat = millis();
    beatsPerMinute = 60 / (delta / 1000.0);
    
    if (beatsPerMinute < 255 && beatsPerMinute > 20) {
      rates[rateSpot++] = (byte)beatsPerMinute;
      rateSpot %= RATE_SIZE;
      
      beatAvg = 0;
      for (byte x = 0; x < RATE_SIZE; x++)
        beatAvg += rates[x];
      beatAvg /= RATE_SIZE;
      
      if (beatAvg >= 40 && beatAvg <= 120) {
        hrSum += beatAvg;
        hrCount++;
        if (beatAvg < hrMin) hrMin = beatAvg;
        if (beatAvg > hrMax) hrMax = beatAvg;
        
        Serial.print("Beat detected! BPM: ");
        Serial.print(beatsPerMinute);
        Serial.print(" | Avg: ");
        Serial.println(beatAvg);
      }
    }
  }
  
  // --- Accel data (READ LESS FREQUENTLY) ---
  if (millis() - lastAccelRead >= ACCEL_INTERVAL) {
    sensors_event_t a, g, temp;
    mpu.getEvent(&a, &g, &temp);
    axSum += a.acceleration.x;
    aySum += a.acceleration.y;
    azSum += a.acceleration.z;
    accelCount++;
    lastAccelRead = millis();
  }
  
  // --- Every 10s publish (ONLY IF HR DATA EXISTS) ---
  if (millis() - windowStart >= WINDOW_DURATION) {
    float avgHR = (hrCount > 0) ? hrSum / hrCount : 0;
    
    // ONLY PUBLISH IF WE HAVE HR DATA
    if (hrCount > 0 && avgHR > 0) {
      float avgAx = (accelCount > 0) ? axSum / accelCount : 0;
      float avgAy = (accelCount > 0) ? aySum / accelCount : 0;
      float avgAz = (accelCount > 0) ? azSum / accelCount : 0;
      
      publishData(avgHR, hrMin, hrMax, hrCount, avgAx, avgAy, avgAz);
    } else {
      Serial.println("No HR data collected - skipping publish");
    }
    
    // reset
    hrSum = hrCount = 0;
    hrMin = 999;
    hrMax = 0;
    axSum = aySum = azSum = 0;
    accelCount = 0;
    windowStart = millis();
  }
  
  // NO DELAY HERE - let HR sensor read as fast as possible
}



