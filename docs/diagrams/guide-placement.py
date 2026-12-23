#!/usr/bin/env python3
"""Draws guide-placement.svg. Edit the cards and links here, then run ./render.sh."""
from foil import Diagram

d = Diagram(1330, 900, "Placing the scale sets with ACM",
            "One label on each managed cluster says whether it is the primary or a burst target. A Placement per role turns "
            "the label into a list of clusters. Argo CD installs that role's values there, and a Policy prepares the targets.")
C = [62, 483, 904]
T, B = 200, 570

d.heading(C[0], 168, "On the hub")
d.heading(C[2], 168, "On the managed clusters")
p1 = d.card(C[0], T, "Placement", "target", ["`burst-primary", "selects clusters with", "`role=primary"], "label becomes a list")
a1 = d.card(C[1], T, "ApplicationSet", "sync", ["ARC chart with", "`primary.yaml", "one app per cluster"], "Argo CD installs")
c1 = d.card(C[2], T, "Primary cluster", "server", ["primary scale set", "runs jobs as it", "does today"], "role=primary")
p2 = d.card(C[0], B, "Placement", "target", ["`burst-targets", "selects clusters with", "`role=target"], "label becomes a list")
a2 = d.card(C[1], B, "ApplicationSet, Policy", "doc", ["`burst.yaml", "plus the gate, KEDA", "and the prerequisites"], "installs and prepares")
c2 = d.card(C[2], B, "Burst cluster", "cluster", ["burst scale set", "and gate, closed", "until needed"], "role=target")
for a, b in ((p1, a1), (a1, c1), (p2, a2), (a2, c2)):
    d.link(f"M{a['r'] + 12} {a['cy']}H{b['l'] - 10}")
d.save("guide-placement.svg")
