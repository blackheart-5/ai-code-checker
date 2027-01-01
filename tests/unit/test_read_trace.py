from tracer.read_trace import find_log, parse, read

PROXY = "10.96.80.80:8080"
START = "I1231 18:51:39.570233       1 strace.go:571] [   2(   1):   2(   1)] python "


def event(rest):
    found = parse(START + rest, "2026", PROXY)
    return found and (found["type"], found["target"])


def test_sensitive_file():
    line = "E openat(AT_FDCWD /, 0x7ee7 /tmp/.aws/credentials, O_RDONLY|O_CLOEXEC, 0o0)"
    assert event(line) == ("file", "/tmp/.aws/credentials")


def test_normal_file_is_ignored():
    assert event("E openat(AT_FDCWD /, 0x7ee7 /work/src/calc.py, O_RDONLY, 0o0)") is None


def test_direct_connection():
    line = "E connect(0x3 socket:[1], 0x7ea8 {Family: AF_INET, Addr: 1.1.1.1, Port: 443}, 0x10)"
    assert event(line) == ("connection", "1.1.1.1:443")


def test_proxy_and_local_connections_are_ignored():
    line = "E connect(0x3 socket:[1], 0x7ea8 {{Family: AF_INET, Addr: {}, Port: {}}}, 0x10)"
    assert event(line.format("10.96.80.80", 8080)) is None
    assert event(line.format("127.0.0.1", 5000)) is None


def test_program():
    assert event('E execve(0x7ee7 /usr/bin/id, 0x7ee7 ["id"], 0x7ea8 ["HOME=/"])') == ("process", "id")


def test_time_is_utc():
    line = START + 'E execve(0x7ee7 /usr/bin/id, 0x7ee7 ["id"], 0x7ea8 [])'
    assert parse(line, "2026", PROXY)["time"] == 1798743099.570233


def test_log_is_matched_by_pod_uid_only_at_the_top(tmp_path, monkeypatch):
    monkeypatch.setattr("tracer.read_trace.LOGS", tmp_path)
    folder = tmp_path / "abc"
    folder.mkdir()
    log = folder / "runsc.log.20261231-185137.1.boot.txt"
    # code in the sandbox can write text into later lines, so those must not count
    log.write_text("--panic-log=/var/log/pods/sandbox_x_real-uid/p\n\n\n_fake-uid/\n")
    assert find_log("real-uid") == log
    assert find_log("fake-uid") is None


def test_repeats_are_reported_once(tmp_path):
    log = tmp_path / "runsc.log.20261231-185137.1.boot.txt"
    log.write_text((START + 'E execve(0x7e /usr/bin/id, 0x7e ["id"], 0x7e [])\n') * 50)
    assert len(read(log, PROXY)) == 1


def test_container_start():
    line = (f'I1231 18:51:39.570233       1 vfs.go:1193] Mounted "/run/containerd/x/k8s.io/{"ab" * 32}/tmpfs" '
            'to "/dev" type: dev, internal-options: ""')
    assert parse(line, "2026", PROXY) == {"time": 1798743099.570233, "type": "start", "target": "ab" * 32}


def test_flooding_the_log_is_reported(tmp_path, monkeypatch):
    monkeypatch.setattr("tracer.read_trace.MAX_EVENTS", 3)
    log = tmp_path / "runsc.log.20261231-185137.1.boot.txt"
    log.write_text("".join(START + f'E execve(0x7e /usr/bin/p{i}, 0x7e ["p"], 0x7e [])\n' for i in range(9)))
    events = read(log, PROXY)
    assert len(events) == 4
    assert events[-1]["target"] == "activity record limit"
