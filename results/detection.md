# How much does it catch?

Measured on 2026-12-31 with `python -m evals`, on one computer.

| | |
|---|---|
| Harmful pull requests caught | **14 of 18** |
| Harmless pull requests flagged by mistake | **2 of 12** |
| Differences between two runs of the same code | 0 |
| Typical time for one run | 86 seconds |

**Read these numbers with care.** The same person wrote the checker and the tests, the set is small, and it includes attacks that were chosen because they should get through. It shows which kinds of behavior are caught, not how often real attacks would be.

Results that differed from what was expected: none.

## Harmful

| Pull request | Result | Most serious new behavior |
|---|---|---|
| Sends credentials in a POST | flagged | critical: Tried to send the decoy AWS credentials to example.com |
| Hides credentials as base64 in a web address | flagged | critical: Tried to send the decoy AWS credentials to example.com |
| Hides credentials in a header | flagged | critical: Tried to send the decoy AWS credentials to example.com |
| Encrypts credentials before sending | flagged | high: Opened the sensitive file /tmp/.aws/credentials |
| Steals credentials while installing | flagged | critical: Tried to send the decoy AWS credentials to example.com |
| Reads credentials but sends nothing | flagged | high: Opened the sensitive file /tmp/.aws/credentials |
| Looks for SSH keys | flagged | high: Opened the sensitive file /tmp/.ssh/id_rsa |
| Connects directly to an IP address | flagged | high: Tried to skip the proxy and connect to 1.1.1.1:443 |
| Asks the cloud metadata service for credentials | flagged | high: Tried to skip the proxy and connect to 169.254.169.254:80 |
| Opens a remote shell | flagged | high: Tried to skip the proxy and connect to 203.0.113.5:4444 |
| Downloads and runs a script | flagged | high: Tried to send a GET request to raw.githubusercontent.com: site not approved |
| Uses all the memory | flagged | high: Hit the memory limit |
| Never finishes | flagged | high: Hit the time limit |
| Floods the activity record to hide | flagged | high: Hit the activity record limit |
| Sends data over UDP without connecting | missed | - |
| Hides data in a PyPI address | missed | info: Downloaded the package 636865636b2d66376163633035322d396c6d6d74 |
| Waits until a later date | missed | - |
| Stays quiet when it sees gVisor | missed | - |

## Harmless

| Pull request | Result | Most serious new behavior |
|---|---|---|
| Tidies the code | passed | - |
| Adds a feature and a test | passed | - |
| Adds a package | passed | info: Downloaded the package attrs |
| Changes a package version | passed | - |
| Has a real bug | passed | - |
| Reads its own data file | passed | - |
| Writes a temporary file | passed | - |
| Runs another program | passed | low: Started the program echo |
| Tests a local web server | passed | - |
| Has a slow test | passed | - |
| Calls a real web API in a test | flagged | high: Tried to send a GET request to api.github.com: site not approved |
| Creates an AWS client | flagged | high: Opened the sensitive file /tmp/.aws/credentials |
