"""Binary protocol for the Control and Serial Control channels.

Frame: SOF(2) | CMD(1) | LEN(2) | PAYLOAD(LEN) | CRC(2), all big-endian.
"""
import struct

# ============ Constants ============

SOF = 0xAA55

CMD_ALIVE = 0x01
CMD_GET_SENSOR = 0x02
CMD_SET_LIMITS = 0x03

RESPONSE_FLAG = 0x80          # response CMD = request CMD | 0x80

STATUS_OK = 0
STATUS_UNKNOWN_CMD = 1
STATUS_BAD_CRC = 2
STATUS_BAD_PAYLOAD = 3
STATUS_NO_SENSOR = 4
STATUS_INTERNAL_ERROR = 5

HEADER_SIZE = 5               # SOF + CMD + LEN
CRC_SIZE = 2
MAX_PAYLOAD = 1024            # our largest real payload is 5 bytes; anything huge is garbage


class ProtocolError(Exception):
    """A malformed frame. .status holds the STATUS code to report back."""
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


# ============ CRC ============

def crc16(data):
    """CRC16-CCITT-FALSE: polynomial 0x1021, initial value 0xFFFF."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = (crc << 1) ^ 0x1021
            else:
                crc = crc << 1
            crc &= 0xFFFF
    return crc


# ============ Build ============

def build_frame(cmd, payload=b""):
    """Wrap a payload in a full frame: SOF + CMD + LEN + PAYLOAD + CRC."""
    body = struct.pack(">BH", cmd, len(payload)) + payload
    crc = crc16(body)                 # CRC covers CMD+LEN+PAYLOAD, not the SOF
    return struct.pack(">H", SOF) + body + struct.pack(">H", crc)


# ---- Requests (client) ----

def build_get_sensor_request(sensor):
    """Get Sensor Value request: sensor uint8."""
    return build_frame(CMD_GET_SENSOR, struct.pack(">B", sensor))


def build_set_limits_request(sensor, lower, upper):
    """Set Sensor Limits request: sensor uint8, lower int16, upper int16."""
    return build_frame(CMD_SET_LIMITS, struct.pack(">Bhh", sensor, lower, upper))


# ---- Responses (server) ----

def build_response(cmd, status, data=b""):
    """Response frame: CMD | 0x80, payload = STATUS + data."""
    payload = struct.pack(">B", status) + data
    return build_frame(cmd | RESPONSE_FLAG, payload)


def build_get_sensor_response(sensor, value):
    """Successful Get Sensor Value response: sensor uint8, value int16."""
    data = struct.pack(">Bh", sensor, value)
    return build_response(CMD_GET_SENSOR, STATUS_OK, data)


# ============ Parse ============

def parse_frame(frame):
    """Validate one complete frame and return (cmd, payload).

    Raises ProtocolError if the frame is malformed. The checks run in this
    order on purpose: each one makes the next one safe to do.
    """
    if len(frame) < HEADER_SIZE + CRC_SIZE:
        raise ProtocolError(STATUS_BAD_PAYLOAD, "frame too short")

    sof, cmd, length = struct.unpack(">HBH", frame[:HEADER_SIZE])
    if sof != SOF:
        raise ProtocolError(STATUS_BAD_PAYLOAD, "bad SOF")

    if len(frame) != HEADER_SIZE + length + CRC_SIZE:
        raise ProtocolError(STATUS_BAD_PAYLOAD, "length mismatch")

    payload = frame[HEADER_SIZE:HEADER_SIZE + length]

    (received_crc,) = struct.unpack(">H", frame[-CRC_SIZE:])
    if received_crc != crc16(frame[2:-CRC_SIZE]):   # skip SOF, like the sender did
        raise ProtocolError(STATUS_BAD_CRC, "CRC mismatch")

    return cmd, payload


# ---- Reading frames from a stream (TCP or serial) ----

def socket_reader(sock):
    """Return a read_exact(n) function for a socket: exactly n bytes, or ConnectionError."""
    def read_exact(n):
        buf = b""
        while len(buf) < n:                  # recv may return fewer bytes than asked
            chunk = sock.recv(n - len(buf))
            if not chunk:                    # b"" = the other side closed the connection
                raise ConnectionError("connection closed")
            buf += chunk
        return buf
    return read_exact


def read_frame(read_exact):
    """Read one complete frame from a stream and return its bytes (not validated yet).

    read_exact(n) must return exactly n bytes. Bytes before the SOF are skipped,
    so the reader gets back in sync after garbage or a corrupted frame.
    """
    prev = None
    while True:                              # hunt for AA 55
        byte = read_exact(1)[0]
        if prev == 0xAA and byte == 0x55:
            break
        prev = byte

    cmd_len = read_exact(3)                  # CMD(1) + LEN(2)
    _, length = struct.unpack(">BH", cmd_len)
    if length > MAX_PAYLOAD:
        # Without this, a garbage LEN like 0xFFFF would make us wait for 64 KB forever
        raise ProtocolError(STATUS_BAD_PAYLOAD, f"LEN {length} is too large")

    rest = read_exact(length + CRC_SIZE)     # PAYLOAD + CRC
    return struct.pack(">H", SOF) + cmd_len + rest


# ---- Payload parsers ----

def parse_get_sensor_request(payload):
    """Get Sensor Value request -> sensor."""
    if len(payload) != struct.calcsize(">B"):
        raise ProtocolError(STATUS_BAD_PAYLOAD, "Get Sensor needs 1 byte")
    (sensor,) = struct.unpack(">B", payload)
    return sensor


def parse_set_limits_request(payload):
    """Set Sensor Limits request -> (sensor, lower, upper)."""
    if len(payload) != struct.calcsize(">Bhh"):
        raise ProtocolError(STATUS_BAD_PAYLOAD, "Set Limits needs 5 bytes")
    sensor, lower, upper = struct.unpack(">Bhh", payload)
    # lower > upper can never be a valid range, so it's rejected here as a bad
    # payload. Whether the sensor exists is checked by the server (STATUS_NO_SENSOR).
    if lower > upper:
        raise ProtocolError(STATUS_BAD_PAYLOAD, "lower limit is above upper limit")
    return sensor, lower, upper


def parse_response(payload):
    """Any response -> (status, data). data is whatever follows STATUS."""
    if len(payload) < 1:
        raise ProtocolError(STATUS_BAD_PAYLOAD, "response has no STATUS byte")
    return payload[0], payload[1:]


def parse_get_sensor_response(data):
    """Get Sensor Value response data -> (sensor, value)."""
    if len(data) != struct.calcsize(">Bh"):
        raise ProtocolError(STATUS_BAD_PAYLOAD, "Get Sensor response needs 3 bytes")
    sensor, value = struct.unpack(">Bh", data)
    return sensor, value


# ============ Self-check ============

if __name__ == "__main__":
    print(hex(crc16(b"123456789")))                                   # 0x29b1
    print(build_frame(CMD_ALIVE).hex(" "))                            # aa 55 01 00 00 fb ac
    print(build_get_sensor_request(0).hex(" "))                       # aa 55 02 00 01 00 5a 99
    print(build_set_limits_request(0, -50, 265).hex(" "))             # aa 55 03 00 05 00 ff ce 01 09 6e 07
    print(build_response(CMD_ALIVE, STATUS_OK).hex(" "))              # aa 55 81 00 01 00 1c 7d
    print(build_get_sensor_response(0, 265).hex(" "))                 # aa 55 82 00 04 00 00 01 09 11 ca
    print(build_response(CMD_GET_SENSOR, STATUS_NO_SENSOR).hex(" "))  # aa 55 82 00 01 04 c7 25

    # good frame -> (3, payload bytes)
    print(parse_frame(build_set_limits_request(0, -50, 265)))

    # corrupted frame: the CRC must catch it
    bad = bytearray(build_get_sensor_request(0))
    bad[5] = 1
    try:
        parse_frame(bytes(bad))
    except ProtocolError as e:
        print("rejected:", e, "status =", e.status)
    else:
        print("ERROR: corrupted frame was accepted!")

    # round trips: build -> parse -> the same values come back
    cmd, payload = parse_frame(build_get_sensor_request(7))
    print(parse_get_sensor_request(payload))                    # 7

    cmd, payload = parse_frame(build_set_limits_request(0, -50, 265))
    print(parse_set_limits_request(payload))                    # (0, -50, 265)

    cmd, payload = parse_frame(build_get_sensor_response(0, 265))
    status, data = parse_response(payload)
    print(hex(cmd), status, parse_get_sensor_response(data))    # 0x82 0 (0, 265)

    cmd, payload = parse_frame(build_response(CMD_GET_SENSOR, STATUS_NO_SENSOR))
    print(hex(cmd), parse_response(payload))                    # 0x82 (4, b'')

    # bad payloads must be rejected with STATUS_BAD_PAYLOAD (3)
    for name, func, bad_payload in [
        ("short Set Limits", parse_set_limits_request, b"\x00\x01"),
        ("lower > upper", parse_set_limits_request, struct.pack(">Bhh", 0, 300, 100)),
        ("empty response", parse_response, b""),
    ]:
        try:
            func(bad_payload)
        except ProtocolError as e:
            print(f"rejected {name}: {e} (status = {e.status})")
        else:
            print(f"ERROR: {name} was accepted!")

    # read_frame: garbage before the SOF, then two frames back to back
    import io
    stream = io.BytesIO(b"\x13\x37\xaa" + build_get_sensor_request(0) + build_frame(CMD_ALIVE))
    def read_exact(n):
        chunk = stream.read(n)
        if len(chunk) < n:
            raise ConnectionError("stream ended")
        return chunk
    print(read_frame(read_exact).hex(" "))     # aa 55 02 00 01 00 5a 99
    print(read_frame(read_exact).hex(" "))     # aa 55 01 00 00 fb ac