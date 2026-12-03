#!/bin/sh

cd /project

python3 -u tcp_server.py     > /tmp/tcp_server.log 2>&1 &
python3 -u serial_server.py  > /tmp/serial_server.log 2>&1 &
python3 -u monitor_server.py > /tmp/monitor_server.log 2>&1 &

echo "Servers started."