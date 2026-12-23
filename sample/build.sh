#!/bin/bash
# Builds the memory sample: boots Ubuntu 24.04 in QEMU, runs three agents, dumps RAM, fetches the symbol table.
set -ex
here=$(cd "$(dirname "$0")" && pwd); out=${1:-$here/out}; mkdir -p "$out"; cd "$out"
# Pinned: a dated Ubuntu image, and the symbol table published for that image's kernel
image=https://cloud-images.ubuntu.com/releases/noble/release-20261017/ubuntu-24.04-server-cloudimg-amd64
wget -q $image.img -O disk.img
rel=$(curl -s $image.manifest | grep -oE 'linux-image-[0-9][^[:space:]]*' | head -1 | sed 's/linux-image-//')
mkdir -p symbols/linux
curl -sL https://raw.githubusercontent.com/Abyss-W4tcher/volatility3-symbols/master/banners/banners_plain.json |
  jq -r --arg k "Linux version $rel " '.linux // . | to_entries[] | select((.key | startswith($k)) and (.key | contains("24.04"))) | .value[0]' | head -1 |
  xargs curl -sLf -o symbols/linux/ubuntu-$rel.json.xz
qemu-img resize disk.img +4G
{ echo '#cloud-config'; echo 'write_files:'
  for f in mock_model.py gated_agent.py mcp_server.py mcp_agent.py guest.sh; do
    echo "- {path: /opt/sample/$f, permissions: '0755', encoding: b64, content: $(base64 -w0 "$here/$f")}"; done
  echo 'runcmd: [[bash, /opt/sample/guest.sh]]'; } > user-data
echo 'instance-id: sample' > meta-data; cloud-localds seed.img user-data meta-data
sudo qemu-system-x86_64 -enable-kvm -cpu host,la57=off -smp 2 -m 1536 -display none -drive file=disk.img,if=virtio -drive file=seed.img,if=virtio,format=raw \
  -nic user,model=virtio-net-pci -serial file:serial.log -monitor unix:mon.sock,server,nowait -daemonize
for i in $(seq 60); do sudo grep -q SAMPLE-READY serial.log && break; sleep 5; done
sudo chown "$USER" serial.log; tail -n 130 serial.log; sudo grep -q SAMPLE-READY serial.log
printf 'stop\ndump-guest-memory %s/sample.elf\nquit\n' "$out" | sudo socat -t 300 - UNIX-CONNECT:mon.sock
sudo chown "$USER" sample.elf; ls -lh sample.elf
tr -d "\r" < serial.log | grep -aqx "$rel"  # the VM really booted that kernel
rm -f disk.img; ls -lh symbols/linux
