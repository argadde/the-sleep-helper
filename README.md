# 💤 The Sleep Helper
> An IoT-based sleep monitoring and real-time sleep optimization system

---

## 📌 Overview

**The Sleep Helper** is a fully integrated IoT system that monitors **physiological** and **environmental** sleep factors in real time and actively optimizes sleep conditions using **cloud-based machine learning** and **automated actuation**.

Unlike commercial wearables that only provide retrospective sleep summaries, this system closes the loop by **intervening during sleep**, adjusting room temperature via a PWM-controlled fan and managing sleep duration using an intelligent alarm.

---

## ✨ Key Features

- ⏱️ Real-time physiological monitoring (heart rate, motion)
- 🌡️ Environmental sensing (temperature, humidity, light, sound)
- 🧠 Cloud-based sleep stage inference (XGBoost)
- ❄️ Automated thermal regulation (Bayesian optimization)
- ⏰ Intelligent sleep-duration alarm
- 📊 Live monitoring dashboard (Streamlit)
- ☁️ Secure MQTT-based AWS IoT architecture


---

## 🧩 Hardware Modules

### 1️⃣ Wearable Module (Physiological Sensing)
**Purpose:** Detect sleep stages using body motion and heart rate

**Hardware**
- ESP32-S3
- MAX30102 (PPG Heart Rate Sensor)
- GY-521 (MPU6050 Accelerometer/Gyroscope)
- 18650 Li-ion Battery
- Velcro strap for stable skin contact

**Data Output**
- Heart rate (avg/min/max)
- 3-axis motion vectors
- Published every 30 seconds via MQTT

---

### 2️⃣ Environmental Module
**Purpose:** Monitor sleep environment conditions

**Hardware**
- ESP32-S3
- DHT11 (Temperature & Humidity)
- BH1750FVI (Ambient Light)
- INMP441 (MEMS Microphone)

**Software**
- FreeRTOS with concurrent tasks
- Thread-safe data aggregation via mutexes

**Data Output**
- Temperature, humidity, light level, noise level
- Published every 30 seconds via MQTT

---

### 3️⃣ Actuator Module
**Purpose:** Actively optimize sleep conditions

**Hardware**
- ESP32-S3
- NF-F12 5V PWM Fan
- KY-006 Passive Buzzer
- Ultrasonic sensor (physical snooze)

**MQTT Topics**
- `sleep/fan`
- `sleep/buzzer`

---

## ☁️ Cloud Architecture (AWS)

**Services Used**
- AWS IoT Core (MQTT broker)
- AWS Lambda (real-time processing & ML inference)
- DynamoDB (time-windowed data storage)
- Amazon S3 (ML models & dependencies)
- Streamlit (live dashboard)

---

## 🤖 Machine Learning Pipeline

### Sleep Stage Classification
- **Model:** XGBoost (multi-class)
- **Stages:** Awake, Light, Deep, REM
- **Inputs:** Heart rate + motion features
- **Dataset:** DREAMT (PhysioNet) + collected data

### Environmental Optimization
- **Model:** Gaussian Process Regression
- **Method:** Bayesian Optimization
- **Goal:** Maximize predicted sleep quality
- **Output:** Optimal temperature → fan control

### Closed-Loop Flow
1. Sensors publish data via MQTT
2. Lambda preprocesses & aggregates
3. ML inference runs in real time
4. Actuator commands are published
5. Environment adapts automatically

---

## 📊 Live Dashboard

- Built with **Streamlit**
- Polls DynamoDB every 15 seconds
- Displays:
  - Sensor readings
  - Sleep stage predictions
  - Environmental conditions
  - Actuator states

---

## 🔋 Power & Battery Life

| Module | Battery | Estimated Life |
|------|--------|----------------|
| Wearable | 3200 mAh | ~48 hours |
| Environmental | 3200 mAh | ~50 hours |

Optimized using modem sleep, batched publishing, and low-power sensors.

---

## 🚧 Challenges & Solutions

**Challenges**
- MAX30102 sensitivity to motion
- Early wired prototypes disrupted sleep
- Inconsistent skin contact

**Solutions**
- Battery-powered wearable
- Soldered sensor connections
- Dual-velcro strap system for stability

---

## ✅ Results

- Fully autonomous sleep optimization
- Real-time fan control & alarm scheduling
- ~6–7 nights of monitoring per charge
- Affordable alternative to commercial smart sleep systems

---

## ⚠️ Limitations

- Not medical-grade (not PSG-equivalent)
- Low-cost sensors introduce noise
- Limited actuation (temperature & alarm only)
- Evaluated under controlled conditions

---

## 🔮 Future Work

- Humidity & lighting control
- Long-term in-home deployment
- Personalized ML models
- Mobile app integration

---

## 📚 References

- DREAMT Dataset (PhysioNet): https://physionet.org/content/dreamt/1.0.0/
- Wearable Tech Sleep Quality (Kaggle): https://www.kaggle.com/datasets/karthikiye/wearable-tech-sleep-quality
- Scott et al., *Sleep Health* (2024)
- American College of Cardiology (2023)
