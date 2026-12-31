import base64

import pytest

from proxy.decoys import contains_decoy, make_credentials

KEY = b"test key"
ACCESS, SECRET = make_credentials(KEY)


@pytest.mark.parametrize("sent", [
    ACCESS.encode(),
    f"https://example.com/?k={SECRET}".encode(),
    b"data=" + base64.b64encode(f"key: {SECRET}".encode()),
    SECRET.encode().hex().encode(),
    b"data=" + base64.b64encode(base64.b64encode(SECRET.encode())),
])
def test_decoy_is_found(sent):
    assert contains_decoy(KEY, sent)


@pytest.mark.parametrize("sent", [
    b"", b"hello world", b"AKIAIOSFODNN7EXAMPLE", b"a" * 5000, b"/simple/requests/",
])
def test_normal_data_is_not_a_decoy(sent):
    assert not contains_decoy(KEY, sent)


def test_every_decoy_is_different():
    assert make_credentials(KEY) != make_credentials(KEY)


def test_decoy_from_another_key_is_ignored():
    assert not contains_decoy(b"another key", SECRET.encode())
