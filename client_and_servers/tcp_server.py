"""Control channel: the binary protocol over TCP, port 5000."""
import socket
import threading

from protocol import ProtocolError, build_response, read_frame, socket_reader
from handler import handle_request

HOST, PORT = "0.0.0.0", 5000       # 0.0.0.0 - any network interface
CLIENT_TIMEOUT = 30                # drop a client that sends nothing for 30 seconds


def serve_client(conn, addr):
    """Answer requests from one client until it disconnects. Runs in its own thread."""
    with conn:                                     # closes the socket when we return
        print("connected:", addr, flush=True)
        conn.settimeout(CLIENT_TIMEOUT)
        read_exact = socket_reader(conn)
        while True:
            try:
                frame = read_frame(read_exact)     # waits for one complete frame
            except ProtocolError as e:             # e.g. LEN too large: report it, keep going
                conn.sendall(build_response(0, e.status))
                continue
            except OSError:                        # closed, reset or timed out
                break
            conn.sendall(handle_request(frame))    # sendall keeps sending until every byte is sent
        print("closed:", addr, flush=True)


def serve_tcp():
    """Accept clients forever. Each client gets its own thread, so several can connect at once."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)   # restart right away on the same port
        srv.bind((HOST, PORT))
        srv.listen()
        print(f"control (TCP) listening on {HOST}:{PORT}", flush=True)
        while True:
            conn, addr = srv.accept()              # conn: a new socket for this client
            threading.Thread(target=serve_client, args=(conn, addr), daemon=True).start()


if __name__ == "__main__":
    serve_tcp()
