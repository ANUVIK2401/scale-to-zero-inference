"""Queue-driven cooldown for the two-burst paired benchmark."""

import re
import time
from cloudrun_bench import REGION, gcloud, write_json

IDLE_SECONDS = 10
POLL_SECONDS = 0.5


def drained(client, count):
    if client.xlen("jobs") != count:
        return False
    groups = client.xinfo_groups("jobs")
    if not any(
        g["name"] in (b"workers", "workers") and g["pending"] == 0 and g.get("lag") == 0 for g in groups
    ):
        return False
    entries = client.xrange("jobs")
    if len(entries) != count:
        return False
    for _, fields in entries:
        job = fields.get(b"job_id", fields.get("job_id"))
        if isinstance(job, bytes):
            job = job.decode()
        if not job or client.hget(f"job:{job}", "status") not in ("done", b"done"):
            return False
    return client.xlen("jobs") == count


def control(client, service, pause, restart, finished, root):
    """Block while the trace runs. Call pause on each drain and restart on new arrivals."""
    if service != root.name + "-elastic" or not re.fullmatch(r"s2z-pair-[0-9a-f]{10}-elastic", service):
        raise ValueError("Expected the elastic service from this trial")
    events = []

    def scale(mode, count):
        event = dict(service=service, scaling=mode, completed=count, started_ms=int(time.time() * 1000))
        write_json(root / "cooldown.json", [*events, event])
        gcloud("run", "services", "update", service, f"--region={REGION}", f"--scaling={mode}", timeout=120)
        events.append(dict(event, finished_ms=int(time.time() * 1000)))
        write_json(root / "cooldown.json", events)

    idle = None
    previous = None
    while not finished():
        count = client.xlen("jobs")
        if count != previous:
            idle = None
            previous = count
        if not count or not drained(client, count):
            idle = None
        elif idle is None:
            idle = time.monotonic()
        elif time.monotonic() - idle >= IDLE_SECONDS:
            pause()
            if drained(client, count):
                scale("0", count)
                while not finished() and client.xlen("jobs") == count:
                    time.sleep(POLL_SECONDS)
                if finished():
                    return
                scale("auto", count)
            restart()
            idle = None
            continue
        time.sleep(POLL_SECONDS)
