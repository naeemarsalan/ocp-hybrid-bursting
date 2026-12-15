# The reference build

This is the architecture stood up between two self-managed clusters, with HAProxy as the load balancer and a plain Prometheus VM as the external one. Results first, then how it's built, how to rebuild it, and how to take it down.

## Results

Three drills, two on 2026-12-14 and one on 2026-12-15. The app has `rps-per-pod` 10, the primary is fixed at 2 replicas, so 20 requests/s of capacity, `max-replicas` is 6 and the HAProxy weights are 1:1.

The third drill is the one to trust. It's the first with both the corrected query and traffic still running through the scale-down. It ran 10 requests/s for 150 seconds, 60 for 420 and 10 for 540. The raw logs are in [docs/diagrams/drill](diagrams/drill), and the chart in the [README](../README.md#what-a-burst-looks-like-on-a-real-cluster) is drawn from them. Pods and load balancer state were polled about every 9 seconds, so those times can be late by that much.

| # | Test, from [poc-plan.md](poc-plan.md) | Drills 1 and 2 | Drill 3 |
|---|---|---|---|
| 1 | Label the ApplicationSet | Pass. Twin created, burst copy synced, probe passed, 49 s end to end | Not repeated |
| 3 | Idle | Pass. Burst copy at 0, burst site DOWN, everything on the primary | Same |
| 4 | 10 rps, below capacity | Pass. 3.5 min at 0 pods, 2,101 of 2,101 requests served by the primary | Pass. 150 s at 0 pods, all on the primary |
| 5 | Step to 60 rps | Pass. Overflow visible in 36 s, first pods ready in 57 s, burst site taking traffic in about 80 s | Pass. Overflow visible in 21 s, first pod ready in 29 s, burst site taking traffic in about 36 s, 4 pods in 98 s |
| 6 | Hold 60 rps | Pass. Pod count constant for 8 minutes, traffic 50/50 as weighted | Pass. 4 pods from 98 s until the load dropped, over 5 minutes, traffic 50/50 |
| 7 | Drop the load | Load stopped completely. Query at 0 after 75 s, pods at 0 after about 3 min, burst site DOWN 20 s later | Dropped to 10 rps. Query at 0 after 100 s, 2 pods at 167 s, 0 by 193 s, burst site seen DOWN at 210 s |
| 9 | Remove the label | Pass. Twin pruned in 7 s, and the Deployment, ScaledObject, probe and Route went with it. The empty namespace stays | Not repeated |
| - | Client errors | 0, but see below | 56 of 32,101 requests, all as the last pods went |

**The zero in the first two drills doesn't mean much.** I stopped the load completely at the end of both, so there were no requests left to fail when the burst copy went away. It does say that scaling up and holding steady were clean, and the third drill agrees: no errors until the pods went. Then 31 requests got a 503 and 25 timed out, over about 11 seconds. [load-balancing.md](load-balancing.md#the-gap-when-the-last-pod-goes) goes through it.

Test 10, a second app, passed on 2026-12-15 with no platform change. It took 46 seconds from label to probe passed, ran 4 pods at 60 requests/s and went back to 0, while `burst-demo` stayed at zero throughout. All the load went to the primary in that run. Two tests from the plan are still to run: 2, the broken credential, and 8, stopping one cluster's metrics.

The drills and the build found three bugs, all fixed:

