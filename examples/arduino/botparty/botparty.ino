// BotParty on an Arduino with an L298N motor driver.
//
// config.yaml:
//   hardware:
//     type: serial
//
// The robot sends one line of text per command:
//   forward  backward  left  right  stop
//   speed 75      a slider sends its value
//   horn          any button you add on the website sends its command name
//
// While a button is held, the command repeats about twice a second.
//
// Without a cable, with an HM-10 Bluetooth module and the phone app:
//   HM-10 VCC to 5V, GND to GND, TXD to pin 0, STATE to pin 2
//   RXD to pin 1 through two resistors, because it only takes 3.3 V:
//     pin 1 -- 1k -- RXD -- 2k -- GND
//   Set BAUD to 9600 and BLUETOOTH_STATE to 2 below.
//   Unplug the module from pins 0 and 1 while you upload.

const int LEFT_FORWARD = 7, LEFT_BACKWARD = 8, LEFT_SPEED = 5;     // IN1, IN2, ENA
const int RIGHT_FORWARD = 9, RIGHT_BACKWARD = 10, RIGHT_SPEED = 6; // IN3, IN4, ENB
const unsigned long STOP_AFTER_MS = 1000; // stop by itself without a new command
const long BAUD = 115200;
const int BLUETOOTH_STATE = -1; // pin at STATE of an HM-10, -1 without one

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
  // else if (command == "horn") tone(3, 440, 300);
}

void setup() {
  const int pins[] = {LEFT_FORWARD, LEFT_BACKWARD, LEFT_SPEED,
                      RIGHT_FORWARD, RIGHT_BACKWARD, RIGHT_SPEED};
  for (int pin : pins) {
    pinMode(pin, OUTPUT);
  }
  motors(0, 0);
  Serial.begin(BAUD);
  Serial.setTimeout(50);
}

void loop() {
  if (Serial.available()) {
    String line = Serial.readStringUntil('\n');
    line.trim();
    run(line);
  }
  if (millis() - lastMove > STOP_AFTER_MS) motors(0, 0);
  // STATE is low as soon as the phone is gone.
  if (BLUETOOTH_STATE >= 0 && !digitalRead(BLUETOOTH_STATE)) motors(0, 0);
}
