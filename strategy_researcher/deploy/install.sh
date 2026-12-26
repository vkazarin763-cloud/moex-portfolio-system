#!/bin/bash
# Install only the new research observer, never existing VPS services.
set -euo pipefail
umask 077
sha=${1:-}
[[ $EUID -eq 0 && $sha =~ ^[0-9a-f]{40}$ && ${2:-} == --reuse-market-data-secret ]] || { echo 'Run as root with pinned commit and --reuse-market-data-secret'; exit 2; }
release="/opt/moex/strategy-researcher-release-${sha:0:12}"
root=/opt/moex/runtime/strategy-researcher
service=/etc/systemd/system/moex-strategy-researcher.service
timer=/etc/systemd/system/moex-strategy-researcher.timer
envfile=/etc/moex/strategy-researcher.env
source_env=/etc/moex/impulse.env
[[ "$(realpath "$(dirname "${BASH_SOURCE[0]}")/../..")" == "$release" && -r "$source_env" ]] || { echo 'Unexpected release or absent market-data source'; exit 2; }
for f in "$service" "$timer" "$envfile"; do [[ ! -e "$f" ]] || { echo "Already exists: $f; will not overwrite"; exit 2; }; done
[[ $(grep -c '^FINAM_API_SECRET=' "$source_env") -eq 1 ]] || { echo 'Expected exactly one market-data secret definition; no secret printed'; exit 2; }
getent passwd moex >/dev/null
[[ $(df -Pk /opt | awk 'NR==2 {print $4}') -ge 1572864 ]] || { echo 'Need 1.5 GiB free disk'; exit 2; }
[[ $(awk '/^MemAvailable:/ {print $2}' /proc/meminfo) -ge 262144 ]] || { echo 'Need 256 MiB available RAM at install'; exit 2; }
cd "$release"
sudo -u moex -H env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$release" /usr/bin/python3 -m unittest strategy_researcher.test_researcher strategy_researcher.test_ledger strategy_researcher.test_composite strategy_researcher.test_finam strategy_researcher.test_paper strategy_researcher.test_observer strategy_researcher.test_queue -q
[[ ! -e "$root" ]] || { echo 'Runtime already exists; preserve and inspect before installing'; exit 2; }
install -d -m 700 -o moex -g moex "$root"
rollback() {
  rc=$?
  if [[ $rc -ne 0 ]]; then
    systemctl disable --now moex-strategy-researcher.timer >/dev/null 2>&1 || true
    rm -f "$service" "$timer" "$envfile"
    systemctl daemon-reload || true
    echo 'New unit setup rolled back; release and empty/partial runtime preserved.'
  fi
  exit "$rc"
}
trap rollback EXIT
# Copy only one secret assignment without printing it. New file root-readable only.
install -m 600 -o root -g root /dev/null "$envfile"
grep '^FINAM_API_SECRET=' "$source_env" > "$envfile"
# Source code is pinned/read-only; runtime is independent.
sed "s|@RELEASE@|$release|g" strategy_researcher/deploy/moex-strategy-researcher.service > "$service"
install -m 644 strategy_researcher/deploy/moex-strategy-researcher.timer "$timer"
chmod 644 "$service"
systemd-analyze verify "$service" "$timer"
systemctl daemon-reload
systemctl enable --now moex-strategy-researcher.timer
systemctl --no-pager show moex-strategy-researcher.service -p Id -p ExecStart -p ActiveState -p User -p MemoryMax -p CPUQuotaPerSecUSec
systemctl --no-pager list-timers --all | grep 'moex-strategy-researcher.timer'
trap - EXIT
echo 'RESEARCH OBSERVER INSTALLED; real market-data validation waits for the next eligible session.'
