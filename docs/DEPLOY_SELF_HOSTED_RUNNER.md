# Deploy via GitHub Actions on the VPS (self-hosted runner)

GitHub still **schedules** workflows and stores logs; the **job runs on your Oracle VPS** instead of `ubuntu-latest`. No `ECHODUB_VPS_*` SSH secrets are required for deploy.

Do **not** put Telegram tokens, allow-list ids, or SSH private keys in this file or in workflow YAML — use GitHub Secrets / VPS `.env` only.

## Before you switch

1. In the repo: **Settings → Actions → General** — allow workflows (and fork PRs if you use them) per your policy.
2. **Disable** the workflow **Deploy EchoDub bot to VPS** (`deploy-echodubbot.yml`) when this self-hosted path is active, or every push that matches path filters will run **both** workflows and deploy twice. Use **Actions → select workflow → … → Disable workflow**.

## Enable push-triggered deploys

The workflow starts as **`workflow_dispatch` only** so jobs do not queue forever before a runner exists. After the runner is online and labeled, edit `.github/workflows/deploy-echodubbot-selfhosted.yml` and **uncomment** the `push:` block (and disable the SSH-based workflow if you use self-hosted for pushes).

## Install the runner on the VPS

Follow GitHub’s docs: [Adding self-hosted runners](https://docs.github.com/en/actions/hosting-your-own-runners/managing-self-hosted-runners/adding-self-hosted-runners).

Typical flow:

1. On the VPS (as a dedicated user, e.g. `runner` or `ubuntu`), download and configure the runner for **organization/repo** `dembow-ai/EchoDubBot`.
2. At setup, add **labels** so only this machine picks EchoDub deploy jobs, e.g. `echodubbot`, `oracle-vps`.
3. Install and start the runner as a **service** so it survives reboot (`./svc.sh install` then `./svc.sh start`).

The workflow uses:

```yaml
runs-on: [self-hosted, echodubbot]
```

Change labels in `.github/workflows/deploy-echodubbot-selfhosted.yml` to match what you configured on the runner.

## Sudo

The deploy step runs `sudo install` and `sudo systemctl restart echodubbot`. Grant the runner user **passwordless sudo** only for those commands (or for `/bin/install` and `systemctl` targeting `echodubbot`), e.g. via `/etc/sudoers.d/github-runner-echodub`.

## What the job does

Checks out the repo on the runner machine, copies:

- `scripts/echodubbot_bot.py` → `/root/bots/echodubbot/bot.py`
- `scripts/vps_reset_allowlist_keep_one.py` → `/root/bots/echodubbot/vps_reset_allowlist_keep_one.py`
- `ACCESS_AND_INVITES*.txt` → same names under `/root/bots/echodubbot/`

Then restarts `echodubbot` and runs `py_compile` on `bot.py`.

## Alternative: no GitHub Actions at all

If you want **zero** GitHub CI, use a **cron** or **systemd timer** on the VPS: `git pull` in a clone of the repo, then the same `install` + `restart` commands. You lose push-triggered deploys unless you add a small webhook listener.
