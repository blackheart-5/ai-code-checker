import subprocess


def kubectl(*args, stdin=None, namespace="sandbox"):
    result = subprocess.run(
        ["kubectl", "-n", namespace, *args],
        input=stdin, capture_output=True, encoding="utf-8", errors="replace",
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr)
    return result.stdout