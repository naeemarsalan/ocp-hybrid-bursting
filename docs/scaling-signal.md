# The scaling signal

KEDA on the burst cluster asks the external Prometheus one question: how much demand is there that the primary can't absorb? Everything else in this repo is plumbing for that number, so it's worth getting right.

## Why not just watch the primary

The obvious signal is the primary's own request rate, or its CPU. Both fall as soon as bursting works, because the load balancer moves traffic away. KEDA sees the fall, scales the burst copy down, the traffic comes back, and it starts again. Any signal that the load balancer can change will do this.

Total demand doesn't change when traffic moves. If users are sending 60 requests a second, the sum across both routers is 60 whether the split is 60/0 or 20/40.

## The query

This is what `burst-kit` renders for the demo app, where the burst cluster is `asaran` and one pod handles 10 requests a second:

```promql
clamp_min(
  sum(max without (prometheus_replica) (
    rate(haproxy_backend_http_responses_total{exported_namespace="burst-demo", route="burst-demo"}[2m])))
  -
  (sum(max without (prometheus_replica) (
    kube_deployment_spec_replicas{namespace="burst-demo", deployment="burst-demo", cluster!="asaran"}))
   or vector(0)) * 10
, 0)
```

Reading it in order:

- **Demand.** Responses per second on that Route across every cluster. There's no `cluster` matcher, and that's the point.
- **Primary capacity.** The primary's replica count times `rps-per-pod`. `cluster!="asaran"` leaves out the burst copy, otherwise every burst pod would raise the bar it's being measured against.
- **`or vector(0)`.** If the primary disappears, its replica count goes with it, up to 5 minutes later, and without this the whole expression returns nothing. With it, capacity becomes 0 and the burst copy sizes for everything.
- **`clamp_min(..., 0)`.** Spare capacity on the primary isn't negative demand.

The ScaledObject's `threshold` is the same `rps-per-pod`, with `metricType: AverageValue`, so the HPA works out `overflow / rps-per-pod` and rounds up:

| Demand | Primary capacity | Overflow | Burst pods, max 6 |
|---|---|---|---|
| 10 | 20 | 0 | 0 |
| 24 | 20 | 4 | 1 |
| 60 | 20 | 40 | 4 |
| 120 | 20 | 100 | 6, capped |

If the primary has its own HPA, `kube_deployment_spec_replicas` is where it is right now and not where it could get to. Bursting would then start before the primary had finished scaling. Use `kube_horizontalpodautoscaler_spec_max_replicas{namespace="app-x",horizontalpodautoscaler="<hpa name>"}` in that term, and make sure your Prometheus has it. Change the whole selector and not only the metric name: it has no `deployment` label, so a straight swap matches nothing and capacity silently becomes 0. `burst-kit` doesn't have a switch for this yet, and my demo app runs a fixed count.

## Every series arrives twice

OpenShift runs two replicas of the cluster Prometheus on a multi-node cluster. Both scrape everything, so an external Prometheus usually ends up with both copies. They're told apart by a `prometheus_replica` label, which means a plain `sum()` counts them both.

I missed this the first time. My primary has three nodes and two Prometheus replicas, the burst cluster is single node with one, so the primary's demand and capacity were doubled and the burst cluster's weren't. At 60 requests a second the query said 50.6 when the answer is 40, and KEDA ran 6 pods where 4 were needed. It looked plausible, which is the worst kind of wrong.

`max without (prometheus_replica)` collapses each pair before the sum. If your receiver already deduplicates HA pairs, as Thanos and Mimir can, it does no harm.

## What has to be in Prometheus

I'm assuming your Prometheus already collects from both clusters. This is what the query and the probe expect to find, each with a `cluster` label set to the ACM ManagedCluster name:

| Series | From | For |
|---|---|---|
| `haproxy_backend_http_responses_total` | Both | Demand |
| `kube_deployment_spec_replicas` | Primary | Capacity |
| `kube_cronjob_status_last_successful_time` | Burst | Alerting on the probe CronJob, optional |

The `cluster` label is the one to check. It's what keeps the burst copy out of the capacity term, and if yours is called something else or holds a different name, change it in [the query helper](../charts/burst-kit/templates/_helpers.tpl). Probe check 5 fails if the label isn't there.

If you only have the app's own request counter, the query changes a little. [docs/platforms.md](platforms.md#which-metric-you-scale-on) has that version.

## Tuning it

The defaults are a reasonable start. Change one at a time and repeat the load test.

| Setting | Value here | What it trades |
|---|---|---|
| `rate()` window | 2m | Shorter reacts sooner and is jumpier. Keep it at four scrapes or more |
| `pollingInterval` | 15 s | How often KEDA asks while at zero |
| `activationThreshold` | 1 | Overflow needed to go from 0 to 1. Raise it if you get one-pod bursts you don't want |
| Scale-down stabilisation | 120 s | How long the HPA waits out a dip |
| `cooldownPeriod` | 120 s | How long the last pod stays after demand has gone. Only applies to the step to zero |
| `fallbackReplicas` | 0 | What KEDA runs after three failed queries |

`rps-per-pod` is the one to spend time on. Load test a single pod and take the rate where latency is still inside your target, not the rate where it falls over.