- **Demand was counted twice.** In the first drill the burst copy ran 6 pods where 4 were needed. The primary has two Prometheus replicas, each remote-writing the same series, so its demand and capacity were both doubled. The query now collapses the replicas first, see [scaling-signal.md](scaling-signal.md#every-series-arrives-twice). The second and third drills both settled at an overflow of 40.4 and 4 pods.
- **The probe stalled on step 7.** The script used a Python 3.7 feature and the image has 3.6. The sync stayed in progress and never completed, which is what should happen when a probe doesn't pass.
- **Changes to a labelled app piled up.** The policy used `musthave`, which merges lists. Changing an annotation or the source of an app that already had the label added a second copy of it to the twin and left the old one in place. The policy now uses `mustonlyhave`, which replaces the spec. Changing `rps-per-pod` and turning the probe off both update the twin correctly.

Bursting is still enabled for `burst-demo`, at zero pods on `asaran`.

## When the burst cluster dropped off the hub

On 2026-12-15 at 12:29 UTC, Argo CD deleted the burst Application and everything it had put on `asaran`. Nobody had touched it. `asaran` is a single node, and ACM marked it unavailable because its API server wasn't answering. The Placement dropped it in the same second, and 8 seconds later the Application was deleted. The outage itself lasted 66 seconds. `asaran` dropped out twice more in the next few minutes, and the app was back at 12:35 with a passing probe.

It was idle, so nothing was lost. During a burst it would have taken every burst pod with it, and the `burst-primary` Placement had the same hole, so a production copy could have gone the same way. The Placements now tolerate `unreachable` and `unavailable`. I applied that after the incident and `asaran` hasn't dropped out since, so I've seen the problem for real but not yet the fix.

## Mapping

The other docs use general names. This is what each one was in this build.

| In the architecture | In this build |
|---|---|
| ACM hub | `virt` (ACM 2.15, OpenShift GitOps) |
| Primary cluster | `virt` as `local-cluster`, label `bursting.platform.io/role=primary` |
| Burst cluster | `asaran` (SNO, OCP 4.20), label `bursting.platform.io/role=target` |
| External Prometheus | `http://172.16.2.252:9090` (remote-write receiver, no auth, no TLS) |
| GSLB | HAProxy, a separate instance on `172.16.1.6`, VIP `172.16.1.154` |
| Global hostname | `burst-demo.172.16.1.154.nip.io` |
| App | `charts/demo-app`, namespace `burst-demo` |

## What is deployed where

Use this to find things, or to check that nothing is left after a teardown.

```
virt (hub + primary)
  openshift-gitops/
    Placement        burst-primary, burst-targets, burst-clusters, burst-hub
    GitOpsCluster    burst-gitops            registers asaran in Argo CD
    Secret           burst-primary-in-cluster  names Argo's in-cluster "local-cluster"
    Secret           repo-ocp-hybrid-bursting  read-only deploy key for this repo
    Policy           burst-twin-generator    label -> twin ApplicationSet
    ApplicationSet   burst-demo              the app team's object
    ApplicationSet   burst-demo-burst        generated by the policy
  burst-demo/        the app, 2 replicas
  openshift-monitoring/cluster-monitoring-config   remoteWrite added

asaran (burst)
  openshift-keda/    Custom Metrics Autoscaler 2.20 + KedaController
  burst-demo/        the app at 0 replicas, ScaledObject, probe Job + CronJob
  openshift-monitoring/cluster-monitoring-config   remoteWrite added

172.16.1.6 (LB host)
  /etc/haproxy-burst/haproxy-burst.cfg, haproxy-burst.service
  IP 172.16.1.154 added to ens3 (NetworkManager, persistent)
```

## Rebuild from scratch

This is the short version for this build. [docs/deploy.md](deploy.md) has the full guide.

```bash
HUB=<virt context>; BURST=<asaran kubeconfig>

# clusters
oc --context $HUB label managedcluster local-cluster bursting.platform.io/role=primary
oc --context $HUB label managedcluster asaran        bursting.platform.io/role=target
oc --context $HUB apply -f platform/hub/placements.yaml
oc --context $HUB apply -f platform/hub/in-cluster-primary.yaml
oc --kubeconfig $BURST apply -f platform/burst-cluster/keda.yaml
oc --kubeconfig $BURST apply -f platform/burst-cluster/kedacontroller.yaml   # after the CSV succeeds

# metrics: merge platform/monitoring/remote-write.yaml into each cluster's
# cluster-monitoring-config under prometheusK8s, with its own cluster name

# load balancer: copy platform/haproxy/* to the LB host, add the VIP, enable the unit

# app + platform policy
oc --context $HUB apply -f apps/burst-demo-appset.yaml
oc --context $HUB apply -f platform/hub/policy-burst-twin.yaml

# the switch
oc --context $HUB -n openshift-gitops label applicationset burst-demo bursting.platform.io/enabled=true
```

Argo CD needs a repository secret for this private repo (deploy key).

## What to change for production

This build proves the design with the fewest parts. These are the shortcuts it takes.

| Topic | This build | Production |
|---|---|---|
| Hub and primary | Same cluster. Argo CD's in-cluster connection is named `local-cluster`. | Separate clusters; no special secret. |
| ManagedClusterSet | Clusters stay in their existing sets. | Dedicated `burst` set. |
| Prometheus auth | None. Probe steps 2 and 3 only prove reachability. | Token + CA. `burst-kit` takes `prometheus.authSecret`, but the policy has to pass it and something has to create the Secret. |
| Load balancer | L7 HAProxy, equal weights, HTTP frontend. | Your GSLB, weighted by capacity. See [load-balancing.md](load-balancing.md). |
| TLS to routers | `verify none`. | Verified, cert for the global hostname. |
| Burst cluster | Single node, can't add workers. | Node autoscaling. See [platforms.md](platforms.md). |
| KEDA install | Applied by hand. | ACM policy on clusters with `role=target`. |

## Things learned building it

- **Forcing zero replicas needs no chart change.** The twin deploys the chart
  untouched. KEDA scales the Deployment to zero on its first poll, and
  `ignoreDifferences` on `/spec/replicas` with `RespectIgnoreDifferences`
  stops Argo CD putting it back.
- **Apps that ship their own HPA** would get two autoscalers on the burst
  copy. Such a chart needs a switch to turn its HPA off there. The demo app
  has none, and primary capacity is read from `kube_deployment_spec_replicas`.
- **Burst cluster needs the ACM application-manager and policy add-ons.**
  `hammer2` lacked them and could not be used as-is.
- **Registering the hub in Argo CD by its external URL** made Argo CD cache
  its own (large) cluster twice and fail. Use the in-cluster connection.
- **The probe image has Python 3.6.** The script stays within it.
- **Router metric labels** are `exported_namespace` and `route`, as assumed.
- **ACM Observability did not revert** the remoteWrite addition to
  `cluster-monitoring-config` during the test.

## Tear down

Remove the label first, so Argo CD cleans up the burst cluster while it's still connected to it.

```bash
oc --context $HUB -n openshift-gitops label applicationset burst-demo bursting.platform.io/enabled-
oc --context $HUB delete -f platform/hub/policy-burst-twin.yaml -f apps/burst-demo-appset.yaml
oc --context $HUB delete -f platform/hub/placements.yaml -f platform/hub/in-cluster-primary.yaml
oc --context $HUB -n openshift-gitops delete secret repo-ocp-hybrid-bursting
oc --context $HUB label managedcluster local-cluster asaran bursting.platform.io/role-
oc --kubeconfig $BURST delete -f platform/burst-cluster/kedacontroller.yaml -f platform/burst-cluster/keda.yaml
# remove the remoteWrite entry from both cluster-monitoring-config ConfigMaps
# LB host: systemctl disable --now haproxy-burst; remove /etc/haproxy-burst,
#          the unit, and 172.16.1.154 from "Wired connection 1"
```

