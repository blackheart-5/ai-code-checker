"""Fake AWS credentials that can be recognised if anything sends them out.

Half of each value is random. The other half is a tag calculated from it with a
secret key. The proxy has the key, so it can spot any decoy without keeping a
list of them, and code in the sandbox cannot tell a decoy from a real key.
"""
import base64
import hashlib
import hmac
import re
import secrets
import string
from urllib.parse import unquote_plus

ID_CHARS = string.ascii_uppercase + "234567"
SECRET_CHARS = string.ascii_letters + string.digits
MAX_SCAN = 100_000

ACCESS_KEY = re.compile(r"(?=AKIA([A-Z2-7]{8})([A-Z2-7]{8}))")
SECRET_KEY = re.compile(r"(?=([A-Za-z0-9]{20})([A-Za-z0-9]{20}))")
BASE64_TEXT = re.compile(rb"[A-Za-z0-9+/_-]{20,}")
HEX_TEXT = re.compile(rb"(?:[0-9a-fA-F]{2}){20,}")


def _tag(key, value, chars, length):
    digest = hmac.new(key, value.encode(), hashlib.sha256).digest()
    return "".join(chars[byte % len(chars)] for byte in digest[:length])


def _make(key, chars, half):
    value = "".join(secrets.choice(chars) for _ in range(half))
    return value + _tag(key, value, chars, half)


def make_credentials(key):
    """Return a new pair of (access key ID, secret access key)."""
    return "AKIA" + _make(key, ID_CHARS, 8), _make(key, SECRET_CHARS, 20)


def _has_decoy(key, text):
    for pattern, chars, length in ((ACCESS_KEY, ID_CHARS, 8), (SECRET_KEY, SECRET_CHARS, 20)):
        for match in pattern.finditer(text):
            if hmac.compare_digest(_tag(key, match[1], chars, length), match[2]):
                return True
    return False


def _decoded(data):
    """Return the data after undoing common encodings."""
    results = [unquote_plus(data.decode("latin-1")).encode("latin-1", "replace")]
    for run in BASE64_TEXT.findall(data):
        run = run.replace(b"-", b"+").replace(b"_", b"/")
        run = run[:len(run) - (len(run) % 4 == 1)]
        results.append(base64.b64decode(run + b"=" * (-len(run) % 4)))
    for run in HEX_TEXT.findall(data):
        results.append(bytes.fromhex(run.decode()))
    return results


def contains_decoy(key, data, depth=2):
    """True if the data holds a decoy, either plain or lightly encoded."""
    data = data[:MAX_SCAN]
    if _has_decoy(key, data.decode("latin-1")):
        return True
    return depth > 0 and any(
        contains_decoy(key, item, depth - 1) for item in _decoded(data) if item != data)
