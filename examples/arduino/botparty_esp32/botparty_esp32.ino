// BotParty on an ESP32 with an L298N motor driver, over Bluetooth or USB.
//
// Bluetooth: in the BotParty Robot app, open Board, press Find board and use "BotParty car".
// USB: works with the same sketch, in the app and in config.yaml with type: serial.
//
// The robot sends one line of text per command:
//   forward  backward  left  right  stop
//   speed 75      a slider sends its value
//   horn          any button you add on the website sends its command name
//
// While a button is held, the command repeats about twice a second.
//
// Needs the board package "esp32 by Espressif", version 4.0 or later.

#include <BLE.h>

const char NAME[] = "BotParty car"; // shown in the app

const int LEFT_FORWARD = 25, LEFT_BACKWARD = 26, LEFT_SPEED = 27;    // IN1, IN2, ENA
const int RIGHT_FORWARD = 32, RIGHT_BACKWARD = 33, RIGHT_SPEED = 14; // IN3, IN4, ENB
const unsigned long STOP_AFTER_MS = 1000; // stop by itself without a new command

BLEStream bluetooth; // text over Bluetooth LE (Nordic UART)
volatile bool disconnected = false;

int speedPercent = 70;
unsigned long lastMove = 0;

// 1 is forward, -1 is backward, 0 is stop
void motors(int left, int right) {
  digitalWrite(LEFT_FORWARD, left > 0);
  digitalWrite(LEFT_BACKWARD, left < 0);
  digitalWrite(RIGHT_FORWARD, right > 0);
  digitalWrite(RIGHT_BACKWARD, right < 0);
  analogWrite(LEFT_SPEED, map(speedPercent, 0, 100, 0, 255));
  analogWrite(RIGHT_SPEED, map(speedPercent, 0, 100, 0, 255));
  lastMove = millis();
}

void run(String line) {
  line.trim();
  int space = line.indexOf(' ');
  String command = space < 0 ? line : line.substring(0, space);
  String value = space < 0 ? "" : line.substring(space + 1);

  if (command == "forward") motors(1, 1);
  else if (command == "backward") motors(-1, -1);
  else if (command == "left") motors(-1, 1);
  else if (command == "right") motors(1, -1);
  else if (command == "stop") motors(0, 0);
  else if (command == "speed") speedPercent = constrain(value.toInt(), 0, 100);
  // Add your own buttons here:
  // else if (command == "horn") digitalWrite(13, HIGH);
}

// Collects what has arrived and runs every complete line. Never waits.
void readLines(Stream &port, String &line) {
  while (port.available()) {
    char c = port.read();
    if (c == '\n') {
      run(line);
      line = "";
    } else if (line.length() < 200) {
      line += c;
    }
  }
}

void setup() {
  const int pins[] = {LEFT_FORWARD, LEFT_BACKWARD, LEFT_SPEED,
                      RIGHT_FORWARD, RIGHT_BACKWARD, RIGHT_SPEED};
  for (int pin : pins) {
    pinMode(pin, OUTPUT);
  }
  motors(0, 0);
  Serial.begin(115200);
  bluetooth.onDisconnect([](const BLEConnInfo &, uint8_t) { disconnected = true; });
  if (!bluetooth.begin(NAME)) Serial.println("Bluetooth does not start");
}

void loop() {
  static String fromUsb, fromBluetooth;
  readLines(Serial, fromUsb);
  readLines(bluetooth, fromBluetooth);

  if (disconnected) { // the phone is gone
    disconnected = false;
    fromBluetooth = "";
    motors(0, 0);
  }
  if (millis() - lastMove > STOP_AFTER_MS) motors(0, 0);
}
