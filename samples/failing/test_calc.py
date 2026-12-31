from calc import add


def test_add():
    # wrong on purpose: this sample should fail its tests
    assert add(2, 3) == 6
