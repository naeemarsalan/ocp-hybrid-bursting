#!/usr/bin/env python3
"""Draws guide-flow.svg. Edit the cards and links here, then run ./render.sh."""
from foil import Diagram

d = Diagram(2172, 960, "How a job reaches the burst scale set",
            "A job asks for the primary scale set by name. The burst scale set carries that name as a scale set label, so GitHub "
            "can give the job to either one. The burst scale set stays closed until KEDA sees that the primary has been full for "
            "two minutes and opens the gate.")
C = [62, 483, 904, 1325, 1746]
T, B = 200, 570

d.heading(C[0], 168, "Where a job can run")
d.heading(C[3], 168, "What opens the burst scale set")
wf = d.card(C[0], 385, "Workflow", "doc", ["a job asks for", "`runs-on: ci-linux", "nothing else changes"])
gh = d.card(C[1], 385, "GitHub Actions", "globe", ["offers the job to any", "scale set whose name", "or label matches"], "the queue")
pri = d.card(C[2], T, "Primary scale set", "server", ["`name: ci-linux", "the one you run today,", "on the primary cluster"], "takes jobs to its max", 1)
bur = d.card(C[2], B, "Burst scale set", "cluster", ["`name: ci-linux-burst", "`label: ci-linux", "`maxRunners: 0"], "closed until opened", 2)
prom = d.card(C[3], T, "Prometheus", "chart", ["holds the primary", "listener's metrics", "`gha_busy_runners"], "is the primary full?", 3)
keda = d.card(C[4], T, "KEDA", "scale", ["asks every 30 s: all", "primary runners busy", "for two minutes?"], "yes or no", 4)
gate = d.card(C[4], B, "Gate", "lock", ["a Deployment, 0 or 1", "1 lifts maxRunners", "0 sets it back to 0"], "open or closed", 5)

d.link(f"M{wf['r'] + 12} {wf['cy']}H{gh['l'] - 10}")
x, y = gh["r"], gh["cy"]
d.link(f"M{x + 10} {y - 20}C{x + 50} {y - 20} {x + 20} {pri['cy']} {pri['l'] - 10} {pri['cy']}")
d.link(f"M{x + 10} {y + 20}C{x + 50} {y + 20} {x + 20} {bur['cy']} {bur['l'] - 10} {bur['cy']}", dash=True)
d.link(f"M{pri['r'] + 12} {pri['cy']}H{prom['l'] - 10}")
d.link(f"M{prom['r'] + 12} {prom['cy']}H{keda['l'] - 10}")
d.link(f"M{keda['cx']} {keda['b'] + 72}V{gate['t'] - 10}", dash=True)
d.link(f"M{gate['l'] - 12} {gate['cy']}H{bur['r'] + 10}", dash=True)
d.note((gate["l"] + bur["r"]) / 2, gate["cy"] - 18, "sets maxRunners to 10", "middle")
d.badge(bur["r"] + 60, gate["cy"] + 44, 6)
d.note(bur["r"] + 86, gate["cy"] + 51, "closes 5 min after the")
d.note(bur["r"] + 86, gate["cy"] + 77, "primary has room again")

d.legend(62, 890, [("always", {}), ("only while bursting", {"dash": True})])
d.note(2110, 896, "Numbers match How the Burst Works", "end")
d.save("guide-flow.svg")
