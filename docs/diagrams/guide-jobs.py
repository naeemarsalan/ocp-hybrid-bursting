#!/usr/bin/env python3
"""Draws guide-jobs.svg. Edit the cards and links here, then run ./render.sh."""
from foil import Diagram

d = Diagram(1330, 960, "One runs-on, two scale sets",
            "A job asks for the primary scale set by name. The burst scale set carries that name as a scale set label, so "
            "GitHub can give the job to either one. The burst scale set takes jobs only while its maxRunners is above 0.")
C = [62, 483, 904]
T, B = 200, 570

d.heading(C[0], 168, "Where a job can run")
wf = d.card(C[0], 385, "Workflow", "doc", ["a job asks for", "`runs-on: ci-linux", "nothing else changes"])
gh = d.card(C[1], 385, "GitHub Actions", "globe", ["offers the job to any", "scale set whose name", "or label matches"], "the queue")
pri = d.card(C[2], T, "Primary scale set", "server", ["`name: ci-linux", "the one you run today,", "on the primary cluster"], "takes jobs to its max", 1)
bur = d.card(C[2], B, "Burst scale set", "cluster", ["`name: ci-linux-burst", "`label: ci-linux", "`maxRunners: 0"], "closed until opened", 2)

d.link(f"M{wf['r'] + 12} {wf['cy']}H{gh['l'] - 10}")
x, y = gh["r"], gh["cy"]
m = x + 30
d.link(f"M{x + 10} {y - 20}H{m - 10}Q{m} {y - 20} {m} {y - 30}V{pri['cy'] + 10}Q{m} {pri['cy']} {m + 10} {pri['cy']}H{pri['l'] - 10}")
d.link(f"M{x + 10} {y + 20}H{m - 10}Q{m} {y + 20} {m} {y + 30}V{bur['cy'] - 10}Q{m} {bur['cy']} {m + 10} {bur['cy']}H{bur['l'] - 10}", dash=True)

d.legend(62, 890, [("always", {}), ("only while the gate is open", {"dash": True})])
d.save("guide-jobs.svg")
