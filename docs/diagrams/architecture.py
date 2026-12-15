#!/usr/bin/env python3
"""Draws architecture.svg. Edit the cards and links here, then run ./render.sh."""
from foil import Diagram

d = Diagram(2172, 1300, "Bursting to another cluster with one label",
            "A label on an ApplicationSet makes an ACM policy generate a twin, a Placement picks the burst cluster, "
            "Argo CD syncs it and a probe checks the wiring. At run time KEDA reads total demand from an external "
            "Prometheus, scales the burst copy, and the GSLB adds the burst site when its health check returns 200.")
C = [62, 483, 904, 1325, 1746]   # column x

# turning it on
d.heading(62, 168, "Turning it on, from the hub")
app = d.card(C[0], 200, "ApplicationSet", "label", ["owned by the app team", "`enabled=true", "chart stays as it is"], "one label", 1)
pol = d.card(C[1], 200, "ACM policy", "doc", ["finds the label", "writes a twin:", "app chart + burst-kit"], "twin generated", 2)
plc = d.card(C[2], 200, "Placement", "target", ["picks the burst cluster", "`role=target", "owned by platform team"], "where it may burst", 3)
arg = d.card(C[3], 200, "Argo CD", "sync", ["syncs the twin", "runs the probe after", "every sync"], "twin synced", 4)
prb = d.card(C[4], 200, "Probe Job", "shield", ["on the burst cluster", "DNS, TLS, credential", "same query as KEDA"], "optional")
for a, b in ((app, pol), (pol, plc), (plc, arg), (arg, prb)):
    d.link(f"M{a['r'] + 12} {a['cy']}H{b['l'] - 10}")

# a burst
d.heading(62, 560, "During a burst, without the hub")
usr = d.card(C[0], 770, "Users", "users", ["resolve the app's name", "connect straight to", "the site they're given"])
gsl = d.card(C[1], 770, "Your GSLB", "globe", ["two weighted members", "checks each site's", "`/healthz"], "200 means in rotation", 7)
bur = d.card(C[2], 600, "Burst cluster", "cluster", ["same app, zero pods", "until it's needed", "Route gives 503 at zero"], "0 to max-replicas")
pri = d.card(C[2], 940, "Primary cluster", "server", ["the app's normal home", "fixed capacity:", "replicas x rps-per-pod"], "always a member")
pro = d.card(C[3], 770, "External Prometheus", "chart", ["both clusters' metrics", "assumed to be there", "`cluster label on each"], "total demand")
ked = d.card(C[4], 770, "KEDA", "scale", ["on the burst cluster", "demand the primary", "can't absorb"], "asks every 15 s", 5)

d.link(f"M{usr['r'] + 12} {usr['cy']}H{gsl['l'] - 10}")
y = gsl["cy"]
x = gsl["r"]
d.link(f"M{x + 10} {y}C{x + 34} {y - 20} {x + 24} {bur['cy'] + 30} {bur['l'] - 8} {bur['cy']}", dash=True)
d.link(f"M{x + 10} {y}C{x + 34} {y + 20} {x + 24} {pri['cy'] - 30} {pri['l'] - 8} {pri['cy']}")
x = bur["r"]
d.link(f"M{x + 10} {bur['cy'] + 40}C{x + 40} {bur['cy'] + 60} {x + 14} {y - 20} {pro['l'] - 8} {y - 12}", muted=True)
d.link(f"M{x + 10} {pri['cy']}C{x + 40} {pri['cy'] - 20} {x + 14} {y + 40} {pro['l'] - 8} {y + 12}", muted=True)
d.link(f"M{pro['r'] + 12} {y}H{ked['l'] - 10}")
# KEDA scales the burst copy
d.link(f"M{ked['cx']} {ked['t'] - 8}V670Q{ked['cx']} 650 {ked['cx'] - 20} 650H{bur['r'] + 12}")
d.badge(1640, 650, 6)
d.note(1612, 638, "scales the burst copy", "end")
# Argo CD delivers to the burst cluster
d.link(f"M{arg['l'] + 24} {arg['b'] + 8}V510Q{arg['l'] + 24} 530 {arg['l'] + 4} 530H{bur['cx'] + 20}Q{bur['cx']} 530 {bur['cx']} 550V{bur['t'] - 10}")
d.note(bur["cx"] + 24, 518, "app chart + burst-kit")

d.legend(62, 1220, [("always", {}), ("only while bursting", {"dash": True}), ("metrics, already in place", {"muted": True})])
d.note(2110, 1226, "Numbers match the walkthrough in the README", "end")
d.save("architecture.svg")
