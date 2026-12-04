"""Server-side request handling for the Control and Serial Control channels.

handle_request(frame) takes one request frame and returns the response frame.
It is shared by the TCP and serial servers, which run as threads in one process
(see run_servers.py). The Monitor server reads the same SENSORS and ALERTS.
"""
import random
import threading
import time

from protocol import *

# ============ Shared state ============

# Simulated sensors: id -> current value and alert limits
SENSORS = {
    0: {"value": 250, "lower": -100, "upper": 300},
    1: {"value": 42,  "lower": 0,    "upper": 100},
    2: {"value": -5,  "lower": -20,  "upper": 50},
}

TEMPERATURE_SENSOR = 1        # the Monitor's /temperature reports this sensor

# The TCP, serial and Monitor threads all share SENSORS and ALERTS:
# every read or write of them must happen inside `with lock:`.
lock = threading.Lock()


# ============ Alerts ============
# An alert is added when a sensor goes outside its limits (HIGH or LOW).
# Only the change is reported: a sensor that stays HIGH does not add a new
# alert every second, only when it goes from OK (or LOW) to HIGH.

ALERTS = []                   # newest last; the Monitor's /alerts returns them
MAX_ALERTS = 100              # keep only the newest ones, so memory doesn't grow forever
next_alert_id = 1
last_kind = {sensor: "OK" for sensor in SENSORS}


def check_limits(sensor):
    """Add an alert if the sensor just went out of its limits. Call inside `with lock:`."""
    global next_alert_id
    s = SENSORS[sensor]
    if s["value"] > s["upper"]:
        kind = "HIGH"
    elif s["value"] < s["lower"]:
        kind = "LOW"
    else:
        kind = "OK"

    if kind != "OK" and kind != last_kind[sensor]:
        ALERTS.append({
            "id": next_alert_id,
            "sensor": sensor,
            "kind": kind,
            "value": s["value"],
            "time": int(time.time()),
        })
        next_alert_id += 1
        del ALERTS[:-MAX_ALERTS]          # drop the oldest if there are too many
    last_kind[sensor] = kind


# ============ Sensor simulation ============
# There are no real sensors in QEMU, so a thread moves each value a little
# around its starting value every second, like a real reading would.

BASE_VALUES = {sensor: s["value"] for sensor, s in SENSORS.items()}


def simulate_sensors(interval=1.0):
    """Runs forever in its own thread (started by run_servers.py)."""
    while True:
        with lock:
            for sensor, s in SENSORS.items():
                s["value"] = BASE_VALUES[sensor] + random.randint(-3, 3)
                check_limits(sensor)
        time.sleep(interval)


# ============ Command handlers ============
# Each one takes the request payload and returns the full response frame,
# or raises ProtocolError with the STATUS to report.

def handle_alive(payload):
    """Alive: empty payload -> OK."""
    if payload:
        raise ProtocolError(STATUS_BAD_PAYLOAD, "Alive takes no payload")
    return build_response(CMD_ALIVE, STATUS_OK)


def handle_get_sensor(payload):
    """Get Sensor Value: sensor id -> its current value."""
    sensor = parse_get_sensor_request(payload)
    with lock:
        if sensor not in SENSORS:
            raise ProtocolError(STATUS_NO_SENSOR, f"no sensor {sensor}")
        value = SENSORS[sensor]["value"]
    return build_get_sensor_response(sensor, value)


def handle_set_limits(payload):
    """Set Sensor Limits: store new lower/upper limits for a sensor."""
    sensor, lower, upper = parse_set_limits_request(payload)
    with lock:
        if sensor not in SENSORS:
            raise ProtocolError(STATUS_NO_SENSOR, f"no sensor {sensor}")
        SENSORS[sensor]["lower"] = lower
        SENSORS[sensor]["upper"] = upper
        check_limits(sensor)              # the new limits may put the value out of range right away
    return build_response(CMD_SET_LIMITS, STATUS_OK)


HANDLERS = {
    CMD_ALIVE: handle_alive,
    CMD_GET_SENSOR: handle_get_sensor,
    CMD_SET_LIMITS: handle_set_limits,
}


# ============ Dispatcher ============

def handle_request(frame):
    """Take one request frame, return the response frame. Never raises."""
    # If the frame is too broken to parse, we still need a CMD for the error
    # reply: use the CMD byte as it arrived (position 2), or 0 if there is none.
    cmd = frame[2] if len(frame) > 2 else 0
    try:
        cmd, payload = parse_frame(frame)
        handler = HANDLERS.get(cmd)
        if handler is None:
            raise ProtocolError(STATUS_UNKNOWN_CMD, f"unknown command {cmd:#04x}")
        return handler(payload)
    except ProtocolError as e:
        return build_response(cmd, e.status)                 # known problem -> its STATUS
    except Exception:
        return build_response(cmd, STATUS_INTERNAL_ERROR)    # bug in our code -> 5


# ============ Self-check ============

if __name__ == "__main__":
    def show(frame):
        print(handle_request(frame).hex(" "))

    show(build_frame(CMD_ALIVE))               # aa 55 81 00 01 00 1c 7d           Alive OK
    show(build_get_sensor_request(0))          # aa 55 82 00 04 00 00 00 fa fd 87  sensor 0 = 250
    show(build_get_sensor_request(9))          # aa 55 82 00 01 04 c7 25           status 4: no sensor
    show(build_set_limits_request(1, 10, 90))  # aa 55 83 00 01 00 f1 15           Set Limits OK
    print(SENSORS[1])                          # {'value': 42, 'lower': 10, 'upper': 90}
    show(build_set_limits_request(9, 10, 90))  # aa 55 83 00 01 04 b1 91           status 4
    show(build_frame(0x09))                    # aa 55 89 00 01 01 89 9f           status 1: unknown cmd

    bad = bytearray(build_get_sensor_request(0))
    bad[5] = 1
    show(bytes(bad))                           # aa 55 82 00 01 02 a7 e3           status 2: bad CRC

    show(build_frame(CMD_ALIVE, b"\x01"))      # aa 55 81 00 01 03 2c 1e           status 3: bad payload

    show(build_set_limits_request(2, 100, 200))  # sensor 2 (-5) is now below its limits
    print(ALERTS)                              # [{'id': 1, 'sensor': 2, 'kind': 'LOW', 'value': -5, ...}]
