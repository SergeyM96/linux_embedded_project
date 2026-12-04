#!/bin/bash
# Copy the server files into the guest's root filesystem (outfs2 is the guest's / over NFS).
# Run to deploy the servers to the QEMU machine, instead of copying manually.

SRC=~/Desktop/linux-embedded-project
DEST=~/armsystem/outfs2/project

mkdir -p $DEST
cp $SRC/client_and_servers/protocol.py       $DEST/
cp $SRC/client_and_servers/handler.py        $DEST/
cp $SRC/client_and_servers/tcp_server.py     $DEST/
cp $SRC/client_and_servers/serial_server.py  $DEST/
cp $SRC/client_and_servers/monitor_server.py $DEST/
cp $SRC/client_and_servers/run_servers.py    $DEST/
cp $SRC/scripts/start_servers.sh             $DEST/
echo "Deployed."
