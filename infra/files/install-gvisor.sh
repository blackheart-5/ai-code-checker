#!/bin/bash
# Runs once when a sandbox node starts, before it joins the cluster.
# Terraform fills in the release and its checksum.
set -euo pipefail

URL="https://storage.googleapis.com/gvisor/releases/release/${release}/$(uname -m)"
cd "$(mktemp -d)"
dnf install -y -q zstd tar
curl -fsSL --retry 5 -O "$URL/gvisor.tar.zstd"
echo "${sha512}  gvisor.tar.zstd" | sha512sum -c -
tar --zstd -xf gvisor.tar.zstd -C /usr/local/bin

# record files opened, connections and programs started, where the sandbox cannot reach
mkdir -p /etc/containerd /var/log/runsc
cat > /etc/containerd/runsc.toml <<'SETTINGS'
[runsc_config]
  strace = "true"
  strace-syscalls = "openat,connect,execve"
  debug-log = "/var/log/runsc/%ID%/"
SETTINGS
runsc --version
