#!/usr/bin/env bash
# Build the paperFinder Android APK (debug-signed, sideload).
# Needs: JDK 17, Android SDK (platform 35, build-tools 35), Gradle 8.9,
# Python 3.12 as buildPython for Chaquopy.
set -euo pipefail
cd "$(dirname "$0")"
: "${JAVA_HOME:?set JAVA_HOME to a JDK 17}"
: "${ANDROID_HOME:?set ANDROID_HOME to the Android SDK}"
export PAPERFINDER_BUILD_PYTHON="${PAPERFINDER_BUILD_PYTHON:-python3}"
echo "sdk.dir=$ANDROID_HOME" > local.properties
gradle assembleDebug --offline || gradle assembleDebug
echo "APK: app/build/outputs/apk/debug/app-debug.apk"
