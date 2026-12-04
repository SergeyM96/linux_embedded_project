"""Monitor channel: read-only HTTP API (GET only), port 5001. Every answer is JSON."""
import shutil
import time

from flask import Flask, jsonify, request

import handler

HOST, PORT = "0.0.0.0", 5001

app = Flask(__name__)


@app.route("/alive")
def alive():
    return jsonify(status="alive")


@app.route("/temperature")
def temperature():
    with handler.lock:
        value = handler.SENSORS[handler.TEMPERATURE_SENSOR]["value"]
    return jsonify(celsius=float(value))


@app.route("/rtc")
def rtc():
    now = int(time.time())                                   # seconds since 1970
    iso = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now))
    return jsonify(unix=now, iso=iso)


@app.route("/memory")
def memory():
    # Linux shows memory information in /proc/meminfo, e.g. "MemFree:  812345 kB"
    with open("/proc/meminfo") as f:
        for line in f:
            if line.startswith("MemFree:"):
                return jsonify(free_kb=int(line.split()[1]))
    return jsonify(error="MemFree not found"), 500


def read_cpu_times():
    """First line of /proc/stat: "cpu  user nice system idle iowait ..." (time counters)."""
    with open("/proc/stat") as f:
        numbers = [int(x) for x in f.readline().split()[1:]]
    idle = numbers[3] + numbers[4]                           # idle + iowait
    return idle, sum(numbers)


@app.route("/cpu")
def cpu():
    # The counters only grow, so measure how much they grew over a short time
    idle1, total1 = read_cpu_times()
    time.sleep(0.2)
    idle2, total2 = read_cpu_times()
    busy = 1 - (idle2 - idle1) / max(total2 - total1, 1)
    return jsonify(usage_percent=round(busy * 100, 1))


@app.route("/storage")
def storage():
    return jsonify(free_bytes=shutil.disk_usage("/").free)


@app.route("/alerts")
def alerts():
    since = request.args.get("since", default=0, type=int)  # the ?since=<id> part
    with handler.lock:
        new_alerts = [a for a in handler.ALERTS if a["id"] > since]
    return jsonify(alerts=new_alerts)


@app.errorhandler(404)
def not_found(e):
    return jsonify(error="not found"), 404


@app.errorhandler(405)
def method_not_allowed(e):
    return jsonify(error="method not allowed"), 405, {"Allow": ", ".join(e.valid_methods)}


if __name__ == "__main__":
    app.run(host=HOST, port=PORT, debug=False)
