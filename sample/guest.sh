#!/bin/bash
# Runs inside the throwaway VM (cloud-init, as root)
# The login prompt resets the serial console and would cut this script off
systemctl mask --now serial-getty@ttyS0
exec > /var/log/sample.log 2>&1
set -x
cd /opt/sample
apt-get update -q; apt-get install -yq python3-venv
python3 -m venv /opt/v; /opt/v/bin/pip -q install anthropic "mcp<2"
curl -sL https://github.com/openai/codex/releases/latest/download/codex-x86_64-unknown-linux-musl.tar.gz | tar xz -C /usr/local/bin
mv /usr/local/bin/codex-x86_64-unknown-linux-musl /usr/local/bin/codex; codex --version
/opt/v/bin/pip freeze | grep -iE '^(anthropic|mcp)='
sudo -u ubuntu mkdir -p /home/ubuntu/.codex /home/ubuntu/w
cat > /home/ubuntu/.codex/config.toml <<'C'
model = "scripted"
model_provider = "local"
[model_providers.local]
name = "local"
base_url = "http://127.0.0.1:8099/v1"
wire_api = "responses"
C
S="sudo -u ubuntu -H"
$S python3 mock_model.py > /tmp/mock.log 2>&1 &
sleep 2
(cd /home/ubuntu/w; $S codex exec --skip-git-repo-check --dangerously-bypass-approvals-and-sandbox "Check this machine." < /dev/null > /tmp/codex.log 2>&1 &)
$S /opt/v/bin/python gated_agent.py > /tmp/gated.log 2>&1 &
$S /opt/v/bin/python mcp_agent.py > /tmp/mcp.log 2>&1 &
$S /opt/v/bin/python mcp_agent.py history > /tmp/history.log 2>&1 &
sleep 25
tail -n 30 /tmp/*.log; ls -l /etc/agent-was-here; ps axfo pid,ppid,args | grep -v '\]$' | tail -30; uname -r
cat /var/log/sample.log > /dev/ttyS0
echo SAMPLE-"READY" > /dev/ttyS0
