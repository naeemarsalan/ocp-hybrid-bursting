# Proving it's wired up

Argo CD saying Synced means the YAML landed. It doesn't mean KEDA on the burst cluster can resolve your Prometheus, get through the firewall, trust the certificate, use the token, and get a sensible number back. If any of those is broken the burst cluster looks perfectly healthy and does nothing, and you find out on the day you needed it.

So `burst-kit` ships a probe. It runs on the burst cluster, in the app's namespace, and walks the path KEDA uses.

It's optional. Nothing in the bursting path depends on it, and it's on by default because it's cheap. To turn it off for one app, annotate its ApplicationSet:

```bash
oc -n openshift-gitops annotate applicationset app-x bursting.platform.io/probe=false
```

If the probe had already run, its last finished Job stays behind. It does nothing, and you can delete it.

To turn it off for every app, set `probe.enabled: false` in [charts/burst-kit/values.yaml](../charts/burst-kit/values.yaml) and take the `probe.enabled` line out of [the policy](../platform/hub/policy-burst-twin.yaml). Without the probe, check the wiring by hand with steps 3, 4 and 9 of [the deployment guide](deploy.md).

## When it runs

Once after every deployment, then on a schedule, because wiring that worked last month can break without anyone touching the app.

| | Trigger | If it fails |
|---|---|---|
| Job | Argo CD PostSync hook, so every sync of the twin | The sync operation fails on the hub. The Application can still say Healthy, because Argo CD leaves hooks out of health |
| CronJob | Every 10 minutes | `kube_cronjob_status_last_successful_time` stops moving, and you alert on that |

The Job tells you it was deployed properly. The CronJob tells you it still works after someone rotated a token or tidied up a firewall rule.

Neither one blocks bursting. The ScaledObject is live as soon as it syncs, so a failed probe is a warning and not a lock. Argo CD retries a failed sync a few times and then waits for a new revision or a manual sync. This is how you read the result from the hub:

```bash
oc -n openshift-gitops get applications.argoproj.io \
  -o custom-columns=NAME:.metadata.name,SYNC_RESULT:.status.operationState.phase,MESSAGE:.status.operationState.message
```

For the alert, use the age of the last good run and not a count of failures. The metric reaches you over the same path the probe is testing, so if that path is down the failure never arrives, only silence. Failed Jobs are also kept around, which would leave a failure count firing after the problem is fixed.

```promql
time() - max without (prometheus_replica) (kube_cronjob_status_last_successful_time{cronjob="app-x-burst-probe"}) > 1800
or absent(kube_cronjob_status_last_successful_time{cronjob="app-x-burst-probe"})
```

In the reference build this returns nothing while the probe is passing, and `absent()` returns 1 for a name that doesn't exist. Turning it into an alerting rule is left to you.

## What it checks

It stops at the first failure, so the last line of the log names the broken layer. Checks 4 to 7 retry for up to 4 minutes, because metrics and controllers take a moment to settle after a sync.

| # | Check | What it proves |
|---|---|---|
| 1 | Resolve the Prometheus hostname | DNS from the burst cluster |
| 2 | Connect, and verify TLS if it's HTTPS | Routing, firewall, CA bundle |
| 3 | Run a trivial query with the mounted token | The credential. Reports a 401 or 403 as a rejected credential and not a network problem |
| 4 | Run the app's real burst query, expect one value | The query is valid for this app's names |
| 5 | Count clusters reporting demand | Prometheus has metrics from this cluster and at least one other |
| 6 | Age of the newest sample from each | It's live, not an hour old |
| 7 | ScaledObject is Ready and not in Fallback | KEDA accepted it, and it isn't running on fallback. It doesn't prove KEDA's own queries work, see below |
| 8 | Ask the local router for the Route's `/healthz`, over HTTPS with SNI | 200 with pods or 503 without, the same question the GSLB asks. It doesn't verify the certificate, and a 503 at idle looks the same as a wrong hostname |

A good run:

```
PASS  1  DNS 172.16.2.252 -> 172.16.2.252
PASS  2  TCP 172.16.2.252:9090 (plain HTTP, no TLS to verify)
PASS  3  query API answers (no credential configured)
PASS  4  burst query returns one sample, value 0.00
PASS  5  clusters reporting: ['asaran', 'local-cluster'] (this cluster + primary present)
PASS  6  sample age asaran=32s, local-cluster=6s
PASS  7  ScaledObject burst-demo-burst Ready=True Fallback=False ScaledObject is defined correctly and is ready for scaling
PASS  8  Route burst-demo.172.16.1.154.nip.io answers 503 (zero burst pods; load balancer keeps this site out)
ALL CHECKS PASSED
```

The Prometheus in this run is an IP address with no TLS and no login, so 1 to 3 pass without proving much. Against one with a hostname, a certificate and a token, they do the work.

The query in check 4 comes from the same Helm helper as the ScaledObject's trigger. The probe can't pass on a query that KEDA isn't running.

## Running it by hand

Useful straight after a firewall or token change, when you don't want to wait for the schedule.

```bash
oc -n <app-ns> create job probe-now --from=cronjob/<target>-burst-probe
oc -n <app-ns> logs -f job/probe-now
```

## What it doesn't prove

**That KEDA's own namespace has the same access.** The probe runs in the app's namespace and the KEDA operator runs in `openshift-keda`. If you filter egress per namespace, those are different paths. Check 7 doesn't catch it at idle: with a fallback configured, KEDA keeps the ScaledObject Ready when its trigger errors, and it doesn't evaluate fallback at zero pods. Look in the KEDA operator's log, or run the load drill.

**That the GSLB can see the site.** Check 8 asks the router from inside the cluster. Whether your health checker can reach it from outside is a test on the GSLB.

**That a burst works.** That takes load. The drill in [docs/poc-plan.md](poc-plan.md) is worth running whenever something in the path changes.
