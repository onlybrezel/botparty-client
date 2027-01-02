#!/bin/sh
# The program that makes the Xcode project from project.yml.
set -eu
version=2.49.1
sum=85a9fc411a8d0c1679093b9cd56f6cc4d6b360758eb8a0819cc730e10730f63b
mkdir -p build
if [ ! -x build/xcodegen/bin/xcodegen ]; then
    curl -fsSL -o build/xcodegen.zip "https://github.com/yonaskolb/XcodeGen/releases/download/$version/xcodegen.zip"
    echo "$sum  build/xcodegen.zip" | shasum -a 256 -c -
    unzip -q build/xcodegen.zip -d build
fi
build/xcodegen/bin/xcodegen generate --quiet
