#!/bin/bash
# Builds the app for iPhones without a signature: build/BotParty-Robot.ipa
set -euo pipefail
cd "$(dirname "$0")/.."
sh scripts/get-xcodegen.sh

if ! xcodebuild -project BotPartyRobot.xcodeproj -scheme BotPartyRobot -configuration Release -sdk iphoneos \
    -destination 'generic/platform=iOS' -derivedDataPath build/device -clonedSourcePackagesDirPath build/packages \
    -skipPackagePluginValidation CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO CODE_SIGN_IDENTITY= \
    build > build/device.log 2>&1; then
    grep -E "error:|warning: unre" build/device.log | sort -u | head -60
    tail -5 build/device.log
    exit 1
fi
grep -E "/ios/(App|RobotKit)/.*warning:" build/device.log | sort -u || true
cp BotPartyRobot.xcodeproj/project.xcworkspace/xcshareddata/swiftpm/Package.resolved build/

app="build/device/Build/Products/Release-iphoneos/BotParty Robot.app"
# Nothing of the simulation may end up on a phone.
if strings - "$app/BotParty Robot" | grep -iE "CoreBluetoothMock|SIMULATION_|test picture"; then
    echo "The app contains parts of the simulation" >&2
    exit 1
fi
xcrun strip -rSTx "$app/BotParty Robot" # names that only a debugger needs
plutil -p "$app/Info.plist" | grep -E "Version|Identifier|MinimumOS"
rm -rf build/Payload build/BotParty-Robot.ipa
mkdir build/Payload
cp -R "$app" build/Payload/
(cd build && zip -qry BotParty-Robot.ipa Payload)
ls -l build/BotParty-Robot.ipa
