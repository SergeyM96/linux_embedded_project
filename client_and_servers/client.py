"""Client for the three channels. Runs on Debian.

Examples:
    python3 client.py                                        # Alive on TCP, every second
    python3 client.py --channel serial --command get --sensor 0
    python3 client.py --channel tcp --command set --sensor 0 --lower -50 --upper 260 --count 1
    python3 client.py --channel http --command temperature --interval 5
    python3 client.py --channel http --command alerts --since 0 --count 1
    python3 client.py --self-test                            # task 5: test every call
"""
import argparse
import socket
import sys
import time

import requests

from protocol import *

HOST = "192.168.0.2"          # the QEMU guest: Control (TCP) and Monitor (HTTP)
SERIAL_HOST = "127.0.0.1"     # QEMU's end of the UART is a TCP port on Debian itself
TCP_PORT, HTTP_PORT, SERIAL_PORT = 5000, 5001, 5002
TIMEOUT = 3

STATUS_NAMES = {
    STATUS_OK: "OK",
    STATUS_UNKNOWN_CMD: "unknown command",
    STATUS_BAD_CRC: "bad CRC",
    STATUS_BAD_PAYLOAD: "bad payload",
    STATUS_NO_SENSOR: "no such sensor",
    STATUS_INTERNAL_ERROR: "internal error",
}

CONTROL_COMMANDS = ["alive", "get", "set"]
MONITOR_COMMANDS = ["alive", "temperature", "rtc", "memory", "cpu", "storage", "alerts"]


# ============ Control and Serial Control (binary protocol) ============

def send_frame(channel, frame):
    """Send one request frame on "tcp" or "serial" and return the response as (cmd, status, data).

    Both channels are a TCP connection from Debian's point of view:
    "tcp" goes to the guest's server, "serial" goes to QEMU's end of the UART.
    """
    if channel == "tcp":
        address = (HOST, TCP_PORT)
    else:
        address = (SERIAL_HOST, SERIAL_PORT)
    with socket.create_connection(address, timeout=TIMEOUT) as sock:
        sock.sendall(frame)
        response = read_frame(socket_reader(sock))     # exactly one frame back
    cmd, payload = parse_frame(response)               # checks SOF, length and CRC
    status, data = parse_response(payload)
    return cmd, status, data


def alive(channel):
    """Alive -> STATUS."""
    _, status, _ = send_frame(channel, build_frame(CMD_ALIVE))
    return status


def get_sensor(channel, sensor):
    """Get Sensor Value -> (STATUS, value). value is None if STATUS is not OK."""
    _, status, data = send_frame(channel, build_get_sensor_request(sensor))
    if status != STATUS_OK:
        return status, None
    _, value = parse_get_sensor_response(data)
    return status, value


def set_limits(channel, sensor, lower, upper):
    """Set Sensor Limits -> STATUS."""
    _, status, _ = send_frame(channel, build_set_limits_request(sensor, lower, upper))
    return status


# ============ Monitor (HTTP GET, JSON) ============

def monitor(path):
    """GET a Monitor path such as "/alive" and return the JSON answer."""
    response = requests.get(f"http://{HOST}:{HTTP_PORT}{path}", timeout=TIMEOUT)
    response.raise_for_status()                        # 404/405/500 -> exception
    return response.json()


# ============ One call, chosen on the command line ============

def run_command(args):
    """Do the call chosen with --channel/--command once and return a line to print."""
    if args.channel == "http":
        path = "/" + args.command
        if args.command == "alerts":
            path += f"?since={args.since}"
        return f"[http] GET {path} -> {monitor(path)}"

    if args.command == "alive":
        status = alive(args.channel)
        return f"[{args.channel}] Alive -> {STATUS_NAMES[status]}"
    if args.command == "get":
        status, value = get_sensor(args.channel, args.sensor)
        result = value if status == STATUS_OK else STATUS_NAMES[status]
        return f"[{args.channel}] Get sensor {args.sensor} -> {result}"
    if args.command == "set":
        status = set_limits(args.channel, args.sensor, args.lower, args.upper)
        return (f"[{args.channel}] Set sensor {args.sensor} limits "
                f"{args.lower}..{args.upper} -> {STATUS_NAMES[status]}")


# ============ Self-test (task 5) ============

passed = 0
failed = 0


def check(name, func):
    """Run one test. func returns (ok, detail) or raises; print PASS or FAIL."""
    global passed, failed
    try:
        ok, detail = func()
    except Exception as e:
        ok, detail = False, f"{type(e).__name__}: {e}"
    if ok:
        passed += 1
        print(f"  PASS  {name}")
    else:
        failed += 1
        print(f"  FAIL  {name}  ({detail})")


def expect_status(channel, frame, expected):
    """Send a frame, check the STATUS and that the response CMD is request CMD | 0x80."""
    cmd, status, _ = send_frame(channel, frame)
    request_cmd = frame[2]
    ok = status == expected and cmd == request_cmd | RESPONSE_FLAG
    return ok, f"got CMD {cmd:#04x} STATUS {status}, expected CMD {request_cmd | RESPONSE_FLAG:#04x} STATUS {expected}"


def bad_crc_frame():
    """A Get Sensor request with one payload byte changed after the CRC was computed."""
    frame = bytearray(build_get_sensor_request(0))
    frame[5] ^= 0x01
    return bytes(frame)


