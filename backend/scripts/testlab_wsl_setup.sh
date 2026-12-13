#!/bin/bash
# Android Log Analyzer Test Lab: prepare the Linux host that runs Trade Federation.
# Run once as root inside WSL Ubuntu (from Windows PowerShell):
#   wsl -d Ubuntu -u root -- bash backend/scripts/testlab_wsl_setup.sh
# Installs JDK 11, unzip, wget, python3 (apt), Android platform-tools and build-tools 34
# (adb, aapt2) from dl.google.com into /opt/android, and /etc/profile.d/android-testlab.sh
# (PATH and ADB_SERVER_SOCKET, so the Linux adb uses the Windows adb server).
# Needs networkingMode=mirrored in %USERPROFILE%\.wslconfig (see docs/CTS_VTS.md).
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq openjdk-11-jdk-headless unzip wget python3 >/dev/null
echo "java: $(java -version 2>&1 | head -1)"

mkdir -p /opt/android
cd /opt/android
tmp=$(mktemp -d)
wget -q -O "$tmp/pt.zip" https://dl.google.com/android/repository/platform-tools-latest-linux.zip
wget -q -O "$tmp/bt.zip" https://dl.google.com/android/repository/build-tools_r34-linux.zip
rm -rf platform-tools build-tools
unzip -q "$tmp/pt.zip" -d /opt/android
mkdir -p build-tools && unzip -q "$tmp/bt.zip" -d build-tools
bt=$(ls -d build-tools/*/ | head -1)
ln -sfn "/opt/android/$bt" /opt/android/build-tools/current
rm -rf "$tmp"

cat > /etc/profile.d/android-testlab.sh <<'EOF'
# Android Log Analyzer Test Lab: adb/aapt2 on PATH, and use the Windows adb server
# (WSL mirrored networking makes Windows' 127.0.0.1:5037 reachable here).
export PATH="/opt/android/platform-tools:/opt/android/build-tools/current:$PATH"
export ADB_SERVER_SOCKET=tcp:127.0.0.1:5037
EOF
. /etc/profile.d/android-testlab.sh
echo "adb: $(adb version | sed -n 2p)"
echo "aapt2: $(aapt2 version 2>&1 | head -1)"
