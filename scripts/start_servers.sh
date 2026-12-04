#!/bin/sh
# Run inside the QEMU guest: start the three servers (one process, three threads).

cd /project

killall python3 2>/dev/null     # stop servers that are still running from last time
sleep 1

python3 -u run_servers.py /dev/ttyAMA0 > /tmp/servers.log 2>&1 &

echo "Servers started. Log: /tmp/servers.log"
