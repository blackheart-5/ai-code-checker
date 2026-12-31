import subprocess


def kubectl(*args, stdin=None, namespace="sandbox"):
    result = subprocess.run(
        ["kubectl", "-n", namespace, *args],
        input=stdin, text=True, capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout