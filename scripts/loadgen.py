#!/usr/bin/env python3
"""Fixed-rate load generator. Prints where requests landed every 10 s.

usage: loadgen.py URL HOST_HEADER RPS:SECONDS [RPS:SECONDS ...]
"""
import collections, re, sys, threading, time, urllib.request

url, host, phases = sys.argv[1], sys.argv[2], [tuple(map(int, p.split(":"))) for p in sys.argv[3:]]
lock, seen = threading.Lock(), collections.Counter()


def hit():
    try:
        req = urllib.request.Request(url, headers={"Host": host, "Connection": "close"})
        body = urllib.request.urlopen(req, timeout=5).read().decode()
        m = re.search(r"cluster=(\S+)", body)
        key = m.group(1) if m else "ok"
    except Exception as e:  # noqa: BLE001
        key = "ERROR:" + getattr(e, "reason", type(e).__name__).__str__()[:30]
    with lock:
        seen[key] += 1


def report(rps):
    with lock:
        snap = dict(seen)
        seen.clear()
    print(time.strftime("%H:%M:%S"), f"rate={rps}", " ".join(f"{k}={v}" for k, v in sorted(snap.items())), flush=True)


for rps, secs in phases:
    end, nxt, last = time.time() + secs, time.time(), time.time()
    while time.time() < end:
        if rps:
            threading.Thread(target=hit, daemon=True).start()
            nxt += 1.0 / rps
        else:
            nxt += 1
        if time.time() - last >= 10:
            report(rps)
            last = time.time()
        time.sleep(max(0, nxt - time.time()))
    report(rps)
