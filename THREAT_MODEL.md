# Threat model

What could go wrong, what stops it, and what is still open. Written on 31 December 2026.

"Tested" means an automated test or the [detection measurement](results/detection.md) checks it. "Tested on AWS" means it was checked on the real cluster on 31 December 2026. "AWS only" means it is in place there, but no test tries to break it.

## What needs protecting

| What | Why it matters |
|---|---|
| The node and the cluster | Code that escapes the sandbox could control everything else |
| The GitHub App's private key | Whoever has it can read code and comment wherever the app is installed |
| The proxy's private key | It can create certificates that the sandbox trusts |
| The webhook secret and the database password | They allow fake messages and changed results |
| The code being checked | It may be private |
| The result | A wrong "looks fine" could let harmful code be merged |

## Who might attack

1. **The author of a pull request.** They control the code, its packages and its tests. This is the main threat, and the code is always treated as harmful.
2. **A stranger on the internet.** They can reach the public address but have no secrets.
3. **Someone who changes a package or tool that this project uses.**

## Where trust changes

```
internet  |  API  |  queue and database  |  worker  ||  sandbox  |  proxy  |  internet
```

The double line is the important one. Everything inside the sandbox is untrusted, and so is everything that comes out of it, including file names and test results.

## Attacks by pull request code

| Attack | Protection | Checked? |
|---|---|---|
| Break out through a kernel bug | gVisor stands between the code and the node's kernel. Non-root user, no capabilities, seccomp | Tested that gVisor is in use. An escape was not attempted |
| Reach another program after breaking out | Untrusted code runs on separate nodes | Seen on AWS: sandbox pods ran only on the sandbox node |
| Steal real credentials | There are none in the sandbox: no Kubernetes token and no AWS role | Kubernetes token tested |
| Reach the database after breaking out | Only the nodes that run our own programs may connect to it | Tested on AWS, from a pod on the sandbox node |
| Get the node's AWS permissions | Network policy blocks the metadata address, and nodes require IMDSv2 with a hop limit of 1 | Blocking tested on AWS. Hop limit is AWS only |
| Send data out | All traffic is blocked except to the proxy, which allows two sites and only `GET` and `HEAD` | Tested |
| Use up the computer | CPU, memory and time limits, a quota for the namespace, and a 5 MB limit on uploads | Tested |
| Use the network before the rules apply | No project code runs until direct connections have been blocked for 2 seconds | Tested on AWS, with the network blocked and open |
| Leave something behind for the next check | Every check gets a new pod, deleted afterwards | Tested |
| Edit the evidence | The records are kept outside the sandbox | By design |
| Crash the proxy to erase its log | The result is refused if the proxy restarted during the check | Unit tested. Not tried against the real proxy |
| Hide behind thousands of harmless events | Reaching the record's limit is reported as a finding | Tested |
| Fake a passing test | The test result is shown but is not used to call code safe | By design |
| Make the install fail, so nothing is checked | The comment says "Not fully checked. This is not a pass." | Tested |
| Put links or commands into the comment | Unusual characters are removed, and text goes in a code span | Tested |
| Break the database with odd characters | Reports are stored as plain JSON text | Tested |

## Attacks from the internet

| Attack | Protection | Checked? |
|---|---|---|
| Fake a message from GitHub | HMAC signature with a shared secret, compared in constant time | Tested, and seen working on the real address |
| Send a real message again | Each pair of commits is checked once | Tested |
| Send a huge body | Reading stops at 5 MB | Tested |
| Send a flood of messages | API Gateway limits requests to 10 a second | AWS only |
| Reach other parts of the system | Only two addresses are public. The database and nodes are private | Tested on AWS |

## Attacks on our own parts

| Attack | Protection | Checked? |
|---|---|---|
| A stolen GitHub token | It lasts up to an hour, for one repository and two permissions | Tested |
| A hacked API | It can only send to the queue and use the database. It has no Kubernetes access | AWS only |
| A hacked worker | Its permissions are limited to three namespaces, one queue and sending metrics | Partly tested on AWS: it could not list storage or clusters |
| A stolen AWS key in GitHub | There is none. GitHub gets a short login, for one repository and branch | Seen working on AWS. No test tries it from another repository |
| A changed package, image or workflow action | Python packages and workflow actions are pinned, and CI scans for known problems | Partly: see below |

## Known gaps

These are real. They are listed so that nobody trusts a result more than they should.

**Ways to avoid being noticed**

- **Waiting.** Code that acts only on a certain date, or only outside a sandbox, looks harmless.
- **PyPI addresses.** Small amounts of data can be hidden in the address of an allowed request. It is logged, but looks like a package download.
- **UDP without connecting.** It is blocked, but not recorded.
- **Strong encryption.** It hides the decoy credentials. Opening the file is still reported.
- **Code that tests do not run.** Only what runs can be seen.

**Weak points in the system**

- The worker holds the GitHub App key *and* controls the sandbox. A separate, smaller service could create the tokens.
- Anyone who can open a pull request on a connected repository can use computing time. There is no limit for each repository yet.
- Whoever can push to the main branch can change the running app, and so reach its secrets. A company would require a second person to approve each change.
- On AWS, the cluster's control address is reachable from the internet, so that GitHub can deploy. It still needs a valid AWS login. A company would keep it private.
- The worker can run commands in the activity reader's pod. A hacked worker could misuse that.
- The proxy is shared, and keeps uploads in memory while it checks them. Many uploads at once, or a flaw in mitmproxy, could stop it and delay other checks.
- `python:3.13-slim` is not pinned to an exact version, so it can change.
- On AWS, a new pod has network access for about half a second, before its rules apply. Our own check waits for the rules before any project code runs. AWS also has a strict mode that starts pods blocked, which would be a second layer.
- Reports are kept in the database with no end date.

## What a result means

- **Needs review** means that something new and risky happened. A person should look.
- **No new risky behavior** means that nothing was seen *in this run*. It does not mean that the code is safe.

The checker is an extra pair of eyes. It does not replace code review.
