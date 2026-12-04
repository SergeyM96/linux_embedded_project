"""Start all three servers in ONE process, so they share the same sensors and alerts.

    python3 run_servers.py [serial device]      (default /dev/ttyAMA0)

If they ran as three separate programs, a Set Sensor Limits on the TCP server
would change only the TCP server's copy of SENSORS, and the Monitor would never
see the alerts. As threads in one process they share handler.SENSORS/ALERTS.
"""
import sys
import threading
import traceback

import handler
from monitor_server import app, HOST as HTTP_HOST, PORT as HTTP_PORT
from serial_server import serve_serial
from tcp_server import serve_tcp

DEVICE = sys.argv[1] if len(sys.argv) > 1 else "/dev/ttyAMA0"


def run_in_thread(name, func, *args):
    """Start func in a background thread. If it crashes, print why; the others keep running."""
    def runner():
        try:
            func(*args)
        except Exception:
            print(f"{name} stopped:", flush=True)
            traceback.print_exc()
    threading.Thread(target=runner, name=name, daemon=True).start()


if __name__ == "__main__":
    run_in_thread("sensors", handler.simulate_sensors)
    run_in_thread("control", serve_tcp)
    run_in_thread("serial", serve_serial, DEVICE)

    # Flask runs in the main thread. When it stops (Ctrl+C), the program ends
    # and the daemon threads above end with it.
    app.run(host=HTTP_HOST, port=HTTP_PORT, debug=False)
