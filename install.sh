#!/bin/bash
set -e
cd "$(dirname "$0")"
sudo install -d /var/usrlocal/bin
sudo install -m 0755 driver/mooban-joy.py /var/usrlocal/bin/mooban-joy.py
sudo install -m 0644 systemd/mooban-joy.service /etc/systemd/system/mooban-joy.service

# Patch BlueZ only when targeting Fedora bluez 5.88 aarch64; skip if already installed.
if [ ! -x /var/usrlocal/libexec/bluetoothd-mooban ]; then
  sudo install -d /var/usrlocal/libexec
  sudo python3 bluez/patch-bluetoothd.py /usr/libexec/bluetooth/bluetoothd /var/usrlocal/libexec/bluetoothd-mooban
fi
sudo install -d /etc/systemd/system/bluetooth.service.d
sudo install -m 0644 systemd/bluetooth-service-experimental.conf /etc/systemd/system/bluetooth.service.d/experimental.conf
sudo systemctl daemon-reload
sudo systemctl restart bluetooth
sudo systemctl enable --now mooban-joy.service
systemctl --no-pager --full status bluetooth mooban-joy | head -30 || true
