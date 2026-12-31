"""Talks to GitHub as our GitHub App."""
import os
import time
from pathlib import Path

import httpx
import jwt

from runner.job import MAX_BYTES, RepoTooLarge

API = os.environ.get("GITHUB_API_URL", "https://api.github.com")
MARKER = "<!-- ai-code-checker -->"


class NotAvailable(Exception):
    """GitHub says the code isn't there, or we aren't allowed to read it."""


def app_token():
    """Prove that we are the app. Signed with the app's private key and valid for a few minutes."""
    now = int(time.time())
    key = Path(os.environ["GITHUB_PRIVATE_KEY_FILE"]).read_text()
    return jwt.encode({"iss": os.environ["GITHUB_APP_ID"], "iat": now - 60, "exp": now + 300},
                      key, algorithm="RS256")


class GitHub:
    """Access to one repository, for up to an hour."""

    def __init__(self, repo, installation_id):
        self.repo = f"{API}/repos/{repo}"
        self.client = httpx.Client(timeout=30, headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "ai-code-checker",
            "X-GitHub-Api-Version": "2022-11-28",
        })
        # ask for this one repository and only what we need, even if the app was given more
        response = self.client.post(
            f"{API}/app/installations/{installation_id}/access_tokens",
            headers={"Authorization": f"Bearer {app_token()}"},
            json={"repositories": [repo.split("/")[1]],
                  "permissions": {"contents": "read", "pull_requests": "write"}})
        response.raise_for_status()
        self.client.headers["Authorization"] = f"Bearer {response.json()['token']}"

    def __enter__(self):
        return self

    def __exit__(self, *error):
        self.client.close()

    def download(self, sha):
        """Return the code at one commit as a .tar.gz. We never unpack it here."""
        archive = bytearray()
        with self.client.stream("GET", f"{self.repo}/tarball/{sha}", follow_redirects=True) as response:
            if response.status_code in (403, 404):
                raise NotAvailable(f"Could not download commit {sha[:7]}")
            response.raise_for_status()
            for chunk in response.iter_bytes():
                archive += chunk
                if len(archive) > MAX_BYTES:
                    raise RepoTooLarge(f"The project is over the limit of {MAX_BYTES:,} bytes compressed.")
        return bytes(archive)

    def our_comment(self, pr_number):
        """Return the address of our comment on this pull request, or None."""
        url = f"{self.repo}/issues/{pr_number}/comments?per_page=100"
        while url:
            response = self.client.get(url)
            response.raise_for_status()
            for comment in response.json():
                # anyone can copy the marker, so also check that our app wrote it
                app = comment.get("performed_via_github_app") or {}
                if MARKER in (comment["body"] or "") and str(app.get("id")) == os.environ["GITHUB_APP_ID"]:
                    return f"{self.repo}/issues/comments/{comment['id']}"
            url = response.links.get("next", {}).get("url")
        return None

    def comment(self, pr_number, text):
        """Update our comment, or write the first one, so there is only ever one."""
        body = {"body": f"{MARKER}\n{text}"}
        existing = self.our_comment(pr_number)
        if existing:
            response = self.client.patch(existing, json=body)
        else:
            response = self.client.post(f"{self.repo}/issues/{pr_number}/comments", json=body)
        response.raise_for_status()
