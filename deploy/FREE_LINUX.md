# Run Trading Echo on an Oracle Always Free VM

Use a private GitHub repository with the Trading Echo source at the root and a
`main` branch. Connect that repository to Codex so you can request changes here.
Once a change is reviewed and merged into `main`, the VM fetches it within about
five minutes, runs tests and restarts the running services if they pass.

## Create the VM

In [Oracle Cloud](https://cloud.oracle.com/), create a Compute instance in your
home region. Select an **Always Free-eligible** shape and an Ubuntu Linux image
matching the shape's CPU architecture. If using Ampere A1, start with 1 OCPU and
6 GB RAM. Keep the boot disk within your free allowance and verify that the
console identifies all selected resources as Always Free eligible. Capacity is
subject to availability, and Oracle may reclaim idle free instances.

Use an SSH key and connect to the VM using the details shown in the Oracle
console. Keep the public key and the VM hostname handy and keep the private key
on your computer. The scanner and bot only need outbound API access. They need
no inbound application ports.

## Set up the repository and services

Run the following on the VM as your normal Ubuntu user. Use GitHub's
[read-only deploy key instructions](https://docs.github.com/en/authentication/connecting-to-github-with-ssh/managing-deploy-keys#deploy-keys)
to give the VM access to the private repository. Verify GitHub's SSH host key
on first connection using its
[published fingerprints](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/githubs-ssh-key-fingerprints).
Install Python 3.13 with [uv](https://docs.astral.sh/uv/getting-started/installation/)
if it is unavailable on your image.

```sh
sudo apt update
sudo apt install -y git ca-certificates
git clone git@github.com:YOUR_ACCOUNT/YOUR_REPOSITORY.git "$HOME/TradingEcho"
cd "$HOME/TradingEcho"
uv python install 3.13
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python -m unittest discover -s tests -v

umask 077
test -f .env || cp .env.example .env
chmod 600 .env
nano .env
```

Put your existing Webull keys, Discord webhook, bot token and guild ID in the
VM's local `.env`. Include the operator role ID if you use it. With your local
Windows scanner and bot stopped, you can copy `scanner_settings.db` for existing
Discord watchlist overrides and scanner pause state. Copy `signal_journal.db`,
`market_history.db`, and `alert_history.json` as needed to keep those records.
Keep these files in the VM checkout and outside Git.

```sh
.venv/bin/python api_probe.py
mkdir -p ~/.config/systemd/user
cp deploy/trading-echo{,-discord,-update}.service deploy/trading-echo-update.timer ~/.config/systemd/user/
sudo loginctl enable-linger "$USER"
systemctl --user daemon-reload
systemctl --user enable --now trading-echo.service trading-echo-discord.service trading-echo-update.timer
systemctl --user status trading-echo.service trading-echo-discord.service trading-echo-update.timer
```

Try `/watchlist action:list` from your phone after startup. Check scanner and bot
logs with `journalctl --user -u trading-echo.service -u trading-echo-discord.service -n 50`.
To check an update immediately, run
`systemctl --user start trading-echo-update.service` and inspect
`journalctl --user -u trading-echo-update.service -n 50`.

Only changes that fast-forward the checkout and pass the tests are deployed.
Updates that modify `requirements.txt` need a manual dependency rollout. To
keep the normal automated update path, leave the VM's tracked files untouched.
If an update changes a systemd service file or timer, recopy the definitions
and reload systemd.
