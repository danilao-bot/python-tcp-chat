# GCP Deployment Guide

This guide covers deploying the TCP chat server on Google Cloud Platform (GCP) Compute Engine.

## 1. Provision the GCP VM (Free Tier Eligible)

- **Machine type:** `e2-micro` (2 vCPU shared, 1 GB RAM)
- **Region:** `us-central1`, `us-west1`, or `us-east1` (GCP Always Free tier regions)
- **OS:** Ubuntu 22.04 LTS or Ubuntu 24.04 LTS (Standard persistent disk, <= 30 GB)
- **Network tag:** `tcp-chat-server`

Example `gcloud` command:

```bash
gcloud compute instances create tcp-chat-vm \
  --zone=us-central1-a \
  --machine-type=e2-micro \
  --image-family=ubuntu-2404-lts-amd64 \
  --image-project=ubuntu-os-cloud \
  --boot-disk-size=20GB \
  --tags=tcp-chat-server
```

## 2. Configure VPC Firewall Rules

Allow inbound TCP traffic only on the chat port (`5000`). Keep SSH (`22`) restricted to your IP or Cloud IAP.

```bash
gcloud compute firewall-rules create allow-tcp-chat-5000 \
  --allow=tcp:5000 \
  --target-tags=tcp-chat-server \
  --source-ranges=0.0.0.0/0 \
  --description="Allow TCP chat clients on port 5000"
```

## 3. Install and Run the Server on the VM

SSH into the VM and clone your repository:

```bash
sudo apt update && sudo apt install -y git python3 iproute2
git clone https://github.com/danilao-bot/python-tcp-chat.git
cd python-tcp-chat
```

### Option A: Run directly (for quick testing)

```bash
CHAT_HOST=0.0.0.0 CHAT_PORT=5000 python3 -m src.server
```

### Option B: Run as a systemd service (stays running after SSH closes)

Update `User=` and paths in `deploy/chat-server.service` if your Linux username is not `ubuntu`, then install and start:

```bash
sudo cp deploy/chat-server.service /etc/systemd/system/chat-server.service
sudo systemctl daemon-reload
sudo systemctl enable --now chat-server
sudo systemctl status chat-server
```

Service management commands:

```bash
sudo systemctl restart chat-server
sudo systemctl stop chat-server
sudo journalctl -u chat-server -f
```

## 4. Connect Clients from Your Local PC

Find the VM's External IP:

```bash
gcloud compute instances describe tcp-chat-vm --zone=us-central1-a --format="get(networkInterfaces[0].accessConfigs[0].natIP)"
```

Run the GUI client on your PC using that External IP:

```bash
python -m src.gui --host <EXTERNAL_IP> --port 5000
```

## 5. Security, TLS, and Cost Considerations

- **Least privilege:** Only the chat (TCP `5000`), web UI (TCP `8080`) and TURN (`5001`, UDP `5100-5200`) ports are exposed publicly; no database or admin ports are opened.
- **Secrets:** Configuration uses environment variables (`CHAT_HOST`, `CHAT_PORT`, `LOG_LEVEL`, `TURN_URL`, `TURN_USER`, `TURN_PASS`); the templates in `deploy/` use placeholders. No secrets or keys are committed to Git.
- **TLS note:** This academic prototype uses raw TCP sockets without TLS so Wireshark can inspect TCP framing and payload behavior clearly. In production, the socket should be wrapped with `ssl.SSLContext` (TLS 1.3) to prevent eavesdropping.
- **Cost & cleanup:** An `e2-micro` VM in `us-central1` with <= 30 GB standard disk falls under the GCP Always Free tier (\$0/month within free-tier egress limits). Set a Billing Budget Alert (e.g., \$1 or \$5) in the GCP Console, and delete resources when finished:

```bash
gcloud compute instances delete tcp-chat-vm --zone=us-central1-a
gcloud compute firewall-rules delete allow-tcp-chat-5000
```

## 6. Web UI and Voice Calls (TURN relay)

Voice calls use WebRTC. Browsers on different networks (mobile data, hotspots, strict NAT) usually cannot reach each other directly, so the VM also runs a **coturn** TURN server that relays the call audio. The web UI hands the TURN details to browsers through `/api/ice`.

The current deployment runs on **AWS EC2** (Ubuntu). The same steps work on GCP with `gcloud` firewall rules instead of a security group.

### 6.1 Open the cloud firewall ports

AWS: **EC2 → Instance → Security → security group → Edit inbound rules** and add:

| Type | Protocol | Port range | Source | Purpose |
|---|---|---|---|---|
| Custom TCP | TCP | 5000 | Anywhere-IPv4 | TCP chat server |
| Custom TCP | TCP | 8080 | Anywhere-IPv4 | Web UI |
| Custom UDP | UDP | 5001 | Anywhere-IPv4 | TURN (UDP) |
| Custom TCP | TCP | 5001 | Anywhere-IPv4 | TURN (TCP fallback) |
| Custom UDP | UDP | 5100-5200 | Anywhere-IPv4 | TURN relay ports |
| SSH | TCP | 22 | My IP | Admin access only |

The relay range must be **UDP** and an **inbound** rule. If it is missing, calls ring but fail with "Connection failed".

GCP equivalent:

```bash
gcloud compute firewall-rules create allow-turn \
  --allow=udp:5001,tcp:5001,udp:5100-5200,tcp:8080 \
  --target-tags=tcp-chat-server --source-ranges=0.0.0.0/0
```

### 6.2 Install and configure coturn

```bash
sudo apt install -y coturn
sudo sed -i 's/^#\?TURNSERVER_ENABLED=.*/TURNSERVER_ENABLED=1/' /etc/default/coturn
sudo cp deploy/turnserver.conf /etc/turnserver.conf
sudo nano /etc/turnserver.conf      # fill in <PUBLIC_IP>, <PRIVATE_IP>, <TURN_USER>, <TURN_PASSWORD>
sudo systemctl enable --now coturn
sudo systemctl restart coturn
```

Find the IPs on the VM:

```bash
curl -s https://checkip.amazonaws.com          # public IP
hostname -I | awk '{print $1}'                # private IP
```

`external-ip=<PUBLIC_IP>/<PRIVATE_IP>` and `relay-ip=<PRIVATE_IP>` are required on AWS/GCP, because the public IP is not on the VM's network interface.

### 6.3 Run the web UI as a service

```bash
sudo cp deploy/chat-web.service /etc/systemd/system/chat-web.service
sudo nano /etc/systemd/system/chat-web.service   # same PUBLIC_IP / TURN_USER / TURN_PASSWORD as coturn
sudo systemctl daemon-reload
sudo systemctl enable --now chat-web
```

Open `http://<PUBLIC_IP>:8080/` in a browser.

### 6.4 Verify

```bash
# On the VM: coturn listening on UDP+TCP 5001
sudo ss -lnup | grep 5001; sudo ss -lntp | grep 5001

# From any machine: browsers get the TURN entries
curl http://<PUBLIC_IP>:8080/api/ice

# Watch allocations during a test call
sudo journalctl -u coturn -f | grep -E "ALLOCATE|CREATE_PERMISSION|error"
```

During a call, each browser should show `ALLOCATE processed, success` and several `CREATE_PERMISSION processed, success` lines. If allocations succeed but the call still fails, the UDP 5100-5200 inbound rule is the usual cause.

> **Note:** TURN credentials are static and visible to any browser that loads `/api/ice`. That is fine for this prototype. For production, use coturn's `use-auth-secret` with short-lived credentials generated per session.
