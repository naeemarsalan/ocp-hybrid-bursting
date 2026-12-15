#!/usr/bin/env python3
"""Draws burst-timeline.svg from the drill logs in drill/ (loadgen.py output and a status poll)."""
import re
from html import escape

PRI, BUR, INK, INK2, GRID, ERR = "#2E93B8", "#B8650A", "#151515", "#4C4C4C", "#DDDDDD", "#C9190B"
W, H, L, R = 1280, 720, 70, 1090
FONT = "'Red Hat Text','Inter','Segoe UI',Arial,sans-serif"


def secs(t):
    h, m, s = map(int, t.split(":"))
    return h * 3600 + m * 60 + s


load = []   # (window end, offered rate, {site: requests}, {error: requests})
for ln in open("drill/load.log"):
    # ERROR keys come from exception text, so they can hold spaces, colons and brackets
    kv = {k: int(v) for k, v in re.findall(r"(ERROR:.*?|\S+?)=(\d+)(?=\s|$)", ln[8:])}
    rate = kv.pop("rate")
    load.append((secs(ln.split()[0]), rate, {k: v for k, v in kv.items() if not k.startswith("ERROR:")},
                 {k: v for k, v in kv.items() if k.startswith("ERROR:")}))
watch = []
for ln in open("drill/watch.log"):
    m = re.match(r"(\S+) burst_ready/spec=(\d*)/(\d+) haproxy_burst=(.*?) overflow", ln)
    if m:   # a poll that timed out has no pod count
        watch.append((secs(m[1]), int(m[2] or 0), m[4].startswith("UP")))

t0 = load[0][0] - 10
END = load[-1][0] - t0
steps = [load[i - 1][0] for i in range(1, len(load)) if load[i][1] != load[i - 1][1]]
watch = [w for w in watch if t0 <= w[0] <= load[-1][0]]
X = lambda t: L + (t - t0) / END * (R - L)
o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-label="Measured burst timeline">',
     f'<rect width="{W}" height="{H}" fill="#FFFFFF"/>']


def text(x, y, s, size=13, fill=INK, bold=False, anchor="start"):
    o.append(f'<text x="{x:.1f}" y="{y:.1f}" font-family="{FONT}" font-size="{size}" fill="{fill}" '
             f'font-weight="{700 if bold else 400}" text-anchor="{anchor}">{escape(s)}</text>')


def hline(y, color=GRID, w=1, dash=""):
    o.append(f'<path d="M{L} {y:.1f}H{R}" stroke="{color}" stroke-width="{w}" {dash}/>')


text(40, 42, TITLE := "One burst, measured", 22, bold=True)
text(40, 66, "Primary declared at 20 requests/s, one burst pod at 10, equal weights. Load generator steps from 10 to 60 requests/s and back.", 13, INK2)

# panel 1: requests per second by site
y0, y1, ymax = 330, 130, 60
Y = lambda v, y0=y0, y1=y1, ymax=ymax: y0 - v / ymax * (y0 - y1)
text(40, 98, "Requests per second, by site that answered", 14, bold=True)
for v in (0, 20, 40, 60):
    hline(Y(v)); text(L - 10, Y(v) + 4, str(v), 12, INK2, anchor="end")
hline(Y(20), INK2, 1.5, 'stroke-dasharray="6 4"')
text(R + 12, Y(20) + 4, "Primary capacity, 20", 12.5, INK2)
series = {"local-cluster": PRI, "asaran": BUR}
for name, color in series.items():
    pts, last, was = [], t0, None
    for t, rate, ok, err in load:
        # share of the window times the offered rate, so a window cut short by a phase change doesn't dip
        v = rate * ok.get(name, 0) / (sum(ok.values()) + sum(err.values()))
        if rate != was:
            if pts:
                pts.append((X(last), pts[-1][1]))
            pts.append((X(last), Y(v)))
        pts.append((X((t + last) / 2), Y(v))); last, was = t, rate
    pts.append((X(last), pts[-1][1]))
    o.append('<path d="M' + "L".join(f"{x:.1f} {y:.1f}" for x, y in pts) +
             f'" fill="none" stroke="{color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>')
o.append(f'<path d="M760 94H784" stroke="{PRI}" stroke-width="3"/>'); text(792, 98, "Primary", 13)
o.append(f'<path d="M880 94H904" stroke="{BUR}" stroke-width="3"/>'); text(912, 98, "Burst cluster", 13)