def test_control_channel(channel):
    print(f"\n{channel.upper()} channel")
    check("Alive -> OK",
          lambda: expect_status(channel, build_frame(CMD_ALIVE), STATUS_OK))

    def get_existing():
        status, value = get_sensor(channel, 0)
        return status == STATUS_OK and isinstance(value, int), f"STATUS {status}, value {value}"
    check("Get sensor 0 -> OK + value", get_existing)

    check("Get sensor 99 -> no such sensor",
          lambda: expect_status(channel, build_get_sensor_request(99), STATUS_NO_SENSOR))
    check("Set limits sensor 0 -> OK",
          lambda: expect_status(channel, build_set_limits_request(0, -100, 300), STATUS_OK))
    check("Set limits sensor 99 -> no such sensor",
          lambda: expect_status(channel, build_set_limits_request(99, 0, 10), STATUS_NO_SENSOR))
    check("Set limits lower > upper -> bad payload",
          lambda: expect_status(channel, build_set_limits_request(0, 10, 0), STATUS_BAD_PAYLOAD))
    check("Unknown command 0x09 -> unknown command",
          lambda: expect_status(channel, build_frame(0x09), STATUS_UNKNOWN_CMD))
    check("Corrupted frame -> bad CRC",
          lambda: expect_status(channel, bad_crc_frame(), STATUS_BAD_CRC))
    check("Alive with a payload -> bad payload",
          lambda: expect_status(channel, build_frame(CMD_ALIVE, b"\x01"), STATUS_BAD_PAYLOAD))
    check("Get sensor with empty payload -> bad payload",
          lambda: expect_status(channel, build_frame(CMD_GET_SENSOR), STATUS_BAD_PAYLOAD))


def test_monitor():
    print("\nHTTP (Monitor) channel")

    def has(path, key, kind):
        def test():
            answer = monitor(path)
            return isinstance(answer.get(key), kind), f"answer {answer}"
        return test

    check("GET /alive", lambda: (monitor("/alive") == {"status": "alive"}, "wrong answer"))
    check("GET /temperature", has("/temperature", "celsius", float))
    check("GET /rtc (unix)", has("/rtc", "unix", int))
    check("GET /rtc (iso)", has("/rtc", "iso", str))
    check("GET /memory", has("/memory", "free_kb", int))
    check("GET /cpu", has("/cpu", "usage_percent", (int, float)))
    check("GET /storage", has("/storage", "free_bytes", int))
    check("GET /alerts", has("/alerts?since=0", "alerts", list))

    def status_code(method, path, expected):
        def test():
            response = requests.request(method, f"http://{HOST}:{HTTP_PORT}{path}", timeout=TIMEOUT)
            return response.status_code == expected, f"got {response.status_code}"
        return test

    check("POST /alive -> 405", status_code("POST", "/alive", 405))
    check("GET /nothing -> 404", status_code("GET", "/nothing", 404))


def test_alert_flow():
    """Set limits on the Control channel and check that the Monitor reports the alert."""
    print("\nAlerts (Control -> Monitor)")

    def test():
        alerts = monitor("/alerts?since=0")["alerts"]
        last_id = alerts[-1]["id"] if alerts else 0
        # Sensor 2 stays around -5, so limits 1000..2000 put it LOW right away
        status = set_limits("tcp", 2, 1000, 2000)
        if status != STATUS_OK:
            return False, f"Set limits STATUS {status}"
        new = monitor(f"/alerts?since={last_id}")["alerts"]
        found = any(a["sensor"] == 2 and a["kind"] == "LOW" for a in new)
        set_limits("tcp", 2, -20, 50)                  # put the server's default limits back
        return found, f"new alerts: {new}"
    check("Set limits out of range -> LOW alert in /alerts", test)


def self_test():
    """Test every call on every channel. Returns 0 if all passed, 1 otherwise."""
    print(f"Self-test: Control {HOST}:{TCP_PORT}, Serial {SERIAL_HOST}:{SERIAL_PORT}, "
          f"Monitor {HOST}:{HTTP_PORT}")
    test_control_channel("tcp")
    test_control_channel("serial")
    test_monitor()
    test_alert_flow()
    print(f"\n{passed} passed, {failed} failed")
    return 0 if failed == 0 else 1


# ============ Main ============

def main():
    global HOST
    parser = argparse.ArgumentParser(description="Client for the Control, Serial Control and Monitor channels")
    parser.add_argument("--channel", choices=["tcp", "serial", "http"], default="tcp")
    parser.add_argument("--command", choices=sorted(set(CONTROL_COMMANDS + MONITOR_COMMANDS)), default="alive")
    parser.add_argument("--sensor", type=int, default=0, help="sensor id for get/set")
    parser.add_argument("--lower", type=int, default=-100, help="lower limit for set")
    parser.add_argument("--upper", type=int, default=300, help="upper limit for set")
    parser.add_argument("--since", type=int, default=0, help="alert id for /alerts?since=")
    parser.add_argument("--interval", type=float, default=1.0, help="seconds between calls")
    parser.add_argument("--count", type=int, default=0, help="number of calls (0 = forever)")
    parser.add_argument("--host", default=HOST, help="address of the guest (default %(default)s)")
    parser.add_argument("--self-test", action="store_true", help="test every call and exit")
    args = parser.parse_args()

    HOST = args.host

    if args.self_test:
        sys.exit(self_test())

    commands = MONITOR_COMMANDS if args.channel == "http" else CONTROL_COMMANDS
    if args.command not in commands:
        parser.error(f"--channel {args.channel} supports: {', '.join(commands)}")

    calls = 0
    try:
        while args.count == 0 or calls < args.count:
            try:
                print(run_command(args))
            except Exception as e:
                print("error:", e)
            calls += 1
            if args.count == 0 or calls < args.count:
                time.sleep(args.interval)
    except KeyboardInterrupt:
        print("Interrupted")


if __name__ == "__main__":
    main()
