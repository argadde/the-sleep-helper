
#include "Arduino.h"
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <PubSubClient.h>
#include "DHT.h"
#include <EdgeAudio.h>
#include <Wire.h>
#include <BH1750.h>

// FreeRTOS includes
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <freertos/semphr.h>

// ---------- WiFi Config (environment device) ----------
const char *ssid = "INSERT_SSID";
const char *pass = "INSERT_PASS";

// ---------- AWS IoT Core Setup ----------
const char* awsEndpoint = "INSERT_ENDPOINT";
const int mqttPort = 8883;
const char* publishTopic = "sleep/env";

// --- Certificates (unchanged) ---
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

// --- Network Clients ---
WiFiClientSecure net;
PubSubClient client(net);

// ---------- DHT11 Setup ----------
#define DHTPIN 16
#define DHTTYPE DHT11
DHT dht(DHTPIN, DHTTYPE);

// ---------- I2S Microphone Setup ----------
int ws_pin = 25;   // L/R clock (word select)
int sd_pin = 32;   // Data pin
int sck_pin = 26;  // Bit clock
#define I2S_PORT I2S_NUM_0
EdgeAudio i2s_mic(I2S_PORT);

// ---------- BH1750 Light Sensor ----------
BH1750 lightMeter(0x23);
#define SDA_PIN 21
#define SCL_PIN 22

// ---------- Timing ----------
unsigned long windowStart = 0;
const unsigned long WINDOW_DURATION = 30000; // keep as in original (ms)

// ---------- Accumulators (shared) ----------
float tempSum = 0, humSum = 0;
float soundSum = 0, luxSum = 0;

float tempMin = 999, tempMax = -999;
float humMin = 999, humMax = -999;
float soundMin = 999999, soundMax = 0;
float luxMin = 999999, luxMax = 0;

// separate sample counters for correctness
int tempCount = 0;
int soundCount = 0;

// Mutex to protect shared accumulators
SemaphoreHandle_t xAccMutex = NULL;

// Forward declarations
void connectWiFi();
void connectAWS();

// -------------------- FreeRTOS Tasks --------------------

void SoundLightTask(void *pvParameters) {
  (void) pvParameters;
  const int soundSamples = 20;
  for (;;) {
    // Read sound (average several reads)
    float soundValue = 0;
    for (int i = 0; i < soundSamples; i++) {
      soundValue += fabs(i2s_mic.readMeanAudio());
      vTaskDelay(pdMS_TO_TICKS(10)); // small gap between micro reads
    }
    soundValue /= soundSamples;

    // Read light
    float lux = -1;
    if (lightMeter.measurementReady()) {
      lux = lightMeter.readLightLevel();
    }

    // Update shared accumulators (protected)
    if (xAccMutex != NULL && xSemaphoreTake(xAccMutex, pdMS_TO_TICKS(50)) == pdTRUE) {
      soundSum += soundValue;
      luxSum += (lux < 0 ? 0 : lux);

      soundMin = min(soundMin, soundValue);
      soundMax = max(soundMax, soundValue);
      if (lux >= 0) {
        luxMin = min(luxMin, lux);
        luxMax = max(luxMax, lux);
      }

      soundCount++;
      xSemaphoreGive(xAccMutex);
    }

    // High priority sampling — small delay
    vTaskDelay(pdMS_TO_TICKS(200)); // sample ~5 times/sec (adjust if needed)
  }
}

void TempHumTask(void *pvParameters) {
  (void) pvParameters;
  for (;;) {
    float temperature = dht.readTemperature();
    float humidity = dht.readHumidity();

    if (isnan(temperature) || isnan(humidity)) {
      Serial.println("DHT read failed (task)");
      temperature = 0;
      humidity = 0;
    }

    if (xAccMutex != NULL && xSemaphoreTake(xAccMutex, pdMS_TO_TICKS(50)) == pdTRUE) {
      tempSum += temperature;
      humSum += humidity;

      tempMin = min(tempMin, temperature);
      tempMax = max(tempMax, temperature);
      humMin = min(humMin, humidity);
      humMax = max(humMax, humidity);

      tempCount++;
      xSemaphoreGive(xAccMutex);
    }

    // Lower priority sampling — slower
    vTaskDelay(pdMS_TO_TICKS(500)); // sample ~2 times/sec (adjust if needed)
  }
}

