"""Opt-in Docker acceptance test. Replaces only lunchdesignlab experiment data."""

import json
import time
from urllib.error import HTTPError

import engine as e


def test_plan(stage, p):
    print("deploy", stage, p, flush=True)
    env = e.deploy(p, lambda _: None)

    def call(path, post=False):
        return e.get("lb" if "lb" in env else "api", path, post, timeout=30)

    def audit():
        return json.loads(call("/audit?g=6&uid=1"))

    print(call("/results?g=6&uid=1"))
    assert audit()["votes"] == 100
    path = "/vote?g=6&uid=1&choice=2&token=once"
    assert call(path, True) == call(path, True) == b"2"
    assert audit()["duplicates"] == (0 if "dedup" in env else 1)
    if "dedup" in env:
        assert (
            call(path.replace("once", "other").replace("choice=2", "choice=1"), True)
            == b"1"
        )
        assert audit()["mine"] == 1
    if "replica" in env:
        # A later lesson inherits throttling. Use separate readers to test replication.
        for g in range(1, 12):
            print(g, call(f"/results?g={g}&uid={222 + g}"))
        assert any(
            "replica" in e.get(n, "/metrics").decode() for n in e.instances(p, "api")
        )
    if "limit" in env:
        for _ in range(20):
            try:
                call("/results?g=1&uid=87654")
            except HTTPError as err:
                assert err.code == 429
                break
        else:
            raise AssertionError("Expected a rate-limited request")
    if "store" in env:
        image = call("/photo")
        assert image.startswith(b"\xff\xd8")
        assert image == call("/photo")
        print("photo bytes", len(image))
    if "menu" in env:
        assert call("/menu") == call("/restaurants")
    print(call("/close?g=6&members=25", True))
    for _ in range(80):
        if audit()["delivered"] == 25:
            break
        time.sleep(0.25)
    print(audit())
    assert audit()["delivered"] == 25
    if "dedup" in env:
        assert call(path, True) == b"2"
    assert all(
        x["health"] == "up"
        for x in json.loads(e.get("prom", "/api/v1/targets"))["data"]["activeTargets"]
    )
    print("PASS", stage)


if __name__ == "__main__":
    import sys

    failed = []
    for i in [int(n) - 1 for n in sys.argv[1:]] or range(9):
        try:
            test_plan(i + 1, e.catalog()[i]["after"])
        except Exception:
            import traceback

            traceback.print_exc()
            failed.append(i + 1)
            print(e.compose("logs", "--tail", "12", "api"))
    if failed:
        raise SystemExit(f"Failed {failed}")
