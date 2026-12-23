#!/usr/bin/env python3
"""Draws guide-acm.svg. Edit the cards and links here, then run ./render.sh."""
from foil import Diagram

d = Diagram(2172, 960, "Placing the scale sets with ACM",
            "One label on each managed cluster says whether it is the primary or a burst target. Two Placements turn the labels "
            "into lists of clusters. An ApplicationSet installs the right values on each list and a Policy prepares the targets.")
C = [62, 620, 1178, 1746]
T, B = 200, 570

d.heading(C[0], 168, "On the hub")
d.heading(C[3], 168, "On the managed clusters")
lab = d.card(C[0], 385, "Cluster labels", "label", ["one on each cluster:", "`role=primary", "`role=target"], "one label each")
plc = d.card(C[1], 385, "Placements", "target", ["`burst-primary", "`burst-targets", "labels become lists"], "who gets what")
app = d.card(C[2], T, "ApplicationSets", "sync", ["one per Placement,", "ARC chart with that", "role's values"], "Argo CD installs")
pol = d.card(C[2], B, "Policies", "doc", ["prerequisites, KEDA,", "and the rule that", "opens the gate"], "targets prepared")
pri = d.card(C[3], T, "Primary cluster", "server", ["primary scale set", "`primary.yaml", "runs jobs as today"], "role=primary")
bur = d.card(C[3], B, "Burst cluster", "cluster", ["burst scale set, gate", "`burst.yaml", "closed until needed"], "role=target")

d.link(f"M{lab['r'] + 12} {lab['cy']}H{plc['l'] - 10}")
x, y = plc["r"], plc["cy"]
d.link(f"M{x + 10} {y - 20}C{x + 70} {y - 20} {x + 40} {app['cy']} {app['l'] - 10} {app['cy']}")
d.link(f"M{x + 10} {y + 20}C{x + 70} {y + 20} {x + 40} {pol['cy']} {pol['l'] - 10} {pol['cy']}")
d.link(f"M{app['r'] + 12} {app['cy']}H{pri['l'] - 10}")
d.link(f"M{pol['r'] + 12} {pol['cy']}H{bur['l'] - 10}")
x = app["r"]
d.link(f"M{x + 12} {app['cy'] + 50}C{x + 120} {app['cy'] + 50} {x + 90} {bur['cy'] - 50} {bur['l'] - 10} {bur['cy'] - 50}")
d.save("guide-acm.svg")
