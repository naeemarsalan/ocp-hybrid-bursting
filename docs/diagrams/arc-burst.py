#!/usr/bin/env python3
"""Draws arc-burst.svg. Edit the cards and links here, then run ./render.sh."""
from foil import Diagram

d = Diagram(2172, 1330, "Bursting an ARC runner scale set with one label",
            "A label on the ARC scale set's ApplicationSet makes an ACM policy generate a twin: the same scale set on the burst "
            "cluster, closed. At run time ARC on the primary takes jobs up to its maximum and reports how busy it is. When "
            "Prometheus shows it full, KEDA opens the burst scale set and ARC there takes the waiting jobs.")
C = [62, 483, 904, 1325, 1746]

d.heading(62, 168, "Turning it on, from the hub")
app = d.card(C[0], 200, "ApplicationSet", "label", ["the ARC scale set", "`arc=true", "GitHub's own chart"], "one label", 1)
pol = d.card(C[1], 200, "ACM policy", "doc", ["finds the label", "writes a twin: the same", "scale set, closed"], "twin generated", 2)
plc = d.card(C[2], 200, "Placement", "target", ["picks the burst cluster", "`role=target", "owned by platform team"], "where it may burst", 3)
arg = d.card(C[3], 200, "Argo CD", "sync", ["syncs ARC to the", "primary and the twin to", "the burst cluster"], "twin synced", 4)
smk = d.card(C[4], 200, "Smoke workflow", "shield", ["more jobs than the", "primary can take, each", "prints its cluster"], "proves the burst")
for a, b in ((app, pol), (pol, plc), (plc, arg), (arg, smk)):
    d.link(f"M{a['r'] + 12} {a['cy']}H{b['l'] - 10}")

d.heading(62, 560, "During a burst, without the hub")
dev = d.card(C[0], 800, "Developers", "users", ["push or open a PR", "`runs-on: arc-burst", "nothing else changes"])
gh = d.card(C[1], 800, "GitHub Actions", "globe", ["holds the job queue", "gives each job to a", "free runner"], "the queue")
prom = d.card(C[2], 630, "Prometheus", "chart", ["holds the primary's", "ARC metrics", "`gha_busy_runners"], "is the primary full?", 5)
arc = d.card(C[2], 970, "ARC, primary", "server", ["GitHub's controller", "one pod per job, up to", "the fixed maximum"], "0 to max runners")
keda = d.card(C[3], 630, "KEDA, burst", "scale", ["full for two minutes?", "opens the gate, and a", "policy lifts maxRunners"], "asks every 30 s", 6)
rb = d.card(C[4], 630, "ARC, burst", "cluster", ["the same scale set", "closed until the gate", "opens, one pod per job"], "0 to burst max", 7)
cr = d.card(C[4], 970, "GitHub credential", "lock", ["ARC's own Secret", "the same on both", "clusters"], "jobs never see it")

d.link(f"M{dev['r'] + 12} {dev['cy']}H{gh['l'] - 10}")
x = gh["r"]
d.link(f"M{x + 10} {gh['cy'] + 40}C{x + 60} {gh['cy'] + 40} {x + 40} {arc['cy']} {arc['l'] - 10} {arc['cy']}")
d.link(f"M{arc['cx']} {arc['t'] - 8}V{prom['b'] + 86}")
d.note(arc["cx"] + 16, arc["t"] - 28, "busy and maximum runners")
d.link(f"M{prom['r'] + 12} {prom['cy']}H{keda['l'] - 10}")
d.link(f"M{keda['r'] + 12} {keda['cy']}H{rb['l'] - 10}", dash=True)
# the burst scale set takes waiting jobs from GitHub
d.link(f"M{rb['cx']} {rb['t'] - 8}V616Q{rb['cx']} 596 {rb['cx'] - 20} 596H{gh['cx'] + 20}Q{gh['cx']} 596 {gh['cx']} 616V{gh['t'] - 10}", dash=True)
d.note(gh["cx"] + 30, 586, "ARC on the burst cluster takes the jobs still waiting")
d.link(f"M{cr['cx']} {cr['t'] - 8}V{rb['b'] + 86}")
d.link(f"M{cr['l'] - 10} {cr['cy']}H{arc['r'] + 12}")

d.legend(62, 1250, [("always", {}), ("only while bursting", {"dash": True})])
d.note(2110, 1256, "Numbers match the walkthrough in the README", "end")
d.save("arc-burst.svg")
