"""
tcp_bench.py - Standalone TCP benchmark for comparing delivery, order, and RTT.

Sends numbered TCP messages (default: 100) to an echo receiver and reports
sent count, received count, in-order/out-of-order counts, and RTT latency.
"""

from __future__ import annotations

import argparse
import socket
import statistics
import threading
import time


def run_server(host: str, port: int, stop_event: threading.Event | None = None) -> None:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, port))
    srv.listen(8)
    srv.settimeout(0.5)
    print(f"[TCP server] Listening on {host}:{port}")
    try:
        while stop_event is None or not stop_event.is_set():
            try:
                conn, addr = srv.accept()
            except socket.timeout:
                continue
            print(f"[TCP server] Connection from {addr[0]}:{addr[1]}")
            threading.Thread(target=_echo_client, args=(conn,), daemon=True).start()
    except KeyboardInterrupt:
        pass
    finally:
        srv.close()


def _echo_client(conn: socket.socket) -> None:
    buf = bytearray()
    with conn:
        while True:
            chunk = conn.recv(4096)
            if not chunk:
                break
            buf.extend(chunk)
            while True:
                idx = buf.find(b"\n")
                if idx == -1:
                    break
                line = bytes(buf[: idx + 1])
                del buf[: idx + 1]
                conn.sendall(line)


def run_client(host: str, port: int, count: int, delay_ms: float) -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(5.0)
    sock.connect((host, port))

    rtts_ms: list[float] = []
    received_seqs: list[int] = []
    buf = bytearray()

    start_all = time.perf_counter()
    with sock:
        for seq in range(1, count + 1):
            payload = f"SEQ:{seq:04d}:tcp-benchmark-payload\n".encode("utf-8")
            t0 = time.perf_counter()
            sock.sendall(payload)

            while True:
                idx = buf.find(b"\n")
                if idx != -1:
                    line = bytes(buf[:idx]).decode("utf-8")
                    del buf[: idx + 1]
                    break
                chunk = sock.recv(4096)
                if not chunk:
                    raise ConnectionError("TCP server closed connection mid-test.")
                buf.extend(chunk)

            t1 = time.perf_counter()
            rtts_ms.append((t1 - t0) * 1000.0)
            ack_seq = int(line.split(":")[1])
            received_seqs.append(ack_seq)
            if delay_ms > 0:
                time.sleep(delay_ms / 1000.0)

    total_s = time.perf_counter() - start_all
    out_of_order = sum(1 for i in range(1, len(received_seqs)) if received_seqs[i] < received_seqs[i - 1])
    lost = count - len(received_seqs)

    print("=== TCP Benchmark Results ===")
    print(f"Sent:         {count}")
    print(f"Received:     {len(received_seqs)}")
    print(f"Lost:         {lost}")
    print(f"Out-of-order: {out_of_order}")
    print(f"Total time:   {total_s:.4f} s")
    if rtts_ms:
        print(f"RTT min/avg/max: {min(rtts_ms):.3f} / {statistics.mean(rtts_ms):.3f} / {max(rtts_ms):.3f} ms")


def main() -> None:
    parser = argparse.ArgumentParser(description="TCP Benchmark Tool")
    parser.add_argument("--mode", choices=["server", "client", "both"], default="both")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=6001)
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--delay-ms", type=float, default=0.0)
    args = parser.parse_args()

    if args.mode == "server":
        run_server(args.host, args.port)
    elif args.mode == "client":
        run_client(args.host, args.port, args.count, args.delay_ms)
    else:
        stop_ev = threading.Event()
        t = threading.Thread(target=run_server, args=(args.host, args.port, stop_ev), daemon=True)
        t.start()
        time.sleep(0.2)
        try:
            run_client(args.host, args.port, args.count, args.delay_ms)
        finally:
            stop_ev.set()
            t.join(timeout=2.0)


if __name__ == "__main__":
    main()
