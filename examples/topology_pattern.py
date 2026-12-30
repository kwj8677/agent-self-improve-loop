"""Keep observation time independent of polling time."""
import argparse
from datetime import datetime, timezone


def parse(value):
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp if stamp.tzinfo else None


def freshness(live, now):
    if isinstance(now, str):
        now = parse(now)
    basis = None
    age = None
    for key in ("observed_at", "checked_at"):
        stamp = parse(live.get(key))
        if stamp is not None:
            basis = key
            age = (now - stamp).total_seconds()
            break
    if live.get("stale") is True:
        warn = "Collector marked stale: " + str(live.get("note") or "no details")
    elif age is None:
        warn = "No valid observation time"
    elif age < -60:
        warn = "Observation time is in the future"
    elif age > live.get("stale_after_s", 120):
        warn = "Observation expired"
    else:
        warn = None
    return dict(age_s=age, stale=warn is not None, basis=basis, warn=warn)


def collector_view(previous, ok, now_iso):
    view = dict(previous, checked_at=now_iso, stale=not ok)
    if ok:
        view["observed_at"] = now_iso
        view.pop("note", None)
    else:
        view["observed_at"] = previous.get("observed_at", previous.get("checked_at"))
        view["note"] = "Collection failed; retaining the previous observation"
    return view


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--self-test", action="store_true")
    if parser.parse_args().self_test:
        now = datetime(2026, 1, 1, 0, 5, tzinfo=timezone.utc)
        old = collector_view({}, True, "2026-01-01T00:00:00Z")
        failed = collector_view(old, False, now.isoformat())
        result = freshness(failed, now)
        assert result["stale"] and result["age_s"] == 300
        assert failed["note"] in result["warn"]
        assert not freshness(collector_view(failed, True, now.isoformat()), now)["stale"]
        print("OK: failed polls preserve observation time and recovery resets freshness")
    else:
        parser.print_help()
