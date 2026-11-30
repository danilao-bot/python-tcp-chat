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

- **Least privilege:** Only TCP port `5000` is exposed publicly; no database or admin ports are opened.
- **Secrets:** Configuration uses environment variables (`CHAT_HOST`, `CHAT_PORT`, `LOG_LEVEL`). No secrets or keys are committed to Git.
- **TLS note:** This academic prototype uses raw TCP sockets without TLS so Wireshark can inspect TCP framing and payload behavior clearly. In production, the socket should be wrapped with `ssl.SSLContext` (TLS 1.3) to prevent eavesdropping.
- **Cost & cleanup:** An `e2-micro` VM in `us-central1` with <= 30 GB standard disk falls under the GCP Always Free tier (\$0/month within free-tier egress limits). Set a Billing Budget Alert (e.g., \$1 or \$5) in the GCP Console, and delete resources when finished:

```bash
gcloud compute instances delete tcp-chat-vm --zone=us-central1-a
gcloud compute firewall-rules delete allow-tcp-chat-5000
```