void PublisherTask(void *pvParameters) {
  (void) pvParameters;
  for (;;) {
    unsigned long now = millis();
    if (now - windowStart >= WINDOW_DURATION) {
      // Compute averages and publish
      float avgTemp = 0, avgHum = 0, avgSound = 0, avgLux = 0;
      int tCount = 0, sCount = 0;
      float tMin, tMax, hMin, hMax, sMin, sMax, lMin, lMax;

      if (xAccMutex != NULL && xSemaphoreTake(xAccMutex, pdMS_TO_TICKS(100)) == pdTRUE) {
        tCount = tempCount;
        sCount = soundCount;

        if (tCount > 0) {
          avgTemp = tempSum / tCount;
          avgHum = humSum / tCount;
        }
        if (sCount > 0) {
          avgSound = soundSum / sCount;
          avgLux = luxSum / sCount;
        }

        // copy mins/maxs for printing/payload
        tMin = tempMin; tMax = tempMax;
        hMin = humMin; hMax = humMax;
        sMin = soundMin; sMax = soundMax;
        lMin = luxMin; lMax = luxMax;

        // Reset accumulators
        tempSum = humSum = 0;
        soundSum = luxSum = 0;

        tempMin = humMin = 999999;
        tempMax = humMax = -999999;
        soundMin = luxMin = 999999;
        soundMax = luxMax = -999999;

        tempCount = 0;
        soundCount = 0;

        xSemaphoreGive(xAccMutex);
      }

      // Interpret sound and light conditions (same logic as original)
      String soundLevel;
      if (avgSound < 3000)
        soundLevel = "Quiet";
      else if (avgSound < 8000)
        soundLevel = "Moderate";
      else
        soundLevel = "Loud";

      String lightCondition;
      if (sCount == 0)
        lightCondition = "Sensor Error";
      else if (avgLux < 10)
        lightCondition = "Dark";
      else if (avgLux < 100)
        lightCondition = "Dim";
      else if (avgLux < 500)
        lightCondition = "Normal";
      else
        lightCondition = "Bright";

      // Print summary
      Serial.println("===== Window Summary =====");
      if (tCount > 0)
        Serial.printf("Temp: avg %.1f°C (%.1f–%.1f)\n", avgTemp, tMin, tMax);
      else
        Serial.println("Temp: no samples");

      if (tCount > 0)
        Serial.printf("Hum : avg %.1f%% (%.1f–%.1f)\n", avgHum, hMin, hMax);
      else
        Serial.println("Hum : no samples");

      if (sCount > 0)
        Serial.printf("Sound: avg %.0f (%.0f–%.0f) [%s]\n", avgSound, sMin, sMax, soundLevel.c_str());
      else
        Serial.println("Sound: no samples");

      if (sCount > 0)
        Serial.printf("Light: avg %.1f lx (%.1f–%.1f) [%s]\n", avgLux, lMin, lMax, lightCondition.c_str());
      else
        Serial.println("Light: no samples");
      Serial.println("===========================");

      // Build payload
      char payload[512];
      snprintf(payload, sizeof(payload),
          "{\"avg_temp\":%.1f,\"min_temp\":%.1f,\"max_temp\":%.1f,"
          "\"avg_hum\":%.1f,\"min_hum\":%.1f,\"max_hum\":%.1f,"
          "\"avg_sound\":%.0f,\"min_sound\":%.0f,\"max_sound\":%.0f,"
          "\"avg_lux\":%.1f,\"min_lux\":%.1f,\"max_lux\":%.1f,"
          "\"sound_level\":\"%s\","
          "\"light_condition\":\"%s\"}",
          (tCount>0?avgTemp:0), (tCount>0?tMin:0), (tCount>0?tMax:0),
          (tCount>0?avgHum:0), (tCount>0?hMin:0), (tCount>0?hMax:0),
          (sCount>0?avgSound:0), (sCount>0?sMin:0), (sCount>0?sMax:0),
          (sCount>0?avgLux:0), (sCount>0?lMin:0), (sCount>0?lMax:0),
          soundLevel.c_str(), lightCondition.c_str());

      Serial.println("Attempting to publish:");
      Serial.println(payload);

      if (!client.connected()) {
        Serial.println("AWS disconnected — reconnecting...");
        connectAWS();
      }

      client.publish(publishTopic, payload);
      Serial.println("Published to AWS:");

      // reset window
      windowStart = millis();
    }

    vTaskDelay(pdMS_TO_TICKS(100)); // small sleep
  }
}

