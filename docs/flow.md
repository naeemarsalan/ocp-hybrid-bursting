# What happens, step by step

Four flows: turning bursting on, a burst, scaling back, and what each failure looks like. They follow the [architecture diagram](../images/architecture.png).

## Turning it on

One label sets off the whole chain, and nothing on the burst cluster is done by hand.

```mermaid
sequenceDiagram
    autonumber
    actor Dev as App team
    participant AS as ApplicationSet app-x
    participant Pol as ACM policy
    participant Argo as Argo CD (hub)
    participant B as Burst cluster
    participant Prom as External Prometheus

    Dev->>AS: label bursting.platform.io/enabled=true
    Pol->>AS: lookup by label, every 15 s
    Pol->>Argo: create ApplicationSet app-x-burst
    Argo->>Argo: PlacementDecision for role=target
    Argo->>B: sync app chart + burst-kit
    Note over B: KEDA sees no demand and takes<br/>the Deployment to 0
    B->>B: PostSync hook starts the probe Job
    B->>Prom: DNS, connect, auth, the real query
    Prom-->>B: one value, both clusters reporting
    B-->>Argo: Job succeeded, sync completes
```

Label to finished probe took 49 seconds in the reference build.

Nothing in the chart says "zero replicas". The twin deploys the app as it is, KEDA scales it down on its first poll, and the twin ignores `/spec/replicas` so Argo CD doesn't put it back. A couple of pods may start and stop on the burst cluster the first time. That's expected.

To check it from the hub:

```bash
oc -n openshift-gitops get policy burst-twin-generator
oc -n openshift-gitops get placementdecision -l cluster.open-cluster-management.io/placement=burst-targets \
  -o jsonpath='{.items[*].status.decisions[*].clusterName}{"\n"}'
oc -n openshift-gitops get applications.argoproj.io | grep burst
```

## A burst

Nothing here involves the hub. The burst cluster, Prometheus and the GSLB handle it between them.

```mermaid
sequenceDiagram
    autonumber
    participant U as Users
    participant G as GSLB
    participant P as Primary
    participant Prom as External Prometheus
    participant K as KEDA (burst cluster)
    participant B as Burst pods

    U->>G: resolve app.example.com
    G-->>U: primary (burst member is down)
    U->>P: requests climb past capacity
    P->>Prom: metrics
    loop every 15 s
        K->>Prom: total demand minus primary capacity
    end
    Prom-->>K: above zero
    K->>B: 0 to 1, then overflow / rps-per-pod
    G->>B: GET /healthz through the router
    B-->>G: 200, member up
    U->>G: resolve app.example.com
    G-->>U: primary or burst, by weight
    Note over K,Prom: traffic moved, total demand didn't,<br/>so the pod count holds
```

Where the time goes between load crossing capacity and the burst site taking traffic:

| Step | Time |
|---|---|
| Metrics arriving, and `rate()[2m]` picking up the rise | 20 to 40 s in my drills |
| KEDA's next poll | up to 15 s |
| Pod starting, image cached and a node with room | around 10 s |
| A new worker, if there's no room | minutes, depends on the platform |
| Health check going green | interval x successes, 10 s in the reference build |
| Cached DNS answers expiring | up to the TTL, only with a real GSLB |

End to end it took about 36 seconds in my last drill and about 80 in an earlier one, with the image already on the node and no DNS. Plan for the longer one. The primary has to carry the overload for that long by itself, so leave it some margin in `rps-per-pod`.

## Scaling back

1. Demand drops below the primary's capacity and the query returns 0.
2. The HPA holds for its 120 second stabilisation window, then halves the pods each minute.
3. KEDA has been counting its own `cooldownPeriod` since the trigger went inactive, also 120 seconds. When that's up it goes straight to 0, usually before the HPA has finished.
4. The router on the burst cluster starts answering 503, and the GSLB marks the member down after its failure count.
5. Cached DNS answers run out and everyone is back on the primary.

In my last drill the pods went from 4 to 2 at 167 seconds after the load dropped and were at 0 by 193. The load balancer had the site out about 11 seconds after requests started failing.

Between 3 and 5 some users can hit a 503, or a request that hangs. I counted 56 failures. [The load balancing doc](load-balancing.md#the-gap-when-the-last-pod-goes) covers how long, and what would fix it.

## When something breaks

Most of these fail quietly, so the last column matters as much as the first.

| What breaks | What you see | How you find out |
|---|---|---|
| Burst cluster can't reach Prometheus | No burst from idle, whatever `fallbackReplicas` says, because it acts through the HPA and that's off at zero pods. Mid-burst, the default of 0 takes the copy to zero after `cooldownPeriod`, and any other number holds it there | Probe CronJob fails and names the layer: DNS, connect, TLS or auth |
| Credential expires | Same as above | Probe fails on check 3 with the 401 or 403 |
| Primary's metrics stop arriving | Demand reads low, so the burst is too small or never starts. This is the nasty one, because everything looks green | Probe checks 5 and 6: both clusters reporting, newest sample under 2 minutes old |
| Burst cluster's metrics stop arriving | Fine at idle. Mid-burst its share of demand vanishes and it scales in too early | Same checks |
| Primary goes down | Its capacity drops out of the query, but not at once: Prometheus can keep using the last sample for up to 5 minutes. After that the burst copy sizes for all the demand, up to `max-replicas`. It only sees demand that actually reaches a router, so this ramps up as DNS moves people over | GSLB, and whatever pages you today |
| Only the app or the router fails on the primary | The replica count is still reported, so its full capacity is still subtracted and the burst copy runs short by that much | GSLB, and your app's own alerts |
| Burst cluster goes down | Member down, everyone on the primary, no burst available | GSLB, ACM shows the cluster as not Available |
| A cluster loses contact with the hub | Nothing, as long as the Placements tolerate `unreachable` and `unavailable`. Without that the cluster drops out of the decision and Argo CD deletes the app from it, primary included | ACM shows the cluster as Unknown |
| Hub goes down | Nothing at runtime. KEDA, the routers and the GSLB don't need it. You can't onboard or change anything | ACM and Argo CD alerts |
| GSLB checks misconfigured | The burst pods run and nobody uses them | Pods above zero with no requests on the burst Route |
