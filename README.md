# Burstable GitHub Actions runners on OpenShift

Your self-hosted runners live on one OpenShift cluster, and most days that's enough. Then everyone pushes before a release and jobs sit in the queue. This sends the extra jobs to a second cluster, and takes that capacity back to zero when the queue is empty.

One label on the runner pool turns it on. Developers change one line in a workflow. It's built from KEDA, Argo CD, Open Cluster Management (the upstream of ACM) and GitHub's own runner image, with no service of its own to maintain.

| You want to | Read |
|---|---|
| Set it up | [docs/deploy.md](docs/deploy.md) |
| Run your workflows on it | [docs/developers.md](docs/developers.md) |
| Size it, secure it, fix it | [docs/operations.md](docs/operations.md) |

## What it looks like

Runners connect out to GitHub and ask for work. Nothing connects in, so there's no load balancer, Route or DNS name to set up.

![Top row, turning it on: a labelled ApplicationSet, the ACM policy, the Placement, Argo CD and a smoke workflow. Bottom row, a burst: developers, the GitHub Actions queue, KEDA on both clusters, burst and primary runners, and the GitHub credential](images/runners.png)

1. **You label the runner pool's ApplicationSet** with `bursting.platform.io/runners=true`.
2. **An ACM policy on the hub writes a twin**, the same chart with `burst.enabled=true`.
3. **A Placement picks the burst cluster**, the one labelled `bursting.platform.io/role=target`.
4. **Argo CD syncs the twin.** It's a KEDA ScaledJob with no pods.
5. **KEDA on the burst cluster counts the jobs** in GitHub, queued and running, and takes off what the primary handles.
6. **KEDA starts one pod for each job left over**, up to the burst maximum.
7. **Each runner pulls one job, runs it and exits.** Nothing has to stop a busy runner to scale down.

## How many runners start

The burst cluster only takes what the primary can't.

```
new burst runners = jobs queued or running - primaryRunners - burst runners already there
```

With a primary pool of 4 and a burst maximum of 10:

| Jobs in GitHub | On the primary | On the burst cluster |
|---|---|---|
| 3 | 3 | 0 |
| 10 | 4 | 6 |
| 20 | 4 | 10, and 6 wait |

The primary gets a plain ScaledJob that stops at 4. The burst cluster's does the subtraction with KEDA's own settings:

```yaml
maxReplicaCount: 14                         # primaryRunners + burstRunners
scalingStrategy:
  strategy: custom
  customScalingQueueLengthDeduction: 4      # primaryRunners
  customScalingRunningJobPercentage: "1.0"  # burst runners already there
```

`maxReplicaCount` is the two pools added together, because KEDA applies that cap before it takes the deduction off. The [chart](charts/runner-pool/templates/scaledjob.yaml) works it out from the two pool sizes.

## What a burst looks like

These are measured runs with three-minute jobs, a primary pool of 4, a burst maximum of 10 and the image already on the nodes.

| | 5 jobs | 20 jobs |
|---|---|---|
| Most at once, primary / burst | 4 / 1 | 4 / 10 |
| Jobs run, primary / burst | 4 / 1 | 8 / 12 |
| Queued to running, first jobs | about 20 s | 28 to 35 s |
| Whole run | 3 min 28 s | 7 min 6 s |
| Failed jobs | 0 | 0 |

With 20 jobs, 14 started straight away and 6 waited for a slot. When the first 14 finished, 4 more started on the primary and only 2 on the burst cluster, so the overflow shrank with the queue. Both sides were at zero within seconds of the last job.

## Is it a good fit

It suits builds and tests that can run on either cluster. Check these first:

- **The job can't need a network only the primary reaches.** You don't choose which cluster it lands on.
- **It can't need Docker or root.** `docker build`, `container:`, `services:` and `sudo` don't work here. [The developer page](docs/developers.md#what-a-runner-has) says what to do instead.
- **One pool serves one repo.** For more repos, add more pools.

## Why not ARC

GitHub's [Actions Runner Controller](https://docs.github.com/en/actions/concepts/runners/actions-runner-controller) is the usual way to run these on Kubernetes, and on one cluster it's a good choice. Across two, both can serve the same pool name from different runner groups, but GitHub decides which one gets each job and you can't set an order. Use ARC if both clusters are always on. Use this if one is home and the other is overflow.

## What's in here

```
apps/runner-pool-appset.yaml              the runner pool, and the only file you edit per pool
charts/runner-pool                        ScaledJob, credential reference, service account
platform/hub                              Placements and the policy that writes the twin
platform/keda                             KEDA, for both clusters
.github/workflows/runner-smoke.yaml       one job more than the primary can take
.github/workflows/runner-drill.yaml       20 jobs at once
.github/workflows/runner-example.yaml     an ordinary build, and what the runner has
docs/                                     deploy, developers, operations
```

Bursting a web app with the same pattern is on [the main branch](https://github.com/naeemarsalan/ocp-hybrid-bursting/tree/main).
