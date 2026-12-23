#!/usr/bin/env python3
"""Draws guide-gate.svg. Edit the cards and links here, then run ./render.sh."""
from foil import Diagram

d = Diagram(1330, 960, "What opens the burst scale set",
            "The primary scale set's listener reports how many runners are busy. Prometheus holds the numbers, KEDA asks "
            "whether the primary has been full for two minutes, and the gate lifts maxRunners on the burst scale set.")
C = [62, 483, 904]
T, B = 200, 570

d.heading(C[0], 168, "From a full primary to an open burst scale set")
pri = d.card(C[0], T, "Primary scale set", "server", ["its listener reports", "`gha_busy_runners", "`gha_max_runners"], "busy and maximum")
prom = d.card(C[1], T, "Prometheus", "chart", ["holds the two gauges", "KEDA reads them with", "a token"], "is the primary full?", 3)
keda = d.card(C[2], T, "KEDA", "scale", ["asks every 30 s: all", "primary runners busy", "for two minutes?"], "1 or 0", 4)
gate = d.card(C[2], B, "Gate", "lock", ["a Deployment, 0 or 1", "1 lifts maxRunners", "0 sets it back to 0"], "open or closed", 5)
bur = d.card(C[0], B, "Burst scale set", "cluster", ["`maxRunners: 0 to 10", "takes the jobs that", "are still waiting"], "one runner per job")

d.link(f"M{pri['r'] + 12} {pri['cy']}H{prom['l'] - 10}")
d.link(f"M{prom['r'] + 12} {prom['cy']}H{keda['l'] - 10}")
d.link(f"M{keda['cx']} {keda['b'] + 72}V{gate['t'] - 10}", dash=True)
d.link(f"M{gate['l'] - 12} {gate['cy']}H{bur['r'] + 10}", dash=True)
d.note((gate["l"] + bur["r"]) / 2, gate["cy"] - 18, "sets maxRunners to 10", "middle")
d.badge(bur["r"] + 92, gate["cy"] + 44, 6)
d.note(bur["r"] + 118, gate["cy"] + 51, "closes 5 min after the")
d.note(bur["r"] + 118, gate["cy"] + 77, "primary has room again")

d.legend(62, 890, [("always", {}), ("only while bursting", {"dash": True})])
d.note(1268, 896, "Numbers match How the Burst Works", "end")
d.save("guide-gate.svg")
