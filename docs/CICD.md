# CI/CD Pipeline Setup (GitHub Actions -> AWS EC2)

Every push to `main` runs a 4-stage pipeline defined in `.github/workflows/pipeline.yml`:

1. **Lint (`ubuntu-latest`)** — Runs `pyflakes` for unused imports/names, compiles all Python files with `py_compile`, and validates `deploy/update.sh` with `bash -n`.
2. **Test (`ubuntu-latest` Python 3.10 & 3.12, `windows-latest` Python 3.12)** — Runs `python -m unittest discover -s tests -v`.
3. **Deploy to AWS VM (`main` push only)** — Connects over SSH using GitHub Actions Secrets and executes `deploy/update.sh` to check out the tested commit, compile code, and restart `chat-server` and `chat-web`. If any service fails to become `active`, it automatically rolls back to the previous commit.
4. **Smoke test live site** — Executes `deploy/smoke_test.py` from GitHub's runner to verify `https://16.171.1.43.nip.io`, `/api/ice`, and a live TCP socket login on port `5000`.

## Required GitHub Secrets and Variables

- **Secrets:** `VM_HOST` (`16.171.1.43`), `VM_USER` (`ubuntu`), `VM_SSH_KEY` (private key), `VM_KNOWN_HOSTS` (`ssh-keyscan -H 16.171.1.43`)
- **Variable:** `CHAT_PUBLIC_HOST` (`16.171.1.43.nip.io`)
