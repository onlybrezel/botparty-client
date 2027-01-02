#!/bin/bash
# Runs the tests in the simulator, with a real LiveKit server and a small BotParty server on this Mac.
# Screenshots, the recording and what a viewer saw end up in build/results.
#
#   scripts/simulator.sh phone <phone> <light|dark> <text size>
#   scripts/simulator.sh build
#   scripts/simulator.sh test [tests]
set -euo pipefail
cd "$(dirname "$0")/.."
results=build/results
mkdir -p "$results"

build() {
    sh scripts/get-xcodegen.sh
    if ! xcodebuild -project BotPartyRobot.xcodeproj -scheme RobotSimulation -configuration Debug \
        -sdk iphonesimulator -destination 'generic/platform=iOS Simulator' -derivedDataPath build/simulator \
        -clonedSourcePackagesDirPath build/packages -skipPackagePluginValidation ARCHS=arm64 \
        build-for-testing > build/simulator.log 2>&1; then
        grep -E "error:" build/simulator.log | sort -u | head -60
        tail -5 build/simulator.log
        exit 1
    fi
    grep -E "/ios/(App|RobotKit|Tests)/.*warning:" build/simulator.log | sort -u || true
    cp BotPartyRobot.xcodeproj/project.xcworkspace/xcshareddata/swiftpm/Package.resolved build/
}

# The first start of a phone takes minutes. It goes on while the app is built.
phone() {
    type=$1 look=$2 size=$3
    runtime=$(xcrun simctl list runtimes -j | python3 -c '
import json, sys
found = [r for r in json.load(sys.stdin)["runtimes"] if r["isAvailable"] and r["platform"] == "iOS"]
print(max(found, key=lambda r: [int(n) for n in r["version"].split(".")])["identifier"])')
    phone=$(xcrun simctl create phone "$type" "$runtime")
    xcrun simctl boot "$phone"
    echo "$phone $look $size" > build/phone
}

run() {
    name=phone
    read -r phone look size < build/phone
    xcrun simctl bootstatus "$phone" > /dev/null
    echo "$(date +%T) The phone has started"
    xcrun simctl ui "$phone" appearance "$look"
    xcrun simctl ui "$phone" content_size "$size"
    xcrun simctl status_bar "$phone" override --time 9:41 --batteryState charged --batteryLevel 100 \
        --wifiBars 3 --cellularBars 4
    # A keyboard on the screen, as on a phone.
    xcrun simctl spawn "$phone" defaults write com.apple.Preferences DidShowContinuousPathIntroduction -bool true
    defaults write com.apple.iphonesimulator ConnectHardwareKeyboard -bool false

    xcrun simctl io "$phone" recordVideo --codec h264 --force "$results/$name.mp4" > /dev/null 2>&1 &
    recorder=$!
    only=()
    for test in "$@"; do only+=("-only-testing:$test"); done
    bundle="build/$name.xcresult"
    rm -rf "$bundle"
    status=0
    xcodebuild test-without-building -project BotPartyRobot.xcodeproj -scheme RobotSimulation \
        -destination "id=$phone" -derivedDataPath build/simulator -clonedSourcePackagesDirPath build/packages \
        -resultBundlePath "$bundle" -parallel-testing-enabled NO \
        -test-timeouts-enabled YES -maximum-test-execution-time-allowance 360 \
        -collect-test-diagnostics never ${only[@]+"${only[@]}"} \
        2>&1 | tee "build/$name.log" \
        | { grep --line-buffered -E "^Test [Cc]ase .*(passed|failed)|error:|^NOTE|Executed|Fatal error" || true; } \
        || status=$?
    kill -INT "$recorder" 2> /dev/null || true
    for _ in $(seq 20); do kill -0 "$recorder" 2> /dev/null && sleep 1; done # until the file is complete
    kill -KILL "$recorder" 2> /dev/null || true
    [ "$status" = 0 ] || tail -5 "build/$name.log"
    mkdir -p "$results/$name"
    xcrun xcresulttool export attachments --path "$bundle" --output-path "$results/$name" > /dev/null || true
    python3 scripts/name-pictures.py "$results/$name" || true
    grep -E "\[(INFO|WARNING)\]" "build/$name.log" > "$results/$name.log" || true
    xcrun simctl shutdown "$phone"
    xcrun simctl delete "$phone"
    return "$status"
}

case $1 in
    phone) shift && phone "$@" ;;
    build) build ;;
    test) shift && run "$@" ;;
esac
