#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <PubSubClient.h>
#include <Arduino.h>
#include <ArduinoJson.h>

// WiFi & AWS IoT
const char* WIFI_SSID = "INSERT_SSID";
const char* WIFI_PASS = "INSERT_PASS";
const char* AWS_IOT_ENDPOINT = "INSERT_ENDPOINT";

// MQTT
#define FAN_TOPIC    "sleep/fan"
#define BUZZER_TOPIC "sleep/buzzer"

// Actuator Pins
#define FAN_PIN 5
#define BUZZER_PIN 18

#define TRIG_PIN 12
#define ECHO_PIN 13

// Timer Variables
unsigned long sleepStartTimestamp = 0;     // When sleep detected (start/pause reference)
unsigned long totalSleepElapsed = 0;       // Accumulated sleep time (ms)
unsigned long wakeStartTimestamp = 0;      // When waking starts

bool sleepTimerRunning = false;            // 9h timer actively running
bool wakeGraceRunning = false;             // 30 min grace period active
bool buzzerTriggered = false;              // Alarm finished 9h

const unsigned long SLEEP_DURATION = 9UL * 60UL * 60UL * 1000UL; // 9 hours
const unsigned long WAKE_GRACE = 30UL * 60UL * 1000UL;           // 30 minutes


const char AWS_CERT_CA[] PROGMEM = R"EOF(
-----BEGIN CERTIFICATE-----
<INSERT_CERTIFICATE>
... (CERT REMAINS UNCHANGED)
-----END CERTIFICATE-----
)EOF";

const char AWS_CERT_CRT[] PROGMEM = R"KEY(
-----BEGIN CERTIFICATE-----
<INSERT_CERTIFICATE>
... (CERT REMAINS UNCHANGED)
-----END CERTIFICATE-----
)KEY";

const char AWS_CERT_PRIVATE[] PROGMEM = R"KEY(
-----BEGIN RSA PRIVATE KEY-----
<INSERT_CERTIFICATE>
... (KEY REMAINS UNCHANGED)
-----END RSA PRIVATE KEY-----
)KEY";

// Clients
WiFiClientSecure net;
PubSubClient client(net);

// Message handler
void messageHandler(char* topic, byte* payload, unsigned int length) {
  String msg;
  for (unsigned int i = 0; i < length; i++) {
    msg += (char)payload[i];
  }

  Serial.print("\nMessage received on topic: ");
  Serial.println(topic);
  Serial.print("Payload: ");
  Serial.println(msg);

  // Parse JSON 
  StaticJsonDocument<200> doc;
  DeserializationError error = deserializeJson(doc, msg);
  if (error) {
    Serial.println("JSON parse failed");
    return;
  }

  const char* messageText = doc["message"]; 

  // Fan Control
  if (String(topic) == FAN_TOPIC) {
    if (String(messageText) == "Hot") {
      analogWrite(FAN_PIN, 128);
      Serial.println("Fan ~50% speed");
    } else if (String(messageText) == "Very Hot") {
      analogWrite(FAN_PIN, 255);
      Serial.println("Fan ~100% speed");
    } else if (String(messageText) == "Cool") {
      analogWrite(FAN_PIN, 0);
      Serial.println("Fan OFF");
    }
  }

  // Handle buzzer (sleep/wake logic)
  else if (String(topic) == BUZZER_TOPIC) {

    // ML Model Says "ON" = User enters light sleep
    if (String(messageText) == "ON") {

      // If waking grace running → stop it and continue 9h timer
      if (wakeGraceRunning) {
        unsigned long pausedTime = millis() - wakeStartTimestamp;
        wakeGraceRunning = false;
        sleepTimerRunning = true;
        sleepStartTimestamp = millis(); // resume point
        Serial.println("Sleep resumed. Wake grace stopped.");
        return;
      }

      // Starting new sleep cycle
      totalSleepElapsed = 0;
      buzzerTriggered = false;
      sleepStartTimestamp = millis();
      sleepTimerRunning = true;
      wakeGraceRunning = false;

      Serial.println("Sleep started. 9h timer running.");
    }

    // ML Model Says "OFF" = User woke up
    else if (String(messageText) == "OFF") {

      if (sleepTimerRunning) {
        totalSleepElapsed += millis() - sleepStartTimestamp;
      }

      sleepTimerRunning = false;
      wakeGraceRunning = true;
      wakeStartTimestamp = millis();

      Serial.println("Wake detected. 30-minute grace timer started.");
    }
  }
}


void setup() {
  Serial.begin(115200);
  Serial.println("Starting...");

  pinMode(FAN_PIN, OUTPUT);
  pinMode(BUZZER_PIN, OUTPUT);
  analogWrite(FAN_PIN, 0);
  analogWrite(BUZZER_PIN, 0);

  pinMode(TRIG_PIN, OUTPUT);
  pinMode(ECHO_PIN, INPUT);

  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.print("Connecting to WiFi");
  while (WiFi.status() != WL_CONNECTED) {
    Serial.print(".");
    delay(500);
  }
  Serial.println("\nWiFi connected!");

  net.setCACert(AWS_CERT_CA);
  net.setCertificate(AWS_CERT_CRT);
  net.setPrivateKey(AWS_CERT_PRIVATE);

  client.setServer(AWS_IOT_ENDPOINT, 8883);
  client.setCallback(messageHandler);

  Serial.print("Connecting to AWS IoT");
  while (!client.connect("ESP32Client")) {
    Serial.print(".");
    delay(1000);
  }
  Serial.println("\nConnected to AWS IoT!");

  client.subscribe(FAN_TOPIC);
  client.subscribe(BUZZER_TOPIC);
  Serial.println("Subscribed to topics: sleep/fan and sleep/buzzer");
}

void loop() {
  if (!client.connected()) {
    Serial.println("Reconnecting...");
    while (!client.connect("ESP32Client")) {
      delay(1000);
    }
    client.subscribe(FAN_TOPIC);
    client.subscribe(BUZZER_TOPIC);
  }
  client.loop();
  
  // Ultrasonic
  digitalWrite(TRIG_PIN, LOW);
  delayMicroseconds(2);
  digitalWrite(TRIG_PIN, HIGH);
  delayMicroseconds(10);
  digitalWrite(TRIG_PIN, LOW);

  long duration = pulseIn(ECHO_PIN, HIGH);
  float distance = duration * 0.034 / 2;

  if (distance < 4.0) {
    analogWrite(BUZZER_PIN, 0);
    Serial.println("Object too close! Buzzer OFF");
  }


  // If sleep timer running, accumulate & check 9h
  if (sleepTimerRunning && !buzzerTriggered) {
    unsigned long currentElapsed = totalSleepElapsed + (millis() - sleepStartTimestamp);

    if (currentElapsed >= SLEEP_DURATION) {
      analogWrite(BUZZER_PIN, 8); // Soft buzz
      buzzerTriggered = true;
      sleepTimerRunning = false;
      wakeGraceRunning = false;

      Serial.println("9 hours reached. Buzzer ON.");
    }
  }

  // If wake grace running, check 30 minutes
  if (wakeGraceRunning) {
    if (millis() - wakeStartTimestamp >= WAKE_GRACE) {

      // Fully awake: reset everything
      totalSleepElapsed = 0;
      sleepTimerRunning = false;
      wakeGraceRunning = false;
      buzzerTriggered = false;

      Serial.println("30 minutes passed. User is awake. Timers reset.");
    }
  }

  delay(100);
}
