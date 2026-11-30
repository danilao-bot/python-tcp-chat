# Multi-User TCP Chat Application

Course: Data Communication and Networking (400 Level) - Veritas University Abuja  
Topic: TCP/IP Transport Layer - Design, Implementation, and Cloud Deployment

A multi-user TCP chat system written in Python using raw `socket` programming, newline-delimited JSON message framing, a Tkinter desktop GUI, a terminal client, automated tests, and standalone TCP vs. UDP benchmark scripts.

## Project Structure

```text
.
├── src/
│   ├── protocol.py              # Newline-delimited JSON framing and input validation
│   ├── server.py                # Multi-threaded TCP chat server
│   ├── web.py                   # Browser-based Web UI bridge (opens raw TCP sockets)
│   ├── gui.py                   # Tkinter desktop GUI client
│   └── client.py                # Terminal CLI client
├── tests/
│   ├── test_framing.py          # Split/combined TCP read and malformed frame tests
│   └── test_chat.py             # Multi-client, group, 1-to-1/1-to-2 DM, and reconnect tests
├── experiments/
│   ├── tcp_udp_comparison/
│   │   ├── tcp_bench.py         # Standalone TCP 100-message benchmark
│   │   └── udp_bench.py         # Standalone UDP 100-message benchmark
│   └── pcaps/                   # Wireshark packet captures (.pcapng)
├── docs/
│   ├── diagrams/                # Application and cloud architecture diagrams
│   ├── screenshots/             # Annotated Wireshark and live chat screenshots
│   └── logs/                    # Server and test logs
├── deploy/
│   ├── DEPLOYMENT.md            # GCP Compute Engine deployment guide
│   └── chat-server.service      # systemd service unit for Ubuntu VM
├── .env.example
├── .gitignore
└── README.md
```

## Prerequisites

- Python 3.10+ (tested on Python 3.13.2; uses only the Python standard library including `tkinter`)
- Git
- Wireshark with Npcap (for packet capture experiments)

## Exact CLI Commands to Run Each File

Run all commands from the repository root directory.

### 1. Start the TCP Chat Server

Default (`0.0.0.0:5000`, logs to `docs/logs/server.log`):

```bash
python -m src.server
```

Custom host, port, or log file:

```bash
python -m src.server --host 0.0.0.0 --port 5000 --log-file docs/logs/server.log
```

### 2. Start the Browser Web UI (Recommended)

Start the local web bridge (uses Python's built-in HTTP server; each browser tab opens its own raw TCP socket to the chat server):

```bash
python -m src.web
```

Custom web port:

```bash
python -m src.web --web-port 8080
```

Then open two or more browser tabs to simulate multiple users:
- `http://127.0.0.1:8080/?username=alice`
- `http://127.0.0.1:8080/?username=bob`
- `http://127.0.0.1:8080/?username=charlie`

To connect to a deployed GCP server from the Web UI, change the `Host` field to `<GCP_EXTERNAL_IP>` (or pass `?host=<GCP_EXTERNAL_IP>&port=5000&username=alice`) and click `Connect`.

### 3. Start the Python Tkinter GUI Client (Alternative)

Open two or more terminals (or launch multiple instances) to simulate multiple users:

```bash
python -m src.gui
```

Pre-fill host, port, and username:

```bash
python -m src.gui --host 127.0.0.1 --port 5000 --username alice
```

To connect to a deployed GCP server:

```bash
python -m src.gui --host <GCP_EXTERNAL_IP> --port 5000 --username alice
```

GUI usage:
- **Connect:** Enter Host, Port, and Username, then click `Connect`. The status bar displays your local ephemeral socket (`local_ip:local_port -> server_ip:server_port`).
- **Groups:** Click a group in the left list to chat in it. Use the text box beside `Create` to create a new group, or select a group and click `Join` / `Leave`.
- **1-to-1 and 1-to-2+ Direct Messages:** Select 1 user (for 1-to-1) or 2+ users (for 1-to-2+) in `Online Users`, then click `DM Selected`. Click `Use Group` to return to group chat.

### 3. Start the Terminal CLI Client (Optional / Headless)

```bash
python -m src.client --host 127.0.0.1 --port 5000 --username bob
```

Terminal client commands:
- `/create <group>` - Create and switch to a group
- `/join <group>` - Join an existing group
- `/leave <group>` - Leave a group
- `/use <group>` - Switch active group
- `/dm <user1> <message>` - Send a 1-to-1 direct message
- `/dm <user1>,<user2> <message>` - Send a 1-to-2 direct message
- `/list` - Request current online users and groups
- `/quit` - Gracefully close the TCP connection

### 4. Run Automated Tests

Run all unit and integration tests:

```bash
python -m unittest discover -s tests -v
```

Run framing tests only:

```bash
python -m unittest tests.test_framing -v
```

Run multi-client integration tests only:

```bash
python -m unittest tests.test_chat -v
```

### 5. Run TCP vs. UDP Comparison Benchmarks

Quick local baseline (runs server + client in one process, 100 messages):

```bash
python experiments/tcp_udp_comparison/tcp_bench.py --mode both --count 100
python experiments/tcp_udp_comparison/udp_bench.py --mode both --count 100
```

Split server/client mode (for testing across GCP or under `tc netem` packet loss):

```bash
# On the server (e.g., GCP VM):
python experiments/tcp_udp_comparison/tcp_bench.py --mode server --host 0.0.0.0 --port 6001
python experiments/tcp_udp_comparison/udp_bench.py --mode server --host 0.0.0.0 --port 6002

# On the client (your PC):
python experiments/tcp_udp_comparison/tcp_bench.py --mode client --host <SERVER_IP> --port 6001 --count 100
python experiments/tcp_udp_comparison/udp_bench.py --mode client --host <SERVER_IP> --port 6002 --count 100
```

## Message Framing Protocol

TCP is a byte-stream protocol with no built-in message boundaries. Every message is serialized as a single-line UTF-8 JSON object terminated by `\n` (newline-delimited JSON). `FrameBuffer` in `src/protocol.py` buffers incoming `recv()` chunks so messages split across multiple TCP segments or combined in a single `recv()` call are parsed accurately.

## Cloud Deployment (GCP)

See [deploy/DEPLOYMENT.md](deploy/DEPLOYMENT.md) for full Google Cloud Platform provisioning, VPC firewall rules, `systemd` setup, security notes, and cost estimation.
