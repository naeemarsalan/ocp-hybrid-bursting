# Bursting an ARC runner scale set on OpenShift

You run GitHub's Actions Runner Controller (ARC) on your own OpenShift cluster, on a fixed amount of compute. Most days that's enough. Then everyone pushes before a release and jobs sit in the queue. This starts extra runners on a second cluster while the first one is full, and stops when it isn't.

One label on the scale set turns it on. Developers change nothing. The decision comes from ARC's own metrics on the primary cluster, so nothing asks GitHub how long the queue is. It's built from ARC, KEDA, Argo CD, Prometheus and Open Cluster Management (the upstream of ACM), with no service of its own to maintain.

| You want to | Read |
|---|---|
| Set it up | [docs/deploy.md](docs/deploy.md) |
| Run your workflows on it | [docs/developers.md](docs/developers.md) |
| Size it, secure it, fix it | [docs/operations.md](docs/operations.md) |

## What it looks like

Runners connect out to GitHub and ask for work. Nothing connects in, so there's no load balancer, Route or DNS name to set up.

![Top row, turning it on: a labelled ApplicationSet, the ACM policy, the Placement, Argo CD and a smoke workflow. Bottom row, a burst: developers, the GitHub Actions queue, ARC on the primary, Prometheus, KEDA on the burst cluster, burst runners and the GitHub credential](images/arc-burst.png)

1. **You label the scale set's ApplicationSet** with `bursting.platform.io/arc=true`.
2. **An ACM policy on the hub writes a twin**, a pool of burst runners for the same scale set.
3. **A Placement picks the burst cluster**, the one labelled `bursting.platform.io/role=target`.
4. **Argo CD syncs the twin.** It's a KEDA ScaledJob with no pods.
5. **ARC on the primary reports how busy it is**, and Prometheus holds the numbers.
6. **KEDA on the burst cluster asks Prometheus** whether the primary has been full for two minutes.
7. **If it has, KEDA starts burst runners.** Each one pulls one waiting job, runs it and exits.

## How it decides

The primary is full when every runner ARC may have is busy:

```
gha_busy_runners >= gha_max_runners, for the whole of the last 2 minutes
```

While that's true, KEDA keeps a set number of runners going on the burst cluster, 10 by default. When the primary has a free runner again, KEDA starts no more.

The burst runners aren't part of ARC. They're plain runners that register with the scale set's name as their label, and GitHub gives a job to either kind. That was the first thing tested: with the primary full, a plain runner on the second cluster picked up a job that asked for the scale set.

## What a burst looks like

@@NUMBERS@@

## What you give up for not asking GitHub

ARC's metrics say the primary is full. They don't say how many jobs are waiting, because ARC only reports the jobs it has accepted and it accepts no more than its maximum. So:

- **The burst is a fixed size**, not one runner for each waiting job.
- **Runners that find no job stop by themselves** after 10 minutes. Until then they take the next job queued, even if the primary has room.
- **A job that bursts waits about three minutes**, the two-minute window plus the time for the metric to arrive and a runner to start.
- **If the primary is down, nothing bursts**, because there are no metrics to say it's full.

If you'd rather count the queue, [the github-runners branch](https://github.com/naeemarsalan/ocp-hybrid-bursting/tree/github-runners) does that with KEDA's GitHub trigger and starts exactly one runner for each waiting job.

## Is it a good fit

It suits builds and tests that can run on either cluster. Check these first:

- **The job can't need a network only the primary reaches.** Once the primary is full, you don't choose which cluster it lands on.
- **Burst runners have no Docker and no root.** If your ARC runners use a container mode, jobs that need it can't burst. [The developer page](docs/developers.md#what-a-runner-has) says what a burst runner has.
- **The scale set serves one repo.** ARC can also serve an organisation, but the burst chart registers runners on a repo.

## What's in here

```
apps/arc-runners-appset.yaml              the ARC scale set, and the only file you edit per scale set
charts/burst-runners                      ScaledJob, service account and the query
platform/arc                              controller values, the SCC binding and the metrics scrape
platform/hub                              Placements, settings and the policy that writes the twin
platform/keda                             KEDA, for the burst cluster
.github/workflows/arc-smoke.yaml          two jobs more than the primary can take
docs/                                     deploy, developers, operations
```

Bursting a web app with the same pattern is on [the main branch](https://github.com/naeemarsalan/ocp-hybrid-bursting/tree/main).
