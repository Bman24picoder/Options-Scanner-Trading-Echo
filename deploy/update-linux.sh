#!/usr/bin/env bash
# Test the fetched revision before updating the running checkout.
set -euo pipefail
cd "${1:-$HOME/TradingEcho}"
exec 9>.git/trading-echo-deploy.lock
flock 9

restart_services() {
    systemctl --user try-restart trading-echo.service trading-echo-discord.service
    rm -f .git/trading-echo-restart-pending
}

git diff --quiet HEAD --
if [[ "$(git branch --show-current)" != main ]]; then
    echo "Deploy from the main branch." >&2
    exit 1
fi

git fetch origin main
current=$(git rev-parse HEAD)
candidate=$(git rev-parse FETCH_HEAD)
if [[ "$candidate" == "$current" ]]; then
    if [[ -f .git/trading-echo-restart-pending ]]; then
        restart_services
    fi
    exit 0
fi
if ! git merge-base --is-ancestor "$current" "$candidate"; then
    echo "Update refused because main cannot fast-forward." >&2
    exit 1
fi
if ! git diff --quiet "$current" "$candidate" -- requirements.txt; then
    echo "Update includes dependency changes. A manual dependency rollout is required." >&2
    exit 1
fi

staging=$(mktemp -d)
trap 'rm -rf -- "$staging"' EXIT
git archive "$candidate" | tar -xf - -C "$staging"
# Ignore any global Python module paths so tests exercise only the staged code.
python="$PWD/.venv/bin/python"
(cd "$staging" && "$python" -E -m unittest discover -s tests -v)
touch .git/trading-echo-restart-pending
git merge --ff-only "$candidate"
restart_services
echo "Deployed $candidate"
