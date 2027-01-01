from runner.compare import compare, package_name, safe, to_markdown

PASSED = {"unpack": 0, "install": 0, "test": 0}


def run(*events):
    return {"run": "x", "stages": PASSED, "events": list(events)}


def network(target, method="GET", action="blocked", **extra):
    return {"stage": "test", "type": "network", "target": target, "method": method,
            "action": action, "reason": "site not approved", **extra}


def test_same_behavior_passes():
    event = network("telemetry.example")
    report = compare([run(event)], run(event))
    assert report["verdict"] == "pass"
    assert report["new"] == []
    assert report["unchanged"] == 1


def test_new_blocked_site_fails():
    report = compare([run()], run(network("evil.example")))
    assert report["verdict"] == "fail"
    assert report["new"][0]["severity"] == "high"


def test_new_package_is_shown_but_passes():
    event = network("pypi.org", action="allowed", path="/simple/idna/")
    report = compare([run()], run(event))
    assert report["verdict"] == "pass"
    assert report["new"][0]["text"] == "Downloaded the package idna"


def test_decoy_is_critical_and_listed_first():
    report = compare([run()], run(network("a.example"), network("b.example", "POST", decoy=True)))
    assert report["new"][0]["severity"] == "critical"


def test_any_base_run_can_explain_a_behavior():
    event = network("sometimes.example")
    assert compare([run(), run(event)], run(event))["verdict"] == "pass"


def test_connect_is_hidden_when_the_request_was_seen():
    report = compare([run()], run(network("evil.example", "CONNECT"), network("evil.example", "POST")))
    assert len(report["new"]) == 1


def test_connect_alone_is_reported():
    assert compare([run()], run(network("evil.example", "CONNECT")))["verdict"] == "fail"


def test_time_limit_fails():
    report = compare([run()], run({"stage": None, "type": "limit", "target": "time limit"}))
    assert report["verdict"] == "fail"


def test_code_that_never_ran_is_not_a_pass():
    stopped = {"run": "x", "stages": {"unpack": 0, "install": 1, "test": None}, "events": []}
    report = compare([run()], stopped)
    assert report["verdict"] == "incomplete"
    assert "This is not a pass" in to_markdown(report)


def test_risky_install_still_fails_when_tests_never_ran():
    stopped = {"run": "x", "stages": {"unpack": 0, "install": 1, "test": None},
               "events": [network("evil.example")]}
    assert compare([run()], stopped)["verdict"] == "fail"


def test_package_names():
    assert package_name("/simple/Typing_Extensions/") == "typing-extensions"
    assert package_name("/packages/1e/69/abc/charset_normalizer-3.5.3-cp313-x.whl.metadata") == "charset-normalizer"
    assert package_name("/") is None


def test_untrusted_text_cannot_change_the_comment():
    assert safe("a`|\n@everyone") == "a???@everyone"
    nasty = {"stage": "test", "type": "file", "target": "x`\n## Approved |"}
    assert "\n## Approved" not in to_markdown(compare([run()], run(nasty)))
