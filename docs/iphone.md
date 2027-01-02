# Your iPhone as a robot

The app **BotParty Robot** turns an iPhone into a robot: its camera and microphone are on your robot's page, and a
small board on Bluetooth drives the motors.

## You need

- An iPhone with iOS 16 or newer.
- A robot in your [dashboard](https://botparty.live/dashboard).
- For driving: an ESP32, or an Arduino with an HM-10 Bluetooth module, and a motor driver. iPhones cannot use
  boards on a USB cable. Without a board the iPhone only sends picture and sound.

## Install

The app is not in the App Store yet. You can install it with your own Apple ID from a computer:

1. Download the file `BotParty-Robot.ipa`. It is attached to the
   [runs of the iPhone app](https://github.com/onlybrezel/botparty-client/actions/workflows/ios.yml) under
   **Artifacts**. GitHub asks you to sign in for it.
2. Connect the iPhone to the computer and install the file with a program that signs apps, for example
   [Sideloadly](https://sideloadly.io) or [AltStore](https://altstore.io).
3. On the iPhone, open **Settings > General > VPN & Device Management**, tap your Apple ID and trust it.
4. Turn on **Settings > Privacy & Security > Developer Mode** if the iPhone asks for it.

With a free Apple ID the app works for 7 days. Then install it again the same way. Your robot stays connected.

## Connect

1. Open your robot's page on another screen and create a connection code.
2. Open the app, tap **Scan QR code** and point the iPhone at the code. You can also type in the connection code.
3. Tap **Start**.

Each robot belongs to one device. An iPhone with a new code replaces the Raspberry Pi or phone that had the old one.

To use your own server, tap **Use another server**. Its address has to start with `https://`.

## Connect a board

1. Wire the board and upload its sketch. Both are the same as for an Android phone:
   [ESP32](android.md#connect-an-esp32-with-bluetooth) or
   [Arduino with an HM-10](android.md#connect-an-arduino-with-bluetooth).
2. Switch the board on and hold it close to the iPhone.
3. In the app, tap **No board**, then **Find board**, and pick yours.

The app remembers the board and connects to no other one. The sketch stops the motors by itself when nothing
arrives for a second. Keep that part if you change it.

## While it drives

- The app has to stay open. iPhones stop the camera when you lock them or open another app. The robot stops then
  and starts again when you come back within ten minutes.
- **Dark screen** saves power and keeps the iPhone cooler. The robot goes on.
- **Emergency stop** stops the motors at once. Only you can allow driving again, on your robot's page.
- During a phone call the robot stands still.
- When the iPhone gets hot, the picture gets smaller until it has cooled down.
- The camera and the microphone rest a minute after the last viewer has left. To change that, turn off
  **Efficiency mode** on your robot's page under **Advanced**.

## If something does not work

| You see | Try this |
| --- | --- |
| This code does not work | Create a new connection code on your robot's page. |
| No board found | Check the power of the board and come closer. The sketch has to be on it. |
| The board does not fit | It needs a serial connection over Bluetooth LE: Nordic UART or HM-10. An HC-05 does not work with iPhones. |
| The picture is turned | **Settings > Turn the picture** |
| The app no longer opens | The 7 days are over. Install it again. |
