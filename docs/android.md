# Turn an Android phone into a robot

An old phone is enough: it sends its camera picture, and with a board and motors it drives.

## What you need

- A phone with Android 8 or newer.
- A robot in your [dashboard](https://botparty.live/dashboard).
- The app **BotParty Robot**.

To drive also:

- An Arduino Uno or Nano with an L298N motor driver, or an ESP32 instead of the Arduino.
- For a cable: a USB adapter for phones (OTG) and a USB **data** cable. Some cables only charge.
- For Bluetooth: an ESP32, or an HM-10 module on the Arduino.
- A battery for the motors. The phone must not power them.

## Connect the phone

1. Open your robot's page in the dashboard on another screen and create a connection code.
2. Open the app, press **Scan QR code** and point the phone at the page. Or type in the code and press
   **Connect**.
3. Press **Start** and allow the camera.

The robot is online. You can turn the screen off; the robot goes on, and a notification stays with **Stop** in it.

Each robot belongs to one device. A phone with a new code replaces the Raspberry Pi or phone that had the old one.

## Connect an Arduino with a cable

1. Wire the motors as in [Build your first robot](first-robot.md#arduino) and upload
   [botparty.ino](../examples/arduino/botparty/botparty.ino).
2. Plug the Arduino into the phone with the adapter.
3. Android asks whether the app may use the board. Tick **Always open BotParty Robot** and press **OK**; then it does
   not ask again.

The board appears on the main screen as **Ready to drive**. The app knows boards with their own USB (Uno R4, Leonardo,
Micro, Pico) and with the chips CH340, CP210x, FTDI and PL2303.

Sketches that worked on the Raspberry Pi work on the phone too. If yours does not use `Serial.begin(115200)`, press the
board on the main screen and choose its speed.

## Connect an ESP32 with Bluetooth

1. Install the board package **esp32 by Espressif**, version 4.0 or later, in the Arduino IDE.
2. Wire the motors and upload [botparty_esp32.ino](../examples/arduino/botparty_esp32/botparty_esp32.ino).

   | L298N | ESP32 |
   | --- | --- |
   | ENA, IN1, IN2 | 27, 25, 26 |
   | ENB, IN3, IN4 | 14, 32, 33 |
   | GND | GND **and** minus of the motor battery |

3. In the app, press the board on the main screen, then **Find board**, and **Use** next to your board.

From then on the app connects to this board by itself and to no other.

## Connect an Arduino with Bluetooth

The HM-10 module replaces the cable. The sketch stays the same.

| HM-10 | Arduino |
| --- | --- |
| VCC | 5V |
| GND | GND |
| TXD | pin 0 |
| RXD | pin 1, through two resistors: pin 1 – 1 kΩ – RXD – 2 kΩ – GND |
| STATE | pin 2 |

The resistors are needed because RXD only takes 3.3 V.

1. In [botparty.ino](../examples/arduino/botparty/botparty.ino), set `BAUD` to `9600` and `BLUETOOTH_STATE` to `2`.
2. Unplug the module from pins 0 and 1, upload the sketch and plug it in again.
3. In the app, press the board on the main screen, then **Find board**, and **Use** next to your board. New modules are
   called HMSoft, BT05 or similar.

HC-05 and HC-06 modules do not work; they use another kind of Bluetooth.

## When the robot stops

The motors stop when nobody has pressed a button for a second, and at once when the button is released, when the
connection to the website is lost and when you press **Switch off**.

**Emergency stop** holds the robot until you allow driving again on its page in the dashboard. Your visitors cannot do
that.

The sketches also stop the motors by themselves when the phone is gone. Keep that part in your own sketch.

## For long rides

- Connect a charger or power bank. With a cable to the board, use an OTG adapter with a charging socket.
- The camera and the microphone rest while nobody is watching.
- If the phone gets too hot, the picture becomes smaller until it has cooled down.
- Some phones close apps to save battery. Then set the app to **Unrestricted** in the phone's settings under
  Battery.
- After a restart of the phone, open the app and press **Start**. Android does not let apps start the camera by
  themselves.

## If something does not work

- **The board does not appear:** try another cable, and a USB stick in the adapter to see whether the phone supports it.
  Switch the phone's USB connection (OTG) on if its settings have such an entry.
- **The board is ready but nothing moves:** the speed in the app and the sketch must be the same. Check the motor
  battery.
- **Find board finds nothing:** switch the board on and disconnect other phones from it. Up to Android 11 the location
  has to be on while you search.
- **The picture is sideways:** open the settings and turn it.