# panel 2: burst pods
y0, y1, ymax = 530, 420, 6
Y2 = lambda v: y0 - v / ymax * (y0 - y1)
text(40, 396, "Ready pods on the burst cluster", 14, bold=True)
for v in (0, 2, 4, 6):
    hline(Y2(v)); text(L - 10, Y2(v) + 4, str(v), 12, INK2, anchor="end")
d = f"M{X(watch[0][0]):.1f} {Y2(watch[0][1]):.1f}"
for t, n, _ in watch[1:]:
    d += f"H{X(t):.1f}V{Y2(n):.1f}"
o.append(f'<path d="{d}V{y0}H{X(watch[0][0]):.1f}Z" fill="{BUR}" fill-opacity="0.10"/>')
o.append(f'<path d="{d}" fill="none" stroke="{BUR}" stroke-width="2" stroke-linejoin="round"/>')

# panel 3: in rotation
text(40, 590, "Burst site in the load balancer's rotation", 14, bold=True)
o.append(f'<rect x="{L}" y="604" width="{R-L}" height="18" fill="#EFEFEF"/>')
up = [t for t, _, u in watch if u]
down = next((t for t, _, u in watch if t > up[-1]), load[-1][0])   # first poll that saw it out again
o.append(f'<rect x="{X(up[0]):.1f}" y="604" width="{X(down)-X(up[0]):.1f}" height="18" rx="3" fill="{BUR}"/>')
text(R + 12, 618, "health check passing", 12.5, INK2)

for m in range(0, int(END // 60) + 1, 2):
    text(X(t0 + m * 60), 650, str(m), 12, INK2, anchor="middle")
text((L + R) / 2, 674, "Minutes", 12.5, INK2, anchor="middle")

# load steps
for x, rate in [(X(load[i - 1][0]), load[i][1]) for i in range(1, len(load)) if load[i][1] != load[i - 1][1]]:
    o.append(f'<path d="M{x:.1f} 112V330M{x:.1f} 420V530M{x:.1f} 604V622" stroke="{INK2}" stroke-width="1"/>')
    text(x + 6, 122, f"load to {rate}/s", 12.5, INK)

hold = [ok for t, rate, ok, _ in load if steps[0] + 60 < t <= steps[1]]
text((X(steps[0]) + X(steps[1])) / 2, Y(30) - 8, "both sites at %.0f/s" % (60 * sum(k["asaran"] for k in hold) / sum(sum(k.values()) for k in hold)),
     12.5, INK2, anchor="middle")

# failed requests, on the same scale as the lines, counted in the window where the client gave up
bad = [(load[i - 1][0] if i else t0, t, sum(err.values()), rate * sum(err.values()) / (sum(ok.values()) + sum(err.values())))
       for i, (t, rate, ok, err) in enumerate(load) if err]
for a, b, n, v in bad:
    o.append(f'<rect x="{X(a):.1f}" y="{Y(v):.1f}" width="{X(b) - X(a):.1f}" height="{Y(0) - Y(v):.1f}" fill="{ERR}"/>')
if bad:
    kinds = {}
    for *_, err in load:
        for k, v in err.items():
            k = {"Service Unavailable": "answered 503", "TimeoutError": "timed out"}.get(k[6:], k[6:])
            kinds[k] = kinds.get(k, 0) + v
    x = X(bad[0][0]) + 5
    o.append(f'<path d="M{x:.1f} 236V{Y(bad[0][3]) - 4:.1f}" stroke="{ERR}" stroke-width="1.2"/>')
    text(x - 4, 214, f"{sum(kinds.values())} failed requests", 13, ERR, bold=True)
    text(x - 4, 230, ", ".join(f"{v} {k}" for k, v in kinds.items()), 12.5, INK2)
o.append("</svg>")
open("burst-timeline.svg", "w").write("\n".join(o))

# headline numbers for the docs
tot = {}
for _, _, ok, err in load:
    for k, v in {**ok, **err}.items():
        tot[k] = tot.get(k, 0) + v
print("totals", tot, "sum", sum(tot.values()))
print("steps", [s - t0 for s in steps])
ready = [t for t, n, _ in watch if n > 0]
print(f"after step up: first ready +{ready[0] - steps[0]}s | in rotation +{up[0] - steps[0]}s | max pods", max(n for _, n, _ in watch))
for (t, n, u), (t2, n2, u2) in zip(watch, watch[1:]):
    if (n, u) != (n2, u2):
        print(f"  +{t2 - steps[0]}s up / {t2 - steps[1]:+}s down: pods {n}->{n2}, in rotation {u}->{u2}")
print("error windows", [(f"{a - steps[1]:+}..{b - steps[1]:+}s", n) for a, b, n, _ in bad])
