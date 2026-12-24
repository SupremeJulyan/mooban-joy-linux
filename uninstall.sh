#!/bin/bash
set -e
sudo systemctl disable --now mooban-joy.service || true
sudo rm -f /etc/systemd/system/mooban-joy.service
sudo rm -f /etc/systemd/system/bluetooth.service.d/experimental.conf
sudo rm -f /var/usrlocal/bin/mooban-joy.py /var/usrlocal/libexec/bluetoothd-mooban
sudo systemctl daemon-reload
sudo systemctl restart bluetooth
echo "uninstalled (back to distro bluetoothd)"
