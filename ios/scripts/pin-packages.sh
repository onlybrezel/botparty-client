#!/bin/sh
# Xcode reads the exact versions of all libraries from inside the generated project.
set -eu
target=BotPartyRobot.xcodeproj/project.xcworkspace/xcshareddata/swiftpm
mkdir -p "$target"
if [ -f Package.resolved ]; then cp Package.resolved "$target/"; fi
