# Bursting from one OpenShift cluster to another with a single label

You have a stateless app on one OpenShift cluster. Most of the time it fits. A few hours a month it doesn't, and you'd rather borrow capacity from a second cluster than buy hardware for the peak. This repo shows what's possible with open source components: Argo CD, KEDA, Prometheus, HAProxy, and Open Cluster Management, the upstream of ACM. It has the reference architecture and working manifests for it. Swap any of them for the supported or commercial version you already run.

The app team puts one label on their ApplicationSet. If the app meets [a short list of requirements](#the-contract), the platform does the rest: it deploys a second copy of the app at zero pods on the burst cluster, gives it a KEDA ScaledObject that watches total demand in an external Prometheus, and, unless you turn it off, runs a probe Job that proves the wiring works from where KEDA sits. Your global load balancer already has both sites as members, and it starts sending traffic to the burst site when that site's health check goes green.

To deploy it, start with [the step by step guide](docs/deploy.md).

## What it looks like

![Top row, turning it on: a labelled ApplicationSet, the ACM policy, the Placement, Argo CD and the probe Job. Bottom row, a burst: users, the GSLB, the burst and primary clusters, the external Prometheus and KEDA scaling the burst copy](images/architecture.png)

One assumption: your external Prometheus already has the metrics from both clusters. How they get there is up to you. [What the query needs](docs/scaling-signal.md#what-has-to-be-in-prometheus) is two series and a `cluster` label.

Following the numbers:

1. **The app team labels their ApplicationSet** with `bursting.platform.io/enabled=true`. It goes on the ApplicationSet and not the Application, because ApplicationSet owns the Applications it generates and would strip the label off again.
2. **An ACM policy on the hub sees the label.** It's a ConfigurationPolicy that does a `lookup` for labelled ApplicationSets and writes a twin for each one, called `<name>-burst`. The twin has two sources: the app's own chart, untouched, and the platform's `burst-kit` chart.
3. **A Placement decides where the twin goes.** It picks ManagedClusters labelled `bursting.platform.io/role=target`. App teams say what can burst, the platform team says where, and neither needs the other to make a change.
4. **Argo CD syncs the twin** to the burst cluster and, if the probe is on, waits for the probe Job. If the probe fails, the sync operation fails and names the broken layer. The probe reports, it doesn't gate: the ScaledObject is already live by then, and Argo CD can still show the Application as Healthy. So look at the sync result, not the health.
5. **KEDA on the burst cluster asks one question** every 15 seconds: how much demand is there, across all clusters, beyond what the primary can absorb?
6. **KEDA scales the burst copy** from 0 to 1 itself, then hands over to an HPA that runs `overflow / rps-per-pod` pods.
7. **The GSLB health check goes green.** An OpenShift Route with no pods behind it answers 503. As soon as one pod is ready it answers 200, the burst site joins the DNS answer, and users start landing there.

Nothing tells the load balancer that a burst has started. It finds out the way it finds out everything else, by checking. That's what lets you bring whichever GSLB you already own.

## What a burst looks like on a real cluster

![Three stacked charts over the drill: requests per second by site, burst pods, and whether the load balancer had the burst site in rotation](images/burst-timeline.png)

The load steps from 10 to 60 requests a second at two and a half minutes. The first burst pod was ready within 29 seconds and the burst site was taking traffic at about 36, so for that long the primary carried three times its declared capacity alone. KEDA and the HPA went 1, 2, 4 as the two-minute rate window filled, reaching 4 pods 98 seconds after the step. Overflow is 40 and a pod is declared at 10, so 4 is the right answer, and it stayed at 4 until the load dropped even though half the traffic had moved. An earlier drill took about 80 seconds to get the burst site into rotation, so don't plan on 36.

When the load dropped back to 10, the burst copy stayed at 4 for over two and a half minutes, went to 2, and was at 0 by 193 seconds. That's where the red bar is. For about 11 seconds every request sent to the burst site failed, 56 of them, until the health check took it out. Nothing else failed in 32,101 requests. It's a known gap in the design, and a DNS-based GSLB would make it longer. [The load balancing doc](docs/load-balancing.md#the-gap-when-the-last-pod-goes) has the detail.

Full results, including the bugs the drills found, are in [docs/lab.md](docs/lab.md).

## The contract

The app team's side is one label and, if the defaults don't fit, a few annotations:

```yaml
metadata:
  labels:
    bursting.platform.io/enabled: "true"
  annotations:
    bursting.platform.io/rps-per-pod: "50"     # what one pod handles at your latency target
    bursting.platform.io/max-replicas: "10"    # ceiling on the burst cluster
    bursting.platform.io/target: app-x         # Deployment to scale, default: ApplicationSet name
    bursting.platform.io/route: app-x          # Route that carries the demand, default: same as target
    bursting.platform.io/probe: "false"        # turn the wiring probe off, default: on
    bursting.platform.io/host: app.example.com # host the probe checks, default: read from the Route
```

The label only works if the app fits what the policy expects:

- The ApplicationSet lives in `openshift-gitops`, and its template has a single `source`, not `sources`.
- The destination namespace is a literal, and the only placeholders in the source are `{{name}}` and `{{server}}`.
- `helm.releaseName` is set if the chart names objects after the release. Otherwise the twin's Deployment and Route get different names from the primary's and the query won't find them.
- The app answers `/healthz` through its Route, and the Route uses the global hostname on every cluster.
- It's stateless, and it doesn't bring its own HPA to the burst cluster.

`rps-per-pod` is the only number that really belongs to the app. Take it from a load test. Everything downstream, including when bursting starts, is that number multiplied by a replica count.

The platform team's side is one label per cluster:

```bash
oc label managedcluster <primary> bursting.platform.io/role=primary
oc label managedcluster <burst>   bursting.platform.io/role=target
```

Take the app label off and the twin, the burst copy and the probe are all pruned. In the reference build that took between 7 and 21 seconds.

## Why it's built this way

**Scale on total demand, not on what the primary is serving.** This is the one that bites. The [first version of this demo](https://git.arsalan.io/anaeem/keda-bursting) scaled on the primary's own request rate, and that's a loop waiting to happen: the burst pods come up, they take traffic, the primary's rate drops, KEDA decides the burst is over, the pods go away, and round it goes. Summing across both clusters gives a number that doesn't move when the load balancer moves traffic. [docs/scaling-signal.md](docs/scaling-signal.md) has the query and the arithmetic.

**An external Prometheus, not a query into the primary.** KEDA could query the primary's Thanos directly, but then it goes blind exactly when the primary is in trouble. With the metrics already outside both clusters, the burst side never connects in to the primary, and it can still see demand when the primary is struggling.

**Weighted, not burst-first.** If the burst site has the higher priority, then the first burst pod to go ready gets 100% of production while the primary sits idle. Weights keep the primary working. They need sizing though, and equal weights are usually wrong. See [docs/load-balancing.md](docs/load-balancing.md).

**The probe is optional, and it runs on the burst cluster.** Bursting works the same without it, but then the first real burst is the first test. Testing from a laptop proves the laptop's network. The Job uses the burst cluster's DNS, its egress path, the mounted credential and the same query as the ScaledObject, rendered from the same template. [docs/verification.md](docs/verification.md) lists the checks.

## What will catch you out

These are the problems that don't show up until there's real traffic or something fails.

| Thing | What happens | What to do |
|---|---|---|
| Cold start | Image pull, then a new worker if nothing has room. Minutes, not seconds | Keep headroom on the burst cluster, or size the primary to ride it out |
| Last pod going away | Clients holding a cached DNS answer still go to the burst site and get 503 | Short TTL, and read [the section on it](docs/load-balancing.md#the-gap-when-the-last-pod-goes) |
| Equal weights | The primary can be pushed past its declared capacity while the burst site has room | Weight by capacity |
| Apps that ship their own HPA | Two autoscalers on one Deployment | The chart needs a switch to turn its HPA off on burst clusters |
| Two Prometheus replicas per cluster | Every series arrives twice and demand doubles | Collapse on `prometheus_replica` before summing. `burst-kit` does |
| Prometheus down | No signal, so no burst | `fallbackReplicas` in `burst-kit` only helps if a burst is already running. At the default of 0, an outage mid-burst takes the burst copy to zero after `cooldownPeriod`. Any other number holds it there, but nothing starts a burst from idle. The policy doesn't pass it per app yet |
| A cluster loses contact with the hub | Without tolerations on the Placement, Argo CD deletes the app from it, and that includes the primary. [It happened in the reference build](docs/lab.md#when-the-burst-cluster-dropped-off-the-hub) | Keep the `unreachable` and `unavailable` tolerations in `platform/hub/placements.yaml` |
| GSLB with every member down | Several products fail open and answer with all sites | Know what yours does before you need to |

## Deploying it

**[docs/deploy.md](docs/deploy.md) is the step by step guide.** It takes nine steps from two clusters and a hub to a working burst, with a check at the end of each one.

**[docs/components.md](docs/components.md) lists the settings for each component**, marked required, important or nice to have: the GSLB, Prometheus, KEDA, ACM and Argo CD, the app and the burst cluster's nodes.

## What's in here

The docs explain it, and the other folders are what gets deployed.

```
docs/deploy.md           step by step deployment, with a check per step
docs/components.md       settings per component: required, important, nice to have
docs/platforms.md        self-managed, ROSA, OSD, ARO: what changes on each
docs/load-balancing.md   what your GSLB has to do, product by product, and sizing the weights
docs/scaling-signal.md   the query, why it doesn't flap, what Prometheus has to hold
docs/verification.md     the optional probe and what each check proves
docs/flow.md             onboarding, burst, scale-back and failures, step by step
docs/lab.md              the reference build, its results, how to rebuild and tear down
docs/poc-plan.md         how to prove it on your own clusters and GSLB
docs/diagrams/           diagram sources and render.sh
apps/                    the app team's ApplicationSet
charts/demo-app          sample app, knows nothing about bursting
charts/burst-kit         ScaledObject, probe Job and CronJob
platform/hub             Placements, GitOpsCluster, the twin policy
platform/burst-cluster   Custom Metrics Autoscaler
platform/monitoring      one way to feed Prometheus, skip it if yours has the metrics
platform/haproxy         open source load balancer for the reference build
scripts/loadgen.py       fixed-rate load generator for the drills
```

## What this doesn't cover

Stateful apps. The burst copy has no path back to a database on the primary, on purpose.

It also doesn't cover cost controls beyond `max-replicas`, or more than one burst cluster per app. The Placement would happily select two, but each would size itself for the whole overflow and you'd run double.
