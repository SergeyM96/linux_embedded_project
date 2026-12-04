"""Serial Control channel: the same binary protocol over the UART (/dev/ttyAMA0)."""
import sys

import serial

from protocol import ProtocolError, build_response, read_frame
from handler import handle_request

DEVICE = sys.argv[1] if len(sys.argv) > 1 else "/dev/ttyAMA0"
BAUD = 115200   # for a real board; QEMU ignores it


def serve_serial(device=DEVICE):
    """Answer requests on the serial port forever."""
    # timeout=None: ser.read(n) waits until exactly n bytes have arrived,
    # which is exactly the read_exact(n) that read_frame() needs.
    with serial.Serial(device, BAUD, timeout=None) as ser:
        print(f"serial control on {device} @ {BAUD}", flush=True)
        while True:
            try:
                frame = read_frame(ser.read)
            except ProtocolError as e:             # e.g. LEN too large: report it, keep going
                ser.write(build_response(0, e.status))
                continue
            ser.write(handle_request(frame))


if __name__ == "__main__":
    serve_serial()
