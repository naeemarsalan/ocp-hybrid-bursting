#!/usr/bin/env python3
"""Draws runners.svg. Edit the cards and links here, then run ./render.sh."""
from foil import Diagram

d = Diagram(2172, 1300, "Bursting GitHub Actions runners with one label",
            "A label on the runner pool's ApplicationSet makes an ACM policy generate a twin and Argo CD syncs it to the "
            "burst cluster. At run time KEDA on each cluster counts GitHub jobs. The primary takes its fixed share, the "
            "burst cluster starts one runner pod for each job beyond that, and runners connect out to GitHub to pull a job.")
C = [62, 483, 904, 1325, 1746]

d.heading(62, 168, "Turning it on, from the hub")
app = d.card(C[0], 200, "ApplicationSet", "label", ["the runner pool", "`runners=true", "holds both pool sizes"], "one label", 1)
pol = d.card(C[1], 200, "ACM policy", "doc", ["finds the label", "writes a twin: same", "chart, burst turned on"], "twin generated", 2)
plc = d.card(C[2], 200, "Placement", "target", ["picks the burst cluster", "`role=target", "owned by platform team"], "where it may burst", 3)
arg = d.card(C[3], 200, "Argo CD", "sync", ["syncs the pool to the", "primary and the twin to", "the burst cluster"], "twin synced", 4)
smk = d.card(C[4], 200, "Smoke workflow", "shield", ["one job more than the", "primary can take, each", "prints its cluster"], "proves the burst")
for a, b in ((app, pol), (pol, plc), (plc, arg), (arg, smk)):
    d.link(f"M{a['r'] + 12} {a['cy']}H{b['l'] - 10}")

d.heading(62, 560, "During a burst, without the hub")
dev = d.card(C[0], 770, "Developers", "users", ["push or open a PR", "`runs-on: burstable", "nothing else changes"])
gh = d.card(C[1], 770, "GitHub Actions", "globe", ["holds the job queue", "gives each job to the", "first free runner"], "the queue")
kb = d.card(C[2], 600, "KEDA, burst", "scale", ["counts queued and", "running jobs, minus", "the primary's share"], "asks every 30 s", 5)
kp = d.card(C[2], 940, "KEDA, primary", "scale", ["counts the same jobs", "stops at the pool's", "fixed size"], "asks every 30 s")
rb = d.card(C[3], 600, "Burst runners", "cluster", ["one pod per job", "zero pods until", "there's overflow"], "0 to burst max", 6)
rp = d.card(C[3], 940, "Primary runners", "server", ["one pod per job", "the pool's normal", "home"], "0 to pool size")
cr = d.card(C[4], 770, "GitHub credential", "lock", ["init container only", "swaps it for a config", "that works once"], "jobs never see it")

d.link(f"M{dev['r'] + 12} {dev['cy']}H{gh['l'] - 10}")
x = gh["r"]
d.link(f"M{kb['l'] - 10} {kb['cy']}C{x + 22} {kb['cy']} {x + 40} 815 {x + 10} 820")
d.link(f"M{kp['l'] - 10} {kp['cy']}C{x + 22} {kp['cy']} {x + 40} 950 {x + 10} 945")
d.link(f"M{kb['r'] + 12} {kb['cy']}H{rb['l'] - 10}", dash=True)
d.link(f"M{kp['r'] + 12} {kp['cy']}H{rp['l'] - 10}")
# runners pull their job from GitHub
d.link(f"M{rb['cx']} 868V880Q{rb['cx']} 899 {rb['cx'] - 20} 899", dash=True, arrow=False)
d.link(f"M{rp['cx']} {rp['t'] - 8}V918Q{rp['cx']} 899 {rp['cx'] - 20} 899H{x + 10}")
d.badge(1290, 899, 7)
d.note(1262, 889, "runners connect out and pull one job each", "end")
x = cr["l"]
d.link(f"M{x - 10} 850C{x - 40} 840 {x - 14} 720 {rb['r'] + 10} {rb['cy']}", dash=True)
d.link(f"M{x - 10} 890C{x - 40} 900 {x - 14} 1020 {rp['r'] + 10} {rp['cy']}")
# Argo CD delivers to the burst cluster
d.link(f"M{arg['l'] + 24} {arg['b'] + 8}V510Q{arg['l'] + 24} 530 {arg['l'] + 4} 530H{kb['cx'] + 20}Q{kb['cx']} 530 {kb['cx']} 550V{kb['t'] - 10}")
d.note(kb["cx"] + 24, 518, "runner pool, burst on")

d.legend(62, 1220, [("always", {}), ("only while bursting", {"dash": True})])
d.note(2110, 1226, "Numbers match the walkthrough in the README", "end")
d.save("runners.svg")
