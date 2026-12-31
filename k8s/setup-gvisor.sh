# Installs gVisor on the kind node. Run this inside the node, not on Windows.

# stop if any command fails or a variable is missing
set -eu

# where to download gVisor from (uname -m fills in the processor type)
URL="https://storage.googleapis.com/gvisor/releases/release/latest/$(uname -m)"
# containerd's settings file
CONFIG=/etc/containerd/config.toml

cd /root

# install zstd, the tool that unpacks the bundle
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq zstd

# download the bundle and its checksum
curl -fsSLO "$URL/gvisor.tar.zstd"
curl -fsSLO "$URL/gvisor.tar.zstd.sha512"

# check the download isn't damaged
sha512sum -c gvisor.tar.zstd.sha512

# unpack it to where programs live, then delete the download
tar --zstd -xf gvisor.tar.zstd -C /usr/local/bin
rm gvisor.tar.zstd gvisor.tar.zstd.sha512

# the setting's name depends on the version of containerd's settings file
if grep -q '^version = 3' "$CONFIG"; then
  PLUGIN="io.containerd.cri.v1.runtime"
else
  PLUGIN="io.containerd.grpc.v1.cri"
fi

# tell containerd about gVisor, but only if it isn't there already
if ! grep -q 'runtimes.runsc' "$CONFIG"; then
  cat >> "$CONFIG" <<EOF

[plugins."$PLUGIN".containerd.runtimes.runsc]
  runtime_type = "io.containerd.runsc.v1"
EOF
fi

# restart containerd so it reads the new settings
systemctl restart containerd
echo "gVisor installed"
