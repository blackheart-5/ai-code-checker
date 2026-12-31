# Installs gVisor on the kind node. Run this inside the node, not on Windows.

# stop if any command fails or a variable is missing
set -eu

# where to download gVisor from (uname -m fills in the processor type)
URL="https://storage.googleapis.com/gvisor/releases/release/latest/$(uname -m)"
# containerd's settings file
CONFIG=/etc/containerd/config.toml

# skip the download if gVisor is already installed
if ! command -v runsc > /dev/null; then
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
fi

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

# tell gVisor to record files opened, connections and programs started.
# The record stays on the node, where the untrusted code can't reach it.
cat > /etc/containerd/runsc.toml <<EOF
[runsc_config]
  strace = "true"
  strace-syscalls = "openat,connect,execve"
  debug-log = "/var/log/runsc/%ID%/"
EOF
mkdir -p /var/log/runsc

if ! grep -q 'runtimes.runsc.options' "$CONFIG"; then
  cat >> "$CONFIG" <<EOF
[plugins."$PLUGIN".containerd.runtimes.runsc.options]
  TypeUrl = "io.containerd.runsc.v1.options"
  ConfigPath = "/etc/containerd/runsc.toml"
EOF
fi

# restart containerd so it reads the new settings
systemctl restart containerd
echo "gVisor installed"
