# Proving it on your own clusters

Two parts. The first proves the bursting loop and needs two clusters, a Prometheus and any load balancer that can weight two backends and health check them. The second needs your actual GSLB and is mostly about DNS.

## Part 1: the loop

You need an ACM hub with OpenShift GitOps, a primary, a burst cluster, and somewhere to generate load from. [docs/lab.md](lab.md) has the build.

| # | Do this | It passes when |
|---|---|---|
| 1 | Label the ApplicationSet | The twin appears, syncs, and the probe passes. Nobody touches anything else |
| 2 | Break the Prometheus token and resync | The probe fails on check 3 and the sync operation fails with it |
| 3 | Leave it idle | Burst copy at 0, burst site out of rotation |
| 4 | Load below the primary's capacity | Still 0 |
| 5 | Load above it | `overflow / rps-per-pod` pods, rounded up, and the burst site in rotation |
| 6 | Hold that load for 10 minutes | The pod count doesn't move |
| 7 | Drop back below capacity, and keep some load running | Back to 0, site out of rotation. Count the errors |
| 8 | Stop one cluster's metrics reaching Prometheus | The probe CronJob fails and names the missing cluster |
| 9 | Remove the label | Everything on the burst cluster is pruned |
| 10 | Label a second app | Same as 1, with no platform change |

If you only run two of these, run 6 and 7. Test 6 is the whole design: traffic has moved, and the signal hasn't. For test 7, don't stop the load completely. I did that in my first two drills and reported zero errors, which was true and meant nothing, because there were no requests left to fail.

`scripts/loadgen.py` takes the phases on the command line:

```bash
# 10 rps for 150 s, 60 rps for 7 min, back to 10 rps for 9 min
python3 scripts/loadgen.py http://<vip>/ app.example.com 10:150 60:420 10:540
```

It counts requests per site by reading `cluster=<name>` out of the response body, which is what the demo app returns. Anything else is counted as an error, so for your own app change that line or use your usual load tool.

## Part 2: your GSLB

Part 1 proves the scaling. This part proves that users follow it, which depends on DNS caching and your health checker.

| # | Do this | It passes when |
|---|---|---|
| A | Point the health check at the primary | Green, through the router, with `Host` and SNI set to the global name |
| B | Burst copy at 0 | Burst member down, and only the primary in the answers |
| C | Scale the burst copy to 1 by hand | Member up. Write down how long it took |
| D | 1,000 lookups straight at the GSLB's name servers, no resolver in between | Close to your weights |
| E | Take the primary's check down with the burst copy at 0 | You know whether it fails open, and you're happy with the answer |
| F | Repeat test 7 from part 1 through the real DNS name | Errors stay inside interval x failures + TTL |
| G | Create the GSLB service for a second app from your automation | Nobody opens the GSLB's UI |

For C, pause KEDA first or it'll scale your pod away again. Removing the annotation afterwards hands control back:

```bash
oc -n <app-ns> annotate scaledobject <target>-burst autoscaling.keda.sh/paused-replicas="1"
oc -n <app-ns> annotate scaledobject <target>-burst autoscaling.keda.sh/paused-replicas-
```

## Part 3: if the burst cluster is hosted

- Confirm which metric your Prometheus has from it before anything else. See [docs/platforms.md](platforms.md).
- Run test 5 with the burst cluster at its minimum node count, so you measure a burst that has to add a worker. That's the number people will ask you for.
