# Bursting an ARC runner scale set on OpenShift

You run GitHub's Actions Runner Controller (ARC) on your own OpenShift cluster, on a fixed amount of compute. Most days that's enough. Then everyone pushes before a release and jobs sit in the queue. This runs the same scale set on a second cluster, kept closed, and opens it while the first one is full.

One label on the scale set turns it on. Developers change nothing. ARC runs the runners on both clusters, and the decision to open comes from ARC's own metrics on the primary, so nothing asks GitHub how long the queue is. It's built from ARC, KEDA, Argo CD, Prometheus and Open Cluster Management (the upstream of ACM), with no service of its own to maintain.

**This branch delivers the same design from values files in Git, with no twin policy.** It suits a team that already keeps one values file per scale set and deploys with Argo CD:

- `values/base.yaml` is shared, `values/sets/<set>.yaml` sizes one scale set, and `values/sets/<set>.burst.yaml` is what changes on a burst cluster.
- `apps/ci-runners-appset.yaml` installs every scale set on the home cluster and the main one, closed, on each burst cluster.
- `apps/ci-runners-gate-appset.yaml` installs the gate that opens it.
- `platform/hub/policy-runner-prereqs.yaml` prepares a cluster before runners start there: namespace, SCC binding and the ConfigMap the runner template mounts.

The guide below still describes the label and twin policy from [the arc-gated branch](https://github.com/naeemarsalan/ocp-hybrid-bursting/tree/arc-gated).

| You want to | Read |
|---|---|
| Set it up | [docs/deploy.md](docs/deploy.md) |
| Run your workflows on it | [docs/developers.md](docs/developers.md) |
| Size it, secure it, fix it | [docs/operations.md](docs/operations.md) |

## What it looks like

Runners connect out to GitHub and ask for work. Nothing connects in, so there's no load balancer, Route or DNS name to set up.

![Top row, turning it on: a labelled ApplicationSet, the ACM policy, the Placement, Argo CD and a smoke workflow. Bottom row, a burst: developers, the GitHub Actions queue, ARC on the primary, Prometheus, KEDA on the burst cluster, ARC on the burst cluster and the GitHub credential](images/arc-burst.png)

1. **You label the scale set's ApplicationSet** with `bursting.platform.io/arc=true`.
2. **An ACM policy on the hub writes a twin**: the same scale set for the burst cluster, closed, and a gate to open it. [How the label works](docs/operations.md#how-the-label-works) has the detail.
3. **A Placement picks the burst cluster**, the one labelled `bursting.platform.io/role=target`.
4. **Argo CD syncs the twin.** The burst scale set has a maximum of 0, so it takes no jobs.
5. **ARC on the primary reports how busy it is**, and Prometheus holds the numbers.
6. **KEDA on the burst cluster asks Prometheus** whether the primary has been full for two minutes. If it has, KEDA opens the gate and a second policy raises the burst scale set's maximum.
7. **ARC on the burst cluster takes the waiting jobs**, one runner per job, up to that maximum.

## How it decides

The primary is full when every runner ARC may have is busy:

```
gha_busy_runners >= gha_max_runners, for the whole of the last 2 minutes
```

While that's true, the burst scale set is open, with a maximum of 10 by default. Five minutes after it stops being true, the maximum goes back to 0. Jobs already running on the burst cluster finish.

ARC has no setting that says "use this cluster first", and nothing KEDA can scale. So KEDA scales a gate, a Deployment with one do-nothing pod, and a policy copies the gate's state onto the scale set's `maxRunners`. That's the whole link between the two.

The two scale sets have different names, and the burst one carries the primary's name as a label. That's what lets one `runs-on` reach both without a runner group, so it works on a single repo as well as an organisation.

## What a burst looks like

These are measured runs with five-minute jobs, a primary maximum of 4, a burst maximum of 10, a two-minute window and the image already on the nodes. The primary was a single-node cluster managed by the hub.

| | 6 jobs | 20 jobs |
|---|---|---|
| Most at once, primary / burst | 4 / 2 | 4 / 10 |
| Jobs run, primary / burst | 4 / 2 | 8 / 12 |
| Runners started on the burst cluster | 2 | 12 |
| Queued to running, on the primary | 14 s | 13 s |
| Queued to running, first burst jobs | 3 min 42 s | 3 min 37 s |
| Whole run | 8 min 49 s | 15 min 1 s |
| Failed jobs | 0 | 0 |

With 20 jobs, 4 started on the primary straight away and 10 on the burst cluster three and a half minutes later, the moment the gate opened. When the primary's first 4 finished it took 4 more by itself. The last 2 went to the burst cluster about a minute after its first 10 finished. The burst cluster started 12 runners for 12 jobs and none sat idle. Five minutes after the primary emptied, the gate closed.

## What you give up for not asking GitHub

ARC's metrics say the primary is full. They don't say how many jobs are waiting. That no longer decides how many runners start, because ARC on the burst cluster counts its own jobs. It still decides when:

- **A job that bursts waits three to four minutes**, the two-minute window plus the time for the metric to arrive, the gate to open and a runner to start.
- **The burst cluster stays open for five minutes after the primary frees up.** In that time GitHub can give a new job to either cluster.
- **If the primary is down, nothing bursts**, because there are no metrics to say it's full.

If you'd rather count the queue, [the github-runners branch](https://github.com/naeemarsalan/ocp-hybrid-bursting/tree/github-runners) does that with KEDA's GitHub trigger. [The arc-burst branch](https://github.com/naeemarsalan/ocp-hybrid-bursting/tree/arc-burst) is an earlier version of this one, with ARC on the primary only and plain runners started by KEDA on the burst cluster.

## Is it a good fit

It suits builds and tests that can run on either cluster. Check these first:

- **The job can't need a network only the primary reaches.** Once the primary is full, you don't choose which cluster it lands on.
- **Runners have no Docker and no root**, on either cluster. [The developer page](docs/developers.md#what-a-runner-has) says what a runner has.
- **Both clusters need ARC and the same GitHub credential.** The burst cluster also needs KEDA and the ACM policy add-ons.

## What's in here

```
apps/arc-runners-appset.yaml              the ARC scale set, one file per scale set
charts/burst-gate                         the gate: a Deployment, its ScaledObject and the query
platform/arc                              controller values, the SCC binding and the metrics scrape
platform/hub                              Placements, settings and the two policies
platform/keda                             KEDA, for the burst cluster
.github/workflows/arc-smoke.yaml          two jobs more than the primary can take
.github/workflows/arc-drill.yaml          20 jobs at once
docs/                                     deploy, developers, operations
```

Bursting a web app with the same pattern is on [the main branch](https://github.com/naeemarsalan/ocp-hybrid-bursting/tree/main).
