# AI Code Checker

A project to run untrusted code safely in a locked-down Kubernetes sandbox.

**Status:** The sandbox works and has automated tests. The sandbox can reach only an allowlist proxy, which decides which sites it can connect to. A first version of the checker runs a Python project's tests inside the sandbox. It does not yet report what the code tried to do.

## How it works so far

![Animation: a package download from PyPI passes through the proxy. A request to example.com and a POST to PyPI are blocked by the proxy. A direct connection is stopped by the network policy.](docs/how-it-works.svg)

Solid lines are working routes. Dashed lines to other sites are blocked routes. Dashed text boxes are planned work.

## How the sandbox is protected

Each layer covers a different risk, so one failure does not expose everything.

| Risk | Protection | Where |
|---|---|---|
| Code attacks the node's kernel | gVisor handles the code's system calls | `runtimeclass.yaml`, `setup-gvisor.sh` |
| Code sends data out or downloads tools | Network policies, enforced by Calico, block everything except the proxy | `deny-all.yaml`, `proxy-policies.yaml` |
| Code connects to an unapproved site | The proxy allows only listed sites and logs every decision | `proxy.yaml`, `proxy/allowlist.py` |
| Code gains extra privileges | Non-root user, no Linux capabilities, no privilege escalation, seccomp filter | `sandbox-pod.yaml` |
| Code changes the container's files | Read-only root filesystem | `sandbox-pod.yaml` |
| Code calls the Kubernetes API | No API token in the pod | `sandbox-pod.yaml` |
| Code uses too many resources | CPU and memory limits, plus a quota for the namespace | `sandbox-pod.yaml`, `namespace.yaml` |
| Someone deploys an unsafe pod | The namespace enforces the `restricted` security level | `namespace.yaml` |

These files are in `k8s/`, except `proxy/allowlist.py`.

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

**4. Start the proxy**

The proxy needs its own certificate and private key. mitmproxy creates them in `proxy/conf/` the first time you run the local command in [Allowlist proxy](#allowlist-proxy). You can stop it straight away.

```
kubectl apply -f k8s/proxy.yaml
kubectl create configmap proxy-addon -n proxy --from-file=proxy/allowlist.py
kubectl create secret generic proxy-ca -n proxy --from-file=proxy/conf/mitmproxy-ca.pem
kubectl create configmap proxy-cert -n sandbox --from-file=proxy/conf/mitmproxy-ca-cert.pem
kubectl apply -f k8s/proxy-policies.yaml
kubectl rollout status deployment/proxy -n proxy --timeout=180s
```

gVisor is installed inside the node, so repeat every step if you recreate the cluster.

## Tests

```
kubectl apply -f tests/allow-control.yaml
python -m pip install pytest pyyaml
python -m pytest tests -v
```

The tests start real pods. The isolation tests use `sandbox-pod.yaml`, where each pod reports what it could do from the inside. The proxy tests use `pip-test.yaml` and check what the proxy logged during that run.

| Test | What it checks |
|---|---|
| `test_network_works_without_policy` | A control pod with an exception to the policy can reach the internet |
| `test_network_is_blocked` | The sandbox pod cannot reach the internet directly |
| `test_runs_as_non_root` | Code runs as user and group 1000 |
| `test_uses_gvisor` | The kernel the code sees is gVisor's |
| `test_root_unwritable` | Code cannot write to `/var/tmp`, which is writable when the read-only setting is off |
| `test_no_kubernetes_token` | There is no API token in the pod |
| `test_proxy_pypi` | The proxy lets the sandbox connect to `pypi.org` |
| `test_proxy_example` | The proxy refuses `example.com` with a 403 |
| `test_pip_install_works` | `pip install` works through the proxy |
| `test_package_download_is_logged` | The proxy logs the package download as allowed |
| `test_connect_example` | The proxy logs the connection to `example.com` as blocked |
| `test_post_pypi` | The proxy logs a `POST` to `pypi.org` as blocked |

The control pod matters because a broken internet connection would also look like a blocked network. The two pods differ only in name and label, so the comparison shows that the policy is doing the blocking.

Last run on 2026-12-31: 12 passed ([full output](results/phase2.txt)), with kind v0.33.0, Kubernetes v1.37.0, Calico v3.31.0 and gVisor release-20261230.0.

## Allowlist proxy

`proxy/allowlist.py` is a [mitmproxy](https://mitmproxy.org/) addon that allows requests to `pypi.org` and `files.pythonhosted.org` only. It logs every decision as JSON and answers anything else with a 403.

It checks both the real destination and the `Host` header, so a request cannot reach an allowed server while claiming to be for another site.

It also allows only `GET` and `HEAD` requests, so code cannot `POST` data to an allowed site. Data could still be hidden in a web address, so the log includes the path of every request.

In the cluster, the proxy runs in its own namespace, away from the untrusted code. Only the sandbox can connect to it. It can reach DNS and public addresses on port 443, but not private networks.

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

### Installing packages from inside the sandbox

The proxy decrypts HTTPS so it can check each request, and presents its own certificate. The sandbox gets only the public certificate, so `pip` can trust the proxy. The private key stays with the proxy.

```
kubectl apply -f k8s/pip-test.yaml
kubectl logs -f pip-test -n sandbox
```

On 2026-12-31 this installed `requests` through the proxy, and a request to `example.com` was blocked with a 403.

## Checking a project

```
python -m runner check samples/clean
```

This sends a project folder to the cluster and runs a Kubernetes Job with three stages. If a stage fails, the later ones do not run.

| Stage | What it does |
|---|---|
| `unpack` | Extracts the code |
| `install` | Installs `pytest` and the packages in `requirements.txt` through the proxy |
| `test` | Runs `pytest` |

All three stages have the same protections as the sandbox pod. The exit codes are saved in `report.json`, and the job and code are deleted from the cluster afterwards.

Results for the three samples on 2026-12-31:

| Sample | `unpack` | `install` | `test` |
|---|---|---|---|
| `samples/clean`: tests pass | 0 | 0 | 0 |
| `samples/failing`: a test fails | 0 | 0 | 1 |
| `samples/broken`: a package does not exist | 0 | 1 | did not run |

A project can be up to about 1 MB when compressed.

To check that nothing was left behind:

```
kubectl get jobs,configmaps -n sandbox
```

After these three runs there were no jobs, and only two ConfigMaps: `proxy-cert`, which holds the proxy's public certificate, and `kube-root-ca.crt`, which Kubernetes adds to every namespace.

## Problems solved

[ERRORS.md](ERRORS.md) records each problem, its cause and its fix. Two examples:

- **The network policy blocked nothing.** It was applied correctly, but the cluster's default network plugin was not enforcing it. Switching to Calico fixed it.
- **The gVisor check failed while gVisor was working.** The check used `dmesg`, which the locked-down pod is not allowed to run. It now reads the kernel name instead.

## Next

- Add the proxy's events to `report.json`, labelled by stage
- Test that the time limit stops an endless loop
