#!/bin/bash
# Builds the memory sample: boots Ubuntu 24.04 in QEMU, runs three agents, dumps RAM, builds the symbol table.
set -ex
here=$(cd "$(dirname "$0")" && pwd); out=${1:-$here/out}; mkdir -p "$out"; cd "$out"
wget -q https://cloud-images.ubuntu.com/releases/noble/release/ubuntu-24.04-server-cloudimg-amd64.img -O disk.img
# The image's package list names its kernel, so the symbol table is built while the VM runs
rel=$(curl -s https://cloud-images.ubuntu.com/releases/noble/release/ubuntu-24.04-server-cloudimg-amd64.manifest | grep -oE 'linux-image-[0-9][^[:space:]]*' | head -1 | sed 's/linux-image-//')
symbols() {
  base=http://ddebs.ubuntu.com/pool/main/l/linux
  deb=$(curl -s $base/ | grep -oE "linux-image-unsigned-$rel-dbgsym_[^\"]*_amd64.ddeb" | head -1)
  wget -q "$base/$deb"; dpkg-deb --fsys-tarfile "$deb" | tar x --wildcards "./usr/lib/debug/boot/vmlinux-*"; rm "$deb"
  go install github.com/volatilityfoundation/dwarf2json@latest || { git clone -q https://github.com/volatilityfoundation/dwarf2json; (cd dwarf2json && go build -o ../d2j); }
  d=$(go env GOPATH)/bin/dwarf2json; [ -x "$d" ] || d=./d2j
  mkdir -p symbols/linux; "$d" linux --elf usr/lib/debug/boot/vmlinux-$rel | xz -T0 -1 > symbols/linux/ubuntu-$rel.json.xz
}
symbols > symbols.log 2>&1 & building=$!
qemu-img resize disk.img +4G
{ echo '#cloud-config'; echo 'write_files:'
  for f in mock_model.py gated_agent.py mcp_server.py mcp_agent.py guest.sh; do
    echo "- {path: /opt/sample/$f, permissions: '0755', encoding: b64, content: $(base64 -w0 "$here/$f")}"; done
  echo 'runcmd: [[bash, /opt/sample/guest.sh]]'; } > user-data
echo 'instance-id: sample' > meta-data; cloud-localds seed.img user-data meta-data
sudo qemu-system-x86_64 -enable-kvm -cpu host -smp 2 -m 1536 -display none -drive file=disk.img,if=virtio -drive file=seed.img,if=virtio,format=raw \
  -nic user,model=virtio-net-pci -serial file:serial.log -monitor unix:mon.sock,server,nowait -daemonize
for i in $(seq 100); do sudo grep -q SAMPLE-READY serial.log && break; sleep 5; done
sudo tail -n 130 serial.log; sudo grep -q SAMPLE-READY serial.log
printf 'stop\ndump-guest-memory %s/sample.elf\nquit\n' "$out" | sudo socat -t 300 - UNIX-CONNECT:mon.sock
sudo chown "$USER" sample.elf serial.log; ls -lh sample.elf
grep -aq "^$rel" serial.log  # the VM really booted that kernel
wait $building || { cat symbols.log; exit 1; }
rm -rf usr disk.img; ls -lh symbols/linux
