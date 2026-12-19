#!/usr/bin/env bash
set -euo pipefail

# Ubuntu 22.04/24.04 EC2 bootstrap for Nani's Kitchen AI backend + AI worker
APP_DIR="${1:-/opt/nanis-kitchen}"

echo "[1/5] Adding 2GB swap safety buffer..."
if ! swapon --show | grep -q '/swapfile'; then
  sudo fallocate -l 2G /swapfile || sudo dd if=/dev/zero of=/swapfile bs=1M count=2048
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile
  sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
fi

echo "[2/5] Installing Java 21, Maven, Python 3, FFmpeg, Node.js..."
sudo apt-get update -y
sudo apt-get install -y openjdk-21-jdk maven python3 python3-venv python3-pip ffmpeg nodejs npm curl

echo "[3/5] Setting up Python AI worker venv..."
python3 -m venv "$APP_DIR/venv"
"$APP_DIR/venv/bin/pip" install --upgrade pip
"$APP_DIR/venv/bin/pip" install boto3 strands-agents strands-agents-tools numpy opencv-python-headless scipy scenedetect imageio-ffmpeg

echo "[4/5] Building Spring Boot fat JAR..."
cd "$APP_DIR/backend"
mvn -q -DskipTests package

echo "[5/5] Creating env template at /etc/naniskitchen.env (edit with your values)..."
if [ ! -f /etc/naniskitchen.env ]; then
  sudo cp "$APP_DIR/.env.example" /etc/naniskitchen.env
  sudo sed -i "s|^NANI_BASE_DIR=.*|NANI_BASE_DIR=$APP_DIR|" /etc/naniskitchen.env
  sudo sed -i "s|^NANI_PYTHON_BIN=.*|NANI_PYTHON_BIN=$APP_DIR/venv/bin/python|" /etc/naniskitchen.env
  sudo chmod 600 /etc/naniskitchen.env
fi

echo "Done! Next: edit /etc/naniskitchen.env (PUBLIC_BASE_URL, S3/DynamoDB), install naniskitchen.service, and start systemd."

