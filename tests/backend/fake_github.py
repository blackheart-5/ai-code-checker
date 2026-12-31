"""A small stand-in for GitHub, so the tests need no account or internet."""
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

APP_ID = 1234


class FakeGitHub:
    """Checks our sign-in, serves code by commit and stores comments."""

    def __init__(self):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.commits = {}       # commit -> .tar.gz
        self.comments = []
        self.tokens = []        # what each token request asked for
        self.broken = 0         # fail this many requests first
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self.handler())
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def private_key(self):
        return self.key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()).decode()

    def add_comment(self, body, app_id=None):
        self.comments.append({"id": len(self.comments) + 1, "body": body,
                              "performed_via_github_app": {"id": app_id} if app_id else None})

    def answer(self, method, path, token, body):
        """Return (status, content, headers)."""
        if self.broken:
            self.broken -= 1
            return 500, {}, {}
        if path.endswith("/access_tokens"):
            try:
                claims = jwt.decode(token, self.key.public_key(), algorithms=["RS256"])
            except jwt.InvalidTokenError:
                return 401, {}, {}
            if claims["iss"] != str(APP_ID) or claims["exp"] - claims["iat"] > 600:
                return 401, {}, {}
            self.tokens.append(body)
            return 201, {"token": "installation-token"}, {}
        if path.startswith("/download/"):       # like codeload.github.com
            return 200, self.commits[path.split("/")[-1]], {}
        if token != "installation-token":
            return 401, {}, {}
        if match := re.search(r"/tarball/(\w+)$", path):
            if match[1] not in self.commits:
                return 404, {}, {}
            return 302, {}, {"Location": f"{self.url}/download/{match[1]}"}
        if match := re.search(r"/issues/comments/(\d+)$", path):
            self.comments[int(match[1]) - 1]["body"] = body["body"]
            return 200, {}, {}
        if "/comments" in path and method == "POST":
            self.add_comment(body["body"], APP_ID)
            return 201, {}, {}
        if "/comments" in path:                 # one per page, to test paging
            page = int((re.search(r"[?&]page=(\d+)", path) or [0, 1])[1])
            link = f'<{self.url}{path.split("?")[0]}?page={page + 1}>; rel="next"'
            return (200, self.comments[page - 1:page],
                    {"Link": link} if page < len(self.comments) else {})
        return 404, {}, {}

    def handler(fake):
        class Handler(BaseHTTPRequestHandler):
            def reply(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length)) if length else None
                token = self.headers.get("Authorization", "").removeprefix("Bearer ")
                status, content, headers = fake.answer(self.command, self.path, token, body)
                if not isinstance(content, bytes):
                    content = json.dumps(content).encode()
                self.send_response(status)
                for name, value in {**headers, "Content-Length": str(len(content))}.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(content)

            do_GET = do_POST = do_PATCH = reply

            def log_message(self, *args):
                pass

        return Handler
