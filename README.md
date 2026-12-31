# AI Code Checker

A project to run untrusted code safely in a locked-down Kubernetes sandbox.

**Status:** The sandbox works and has automated tests. The allowlist proxy works on its own but is not connected to the sandbox yet. The code checker is not built yet.

## How the sandbox is protected

Each layer covers a different risk, so one failure does not expose everything.

| Risk | Protection | Where |
|---|---|---|
| Code attacks the node's kernel | gVisor handles the code's system calls | `runtimeclass.yaml`, `setup-gvisor.sh` |
| Code sends data out or downloads tools | Network policy blocks all traffic, enforced by Calico | `deny-all.yaml` |
| Code gains extra privileges | Non-root user, no Linux capabilities, no privilege escalation, seccomp filter | `sandbox-pod.yaml` |
| Code changes the container's files | Read-only root filesystem | `sandbox-pod.yaml` |
| Code calls the Kubernetes API | No API token in the pod | `sandbox-pod.yaml` |
| Code uses too many resources | CPU and memory limits, plus a quota for the namespace | `sandbox-pod.yaml`, `namespace.yaml` |
| Someone deploys an unsafe pod | The namespace enforces the `restricted` security level | `namespace.yaml` |

All of these files are in `k8s/`.

Code can still write to `/tmp` and `/dev/shm`. Both are in memory, so the files disappear with the pod.

## Setup

You need Docker, [kind](https://kind.sigs.k8s.io/), `kubectl` and Python 3. Run these commands from the project folder.

**1. Create the cluster and install Calico**

```
kind create cluster --name checker --config k8s/kind-config.yaml
kubectl apply -f https://raw.githubusercontent.com/projectcalico/calico/v3.31.0/manifests/calico.yaml
kubectl wait --for=condition=Ready node --all --timeout=300s
```

**2. Install gVisor on the node**

```
docker cp k8s/setup-gvisor.sh checker-control-plane:/setup-gvisor.sh
docker exec checker-control-plane sh -c "tr -d '\r' < /setup-gvisor.sh | bash"
```

**3. Create the sandbox rules**

```
kubectl apply -f k8s/namespace.yaml
kubectl apply -f k8s/runtimeclass.yaml -f k8s/deny-all.yaml
```

gVisor is installed inside the node, so repeat every step if you recreate the cluster.

## Tests

```
python -m pip install pytest pyyaml
python -m pytest tests -v
```

The tests start real pods from `sandbox-pod.yaml`. Each pod reports what it could do from the inside, and the tests check that report.

| Test | What it checks |
|---|---|
| `test_network_works_without_policy` | A control pod outside the policy can reach the internet |
| `test_network_is_blocked` | The sandbox pod cannot |
| `test_runs_as_non_root` | Code runs as user and group 1000 |
| `test_uses_gvisor` | The kernel the code sees is gVisor's |
| `test_root_unwritable` | Code cannot write to `/var/tmp`, which is writable when the read-only setting is off |
| `test_no_kubernetes_token` | There is no API token in the pod |

The control pod matters because a broken internet connection would also look like a blocked network. The two pods differ only in name and label, so the comparison shows that the policy is doing the blocking.

Last run on 2026-12-31: 6 passed in 50 seconds ([full output](results/phase1.txt)), with kind v0.33.0, Kubernetes v1.37.0, Calico v3.31.0 and gVisor release-20261230.0.

## Allowlist proxy

`proxy/allowlist.py` is a [mitmproxy](https://mitmproxy.org/) addon that allows requests to `pypi.org` and `files.pythonhosted.org` only. It logs every decision as JSON and answers anything else with a 403.

It checks both the real destination and the `Host` header, so a request cannot reach an allowed server while claiming to be for another site.

To run it locally:

```
mitmdump -q --listen-host 127.0.0.1 --listen-port 8899 --set confdir=proxy/conf -s proxy/allowlist.py
```

Checked by hand with `curl` on 2026-12-31:

| Request | Result |
|---|---|
| `https://pypi.org/simple/requests/` | Allowed (200) |
| `https://example.com` | Blocked (403) |
| `https://1.1.1.1` | Blocked (403) |
| `https://pypi.org/` with `Host: evil.example` | Blocked |

`proxy/conf/` holds the proxy's private key, so it is not committed.

## Problems solved

[ERRORS.md](ERRORS.md) records each problem, its cause and its fix. Two examples:

- **The network policy blocked nothing.** It was applied correctly, but the cluster's default network plugin was not enforcing it. Switching to Calico fixed it.
- **The gVisor check failed while gVisor was working.** The check used `dmesg`, which the locked-down pod is not allowed to run. It now reads the kernel name instead.

## Next

- Connect the sandbox to the proxy, so allowed downloads work and everything else stays blocked
- Add automated tests for the proxy
- Build the code checker that runs submitted code in the sandbox
