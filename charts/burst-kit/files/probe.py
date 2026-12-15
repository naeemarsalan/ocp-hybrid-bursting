#!/usr/bin/env python3
"""Burst wiring probe. Runs on the burst cluster, in the app namespace.

Walks the path KEDA uses (DNS, connect, TLS, auth, the exact query) and then
checks that the data and the ScaledObject are healthy. Stops at the first
failure so the log names the broken layer.
"""
import json, os, socket, ssl, subprocess, sys, time
import urllib.error, urllib.parse, urllib.request

PROM = os.environ["PROM_URL"].rstrip("/")
CLUSTER = os.environ["CLUSTER"]
NS = os.environ["NAMESPACE"]
SO = os.environ["SCALEDOBJECT"]
ROUTE = os.environ["ROUTE"]
ROUTE_HOST = os.environ.get("ROUTE_HOST", "")
MAX_STALE = float(os.environ.get("MAX_STALENESS", "120"))
WAIT = float(os.environ.get("WAIT_SECONDS", "240"))
QUERY = open("/probe/query").read().strip()
DEMAND = open("/probe/demand").read().strip()
TOKEN = open("/auth/token").read().strip() if os.path.exists("/auth/token") else ""
CA = "/auth/ca.crt" if os.path.exists("/auth/ca.crt") else None

u = urllib.parse.urlparse(PROM)
HOST, TLS = u.hostname, u.scheme == "https"
PORT = u.port or (443 if TLS else 80)
n = 0


def ok(msg):
    print(f"PASS {n:>2}  {msg}", flush=True)


def fail(msg):
    print(f"FAIL {n:>2}  {msg}", flush=True)
    sys.exit(1)


def step(title):
    global n
    n += 1
    return title


def prom(expr):
    req = urllib.request.Request(
        f"{PROM}/api/v1/query?" + urllib.parse.urlencode({"query": expr}))
    if TOKEN:
        req.add_header("Authorization", f"Bearer {TOKEN}")
    ctx = ssl.create_default_context(cafile=CA) if TLS else None
    with urllib.request.urlopen(req, timeout=10, context=ctx) as r:
        body = json.load(r)
    if body.get("status") != "success":
        raise RuntimeError(body)
    return body["data"]["result"]


def retry(fn, what):
    """Data and controllers settle after a sync; allow WAIT seconds."""
    deadline, last = time.time() + WAIT, ""
    while True:
        try:
            good, last = fn()
            if good:
                return last
        except Exception as e:  # noqa: BLE001
            last = f"{type(e).__name__}: {e}"
        if time.time() > deadline:
            fail(f"{what}: {last} (waited {int(WAIT)}s)")
        time.sleep(10)


# 1 DNS
t = step("dns")
try:
    addrs = sorted({a[4][0] for a in socket.getaddrinfo(HOST, PORT, proto=socket.IPPROTO_TCP)})
    ok(f"DNS {HOST} -> {', '.join(addrs)}")
except OSError as e:
    fail(f"DNS cannot resolve {HOST}: {e}")

# 2 connect (+ TLS)
t = step("connect")
try:
    s = socket.create_connection((HOST, PORT), timeout=5)
    if TLS:
        s = ssl.create_default_context(cafile=CA).wrap_socket(s, server_hostname=HOST)
        ok(f"TCP + TLS {HOST}:{PORT} ({s.version()}, certificate verified)")
    else:
        ok(f"TCP {HOST}:{PORT} (plain HTTP, no TLS to verify)")
    s.close()
except ssl.SSLError as e:
    fail(f"TLS handshake with {HOST}:{PORT} failed: {e}")
except OSError as e:
    fail(f"TCP connect to {HOST}:{PORT} failed: {e}")

# 3 auth
t = step("auth")
try:
    prom("up")
    ok("query API answers" + (" with the mounted token" if TOKEN else " (no credential configured)"))
except urllib.error.HTTPError as e:
    fail(f"query API returned HTTP {e.code}" + (" - credential rejected" if e.code in (401, 403) else ""))
except Exception as e:  # noqa: BLE001
    fail(f"query API unreachable: {e}")

# 4 the exact burst query
t = step("query")


def burst_query():
    res = prom(QUERY)
    if len(res) != 1:
        return False, f"burst query returned {len(res)} series, expected exactly 1"
    return True, f"burst query returns one sample, value {float(res[0]['value'][1]):.2f}"


ok(retry(burst_query, "burst query"))

# 5 every site reports demand
t = step("clusters")


def clusters():
    seen = sorted({r["metric"].get("cluster", "") for r in prom(f"count by (cluster) ({DEMAND})")})
    others = [c for c in seen if c and c != CLUSTER]
    return (CLUSTER in seen and bool(others)), f"clusters reporting: {seen or 'none'}"


ok(retry(clusters, f"need {CLUSTER} and at least one other cluster") + " (this cluster + primary present)")

# 6 fresh
t = step("fresh")


def fresh():
    res = prom(f"time() - max by (cluster) (timestamp({DEMAND}))")
    ages = {r["metric"].get("cluster", ""): float(r["value"][1]) for r in res}
    txt = ", ".join(f"{c}={a:.0f}s" for c, a in sorted(ages.items()))
    return (bool(ages) and max(ages.values()) <= MAX_STALE), f"sample age {txt}"


ok(retry(fresh, f"samples older than {int(MAX_STALE)}s"))

# 7 ScaledObject
t = step("scaledobject")


def scaledobject():
    out = subprocess.run(["oc", "-n", NS, "get", "scaledobject", SO, "-o", "json"],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=20)
    if out.returncode:
        return False, out.stderr.strip()
    conds = {c["type"]: c for c in json.loads(out.stdout).get("status", {}).get("conditions", [])}
    ready = conds.get("Ready", {}).get("status")
    fb = conds.get("Fallback", {}).get("status", "False")
    return (ready == "True" and fb != "True"), \
        f"ScaledObject {SO} Ready={ready} Fallback={fb} {conds.get('Ready', {}).get('message', '')}"


ok(retry(scaledobject, "ScaledObject not healthy"))

# 8 local Route behaves the way the load balancer's health check expects
t = step("route")
host = ROUTE_HOST
if not host:
    out = subprocess.run(["oc", "-n", NS, "get", "route", ROUTE, "-o", "jsonpath={.spec.host}"],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=20)
    host = out.stdout.strip()
if not host:
    fail(f"Route {ROUTE} not found in {NS}")


def route_status(name):
    # HTTPS with SNI, like the GSLB. The certificate is not verified and
    # redirects are not followed, so the answer is always this router's.
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    addr = ("router-internal-default.openshift-ingress.svc", 443)
    with socket.create_connection(addr, timeout=10) as raw:
        with ctx.wrap_socket(raw, server_hostname=name) as s:
            s.sendall(f"GET /healthz HTTP/1.1\r\nHost: {name}\r\nConnection: close\r\n\r\n".encode())
            return int(s.makefile("rb").readline().split()[1])


try:
    code = route_status(host)
except Exception as e:  # noqa: BLE001
    fail(f"router unreachable for Route host {host}: {e}")
if code == 200:
    ok(f"Route {host} answers 200 (burst pods are serving)")
elif code == 503:
    ok(f"Route {host} answers 503 (zero burst pods; load balancer keeps this site out)")
else:
    fail(f"Route {host} answers {code}, expected 200 or 503")

print("ALL CHECKS PASSED", flush=True)
