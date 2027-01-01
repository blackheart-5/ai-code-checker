# AI Code Checker

Shows what a pull request **does**, not just what it says. It runs the old and new versions of a project in a locked-down Kubernetes sandbox and reports the new behavior, such as an attempt to steal credentials.

[![Demo that plays by itself: a test pull request tries to steal AWS keys, the sandbox blocks it, and the checker comments with what the new code did.](docs/images/demo.webp)](https://github.com/user-attachments/assets/bff418c8-473e-41cc-b114-59c0e9ed5a68)

*Demo (97 seconds, no sound, repeats), recorded on the real system. It shows a pull request being checked on AWS, a program that fails to break out of the sandbox, and an automatic deploy. Slow parts are sped up, and labeled. The attack is a test, and the keys are fake. To pause or rewind, [open the video](https://github.com/user-attachments/assets/bff418c8-473e-41cc-b114-59c0e9ed5a68) or [download it](docs/demo.mp4?raw=true).*

![The checker's comment. It says the pull request needs review, because it tried to send decoy AWS credentials to example.com, opened the credentials file, sent a POST request to PyPI and tried to skip the proxy.](docs/images/comment.png)

*The comment on a real pull request, checked on AWS. The project's own tests pass, but the checker still catches what the code did. I wrote this pull request to test it.*

**Status:** It works with real GitHub, on one computer and on AWS. On 31 December 2026 it checked a real pull request from AWS and commented 33 seconds after GitHub sent the message. GitHub Actions deploys it, and has recovered from a broken version in a test.

## How it works so far

![Animation: a package download from PyPI passes through the proxy. A request to example.com and a POST to PyPI are blocked by the proxy. A direct connection is stopped by the network policy. Below, a pull request goes from GitHub to the API, the queue and the worker, and comes back as a comment.](docs/how-it-works.svg)

Solid lines are working routes. Dashed lines to other sites are blocked routes.

**It has been run end to end.** In the automated test, which uses a stand-in for GitHub, the API answered in 0.09 seconds and the check finished about two minutes later:

![Terminal output of the end-to-end test: the API accepts the message with a 202, the worker checks the pull request, and the test passes.](docs/images/end-to-end.png)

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
| Code runs forever | A time limit stops the pod | `check-job.yaml` |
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
kubectl create configmap proxy-addon -n proxy --from-file=proxy/allowlist.py --from-file=proxy/decoys.py
kubectl create secret generic decoy-key -n proxy --from-literal=key="$(python -c 'import secrets; print(secrets.token_hex(32))')"
kubectl create secret generic proxy-ca -n proxy --from-file=proxy/conf/mitmproxy-ca.pem
kubectl create configmap proxy-cert -n sandbox --from-file=proxy/conf/mitmproxy-ca-cert.pem
kubectl apply -f k8s/proxy-policies.yaml
kubectl rollout status deployment/proxy -n proxy --timeout=180s
```

**5. Start the activity reader**

```
kubectl apply -f k8s/tracer.yaml
kubectl create configmap tracer-script -n monitor --from-file=tracer/read_trace.py
kubectl rollout status daemonset/tracer -n monitor --timeout=60s
```

gVisor is installed inside the node, so repeat every step if you recreate the cluster.

## Tests

```
kubectl apply -f tests/allow-control.yaml
docker compose up -d --wait
python -m pip install -r requirements-dev.txt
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
| `test_proxy_drops_traffic_that_is_not_http` | The proxy does not pass on traffic that is not a web request |
| `test_post_pypi` | The proxy logs a `POST` to `pypi.org` as blocked |

The control pod matters because a broken internet connection would also look like a blocked network. The two pods differ only in name and label, so the comparison shows that the policy is doing the blocking.

`tests/test_runner.py` runs the sample projects in the sandbox. It checks that the harmless ones pass, that every risky action in `samples/sneaky` is reported, that an endless loop is stopped, and that nothing is left in the cluster. `tests/unit` needs no cluster and finishes in seconds.

`tests/backend` tests the API and worker with a real database and queue. One test, `test_end_to_end.py`, also needs the cluster. To leave it out, add `-m "not cluster"`.

Last run on 2026-12-31: 91 passed (44 unit, 13 sandbox and proxy, 8 runner, 26 backend), in separate groups. The output is in [`results/tests.txt`](results/tests.txt). Versions: kind v0.33.0, Kubernetes v1.37.0, Calico v3.31.0 and gVisor release-20261230.0.

## Allowlist proxy

`proxy/allowlist.py` is a [mitmproxy](https://mitmproxy.org/) addon that allows requests to `pypi.org` and `files.pythonhosted.org` only. It logs every decision as JSON and answers anything else with a 403.

For a site that is not approved, it still lets the code open a connection to the proxy, so it can record what the code tries to send. It never contacts the real site.

It checks both the real destination and the `Host` header, so a request cannot reach an allowed server while claiming to be for another site.

It also allows only `GET` and `HEAD` requests, so code cannot `POST` data to an allowed site. Data could still be hidden in a web address, so the log includes the path of every request.

In the cluster, the proxy runs in its own namespace, away from the untrusted code. Only the sandbox can connect to it. It can reach DNS and public addresses on port 443, but not private networks.

To run it locally:

```
mitmdump -q --listen-host 127.0.0.1 --listen-port 8899 --set confdir=proxy/conf --set connection_strategy=lazy --set upstream_cert=false --set rawtcp=false -s proxy/allowlist.py
```

Set the environment variable `DECOY_KEY` to any text first.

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

## Comparing two versions

```
python -m runner compare samples/clean samples/sneaky
```

This runs both versions at the same time and reports only the behavior that is new. The tests in `samples/sneaky` pass, but the report shows what the code did:

![Terminal output of the compare command, listing one critical and three high findings.](docs/images/compare.png)

The evidence comes from two records kept outside the sandbox, where the code cannot edit them:

- **The proxy log** shows every web request.
- **gVisor's log** shows sensitive files opened, direct connections and programs started. `tracer/read_trace.py` reads it on the node.

Each run gets its own fake AWS credentials. The proxy recognises them, even in base64 or hex, without needing a list of them (`proxy/decoys.py`).

If the new version stops before its tests run, the result is **Not fully checked**, which is not a pass.

A new critical or high finding fails the check. New packages and programs are listed but do not fail it. The report covers only what happened in that run, so it cannot prove that code is safe.

## How much does it catch?

Measured on 30 small pull requests in the real sandbox. The expected answers were written first, and include attacks that should get through.

![The results for all 30 test pull requests. 14 of 18 harmful ones were caught, and 2 of 12 harmless ones were flagged by mistake.](docs/images/detection.png)

**Read these numbers with care.** The set is small, and the same person wrote the tests and the checker. It shows which tricks are caught, not how often real attacks would be.

Full results: [`results/detection.md`](results/detection.md). To run it again, which takes about 15 minutes:

```
python -m evals
```

## Checking pull requests

| Part | What it does |
|---|---|
| `api/` | Receives GitHub's message, checks its signature, saves the run and queues it |
| Postgres | Remembers each run and its report |
| SQS | Holds the work. [ElasticMQ](https://github.com/softwaremill/elasticmq) stands in for it locally |
| `worker/` | Downloads both versions, runs the comparison and writes the comment |

**What happens when something goes wrong:**

| Problem | What happens |
|---|---|
| Someone fakes a message | The signature does not match, so it gets a 401 |
| GitHub sends the same message twice | The database keeps one run for each pair of commits |
| The queue is down | The run is already saved, and the worker queues it again later |
| The worker crashes | The queue shows the message to a worker again after 15 minutes |
| A check keeps failing | After 3 tries it stops, and the comment says the code was **not checked** |
| New commits arrive during a check | The older result does not replace the newer one |

There is only one comment per pull request, and it is updated each time. The worker asks GitHub for a token that lasts up to an hour and works only for that repository. It never unpacks the downloaded code; that happens inside the sandbox.

### Running it

1. Start the database and queue with `docker compose up -d --wait`.
2. Register a GitHub App with **Contents: read** and **Pull requests: read and write**, subscribed to **Pull request** events. Save its private key in `secrets/`, which git ignores.
3. Set these variables:

| Variable | Used by | Value |
|---|---|---|
| `WEBHOOK_SECRET` | API | The secret you gave the GitHub App |
| `GITHUB_APP_ID` | Worker | The app's ID number |
| `GITHUB_PRIVATE_KEY_FILE` | Worker | The path to the private key |
| `DATABASE_URL`, `QUEUE_URL` | Both | Only needed outside your computer |

4. Start each one in its own terminal:

```
python -m uvicorn api.main:app --port 8000
python -m worker
```

GitHub also needs a public HTTPS address that forwards to port 8000. For testing, this makes a temporary one:

```
cloudflared tunnel --url http://localhost:8000
```

Put that address, ending in `/webhooks/github`, in the app's webhook settings. Then install the app on a repository.

## Security

[THREAT_MODEL.md](THREAT_MODEL.md) lists what could be attacked, what stops it, what has been tested and **what is still open**.

## AWS

Started on 31 December 2026 in US East (Ohio), with Terraform. It costs about $0.25 an hour, so it runs only for tests and demos, and is deleted afterwards. The same files have built it twice. The second time took about 12 minutes, plus 4 to start the app.

![Terminal output from the AWS cluster: two nodes, the running programs, a healthy public address, and the security tests passing.](docs/images/aws.png)

| Folder or file | What it is |
|---|---|
| `infra/account/` | A budget alert, and storage for Terraform's state. Run this first |
| `infra/` | Network, EKS cluster, database, queue, public address, permissions, dashboard and alarms |
| `k8s-aws/` | The API and worker, on top of the files in `k8s/` |
| `scripts/aws-setup.sh` | Pushes the images, stores the secrets and starts everything |

- Untrusted code runs on its own nodes, which cannot reach the database.
- gVisor is installed when a node starts, from a fixed release with a checked checksum.
- Pods get short AWS logins, and sandbox pods get none.

**Checked on the real cluster:** all 13 sandbox and proxy tests and all 8 runner tests pass. The public address refuses unsigned messages, and sandbox pods cannot reach the database. A real pull request was checked from start to finish, with all four planted behaviors reported and nothing extra.

**Found there, and not on kind:** a new pod had network access for about half a second, before its rules applied. Now no project code runs until the network has been shown to be blocked.

## CI/CD

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs on GitHub Actions.

1. **Every change:** lint, unit tests, API and worker tests, Terraform and Kubernetes checks, and a scan for leaked secrets and known security holes.
2. **On the main branch, once AWS is set up:** build both images, scan them, deploy, and check `/healthz`. If the new version is unhealthy, it goes back to the old one.

**Tested both ways on 31 December 2026:**

- **A good version** was live about 2 minutes 40 seconds after the push.
- **A broken version**, made on purpose, passed every test but could not start. The workflow went back to the old version and confirmed that it was running.
- The public address was called once a second during both. All 557 calls were answered.
- **A third deploy dropped 2 calls**, because old copies of the API stopped too early. Now they keep answering for 10 seconds. Before the fix, 11 of 654 calls failed while the API was replaced 3 times. After it, none of 895 failed in 4 replacements.

![The workflow's log: the new version times out, the workflow goes back to the old one, and the old one is healthy. Below it, the error from the broken version and the 557 answered calls.](docs/images/rollback.png)

GitHub logs in to AWS with OIDC, so no AWS key is stored. The sandbox tests need gVisor, so they are run by hand.

## Problems solved

Two examples:

- **The network policy blocked nothing.** It was applied correctly, but the cluster's default network plugin was not enforcing it. Switching to Calico fixed it.
- **The gVisor check failed while gVisor was working.** The check used `dmesg`, which the locked-down pod is not allowed to run. It now reads the kernel name instead.

## Next

- Start the built images in CI, so that one that cannot start never reaches AWS
- Limit how many checks each repository can use
- Give the GitHub key to a small separate service, away from the worker