// Small background task to keep MQTT loop alive (low priority)
void MQTTLoopTask(void *pvParameters) {
  (void) pvParameters;
  for (;;) {
    client.loop();
    vTaskDelay(pdMS_TO_TICKS(20)); // keep alive frequently
  }
}

// -------------------- End of tasks --------------------

void connectWiFi() {
  Serial.print("Connecting to WiFi...");
  WiFi.begin(ssid, pass);
  while (WiFi.status() != WL_CONNECTED) {
    Serial.print(".");
    delay(500);
  }
  Serial.println(" connected!");
}

void connectAWS() {
  net.setCACert(root_ca);
  net.setCertificate(device_cert);
  net.setPrivateKey(private_key);
  client.setServer(awsEndpoint, mqttPort);

  while (!client.connected()) {
    Serial.print("Connecting to AWS IoT Core...");
    if (client.connect("ESP32_Environment")) {
      Serial.println(" connected!");
    } else {
      Serial.print(" failed, rc=");
      Serial.println(client.state());
      delay(500);
    }
  }
}

void setup()
{
    Serial.begin(115200);
    delay(1000);

    connectWiFi();
    connectAWS();

    // ---------- Initialize Sensors ----------
    dht.begin();

    Wire.begin(SDA_PIN, SCL_PIN);
    if (lightMeter.begin(BH1750::CONTINUOUS_HIGH_RES_MODE))
    {
      Serial.println(F("BH1750 ready"));
    }
    else
    {
      Serial.println(F("BH1750 init failed"));
    }
    delay(100);

    i2s_mic.beginMic();
    delay(50);
    i2s_mic.setPins(sck_pin, ws_pin, sd_pin);
    delay(50);

    // Create mutex
    xAccMutex = xSemaphoreCreateMutex();

    windowStart = millis();
    Serial.println("ESP32 Environment Monitor Started");

    // Create FreeRTOS tasks (priorities: higher = more urgent)
    // Sound & Light sampling: high priority (2)
    xTaskCreatePinnedToCore(SoundLightTask, "SoundLight", 4096, NULL, 2, NULL, 1);

    // Temperature & Humidity sampling: medium priority (1)
    xTaskCreatePinnedToCore(TempHumTask, "TempHum", 4096, NULL, 1, NULL, 1);

    // Publisher task: low priority (1) - it does heavier work but runs less often
    xTaskCreatePinnedToCore(PublisherTask, "Publisher", 8192, NULL, 1, NULL, 1);

    // MQTT loop keepalive: lowest priority (0)
    xTaskCreatePinnedToCore(MQTTLoopTask, "MQTTLoop", 2048, NULL, 0, NULL, 1);
}

void loop()
{
  // Everything is handled by FreeRTOS tasks. Keep loop empty but alive.
  vTaskDelay(pdMS_TO_TICKS(1000));
}
