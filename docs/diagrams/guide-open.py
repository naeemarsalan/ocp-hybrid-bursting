#!/usr/bin/env python3
"""Draws guide-open.svg. Edit the cards and links here, then run ./render.sh."""
from foil import Diagram

d = Diagram(1330, 960, "What opens the burst scale set",
            "On the primary cluster the scale set's listener reports how many runners are busy and Prometheus holds the "
            "numbers. On the burst cluster KEDA asks whether the primary has been full for two minutes, and the gate lifts "
            "maxRunners on the burst scale set.")
C = [62, 483, 904]
T, B = 200, 570

d.heading(C[0], 168, "Primary cluster, on premises")
d.heading(C[0], 538, "Burst cluster, Azure Red Hat OpenShift")
pri = d.card(C[0], T, "Primary scale set", "server", ["its listener reports", "`gha_busy_runners", "`gha_max_runners"], "busy and maximum")
prom = d.card(C[1], T, "Prometheus", "chart", ["holds the two gauges", "the burst cluster reads", "them with a token"], "is the primary full?", 3)
keda = d.card(C[2], B, "KEDA", "scale", ["asks every 30 s: all", "primary runners busy", "for two minutes?"], "1 or 0", 4)
gate = d.card(C[1], B, "Gate", "lock", ["a Deployment, 0 or 1", "1 lifts maxRunners", "0 sets it back to 0"], "open or closed", 5)
bur = d.card(C[0], B, "Burst scale set", "cluster", ["`maxRunners: 0 to 10", "takes the jobs that", "are still waiting"], "one runner per job")

d.link(f"M{pri['r'] + 12} {pri['cy']}H{prom['l'] - 10}")
x = keda["r"] - 40
d.link(f"M{prom['r'] + 12} {prom['cy']}H{x - 20}Q{x} {prom['cy']} {x} {prom['cy'] + 20}V{keda['t'] - 10}")
d.link(f"M{keda['l'] - 12} {keda['cy']}H{gate['r'] + 10}", dash=True)
d.link(f"M{gate['l'] - 12} {gate['cy']}H{bur['r'] + 10}", dash=True)
d.badge(C[2] + 26, T + 200, 6)
d.note(C[2] + 52, T + 207, "closes 5 min after the")
d.note(C[2] + 52, T + 233, "primary has room again")

d.legend(62, 890, [("always", {}), ("only while bursting", {"dash": True})])
d.note(1268, 896, "Numbers match How the Burst Works", "end")
d.save("guide-open.svg")
