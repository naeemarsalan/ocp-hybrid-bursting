# Running it

What to set, how to keep it safe, and where to look when it stops.

## Settings

There are three places, and each has one owner.

**The scale set** is GitHub's chart, so its values are [GitHub's](https://docs.github.com/en/actions/tutorials/use-actions-runner-controller/deploy-runner-scale-sets). They sit under `valuesObject` in [the ApplicationSet](../apps/arc-runners-appset.yaml). The burst side takes the first, second and last of these from here, so both clusters always agree:

| Value | Level | What it does |
|---|---|---|
| `githubConfigUrl` | Required | The repo to serve |
| `runnerScaleSetName` | Required | What goes in `runs-on`. Burst runners register with the same name |
| `maxRunners` | Required | Most jobs at once on the primary. Reaching it is what "full" means |
| `githubConfigSecret` | Nice to have | Name of the Secret that holds the token, the same on both clusters |

**The burst for one scale set** is two annotations on the same ApplicationSet:

| Annotation | Default | Level | What it does |
|---|---|---|---|
| `bursting.platform.io/burst-runners` | 10 | Important | Runners kept going on the burst cluster while the primary is full |
| `bursting.platform.io/full-for` | 2m | Important | How long the primary must stay full before the burst starts |

**The platform's settings** are in [the `burst-settings` ConfigMap](../platform/hub/burst-settings.yaml) on the hub:

| Key | Level | What it does |
|---|---|---|
| `prometheusUrl` | Required | The Prometheus that holds the primary's ARC metrics |
| `prometheusAuthSecret` | Nice to have | A Secret on the burst cluster with `token` and `ca.crt`, if Prometheus needs them |
| `chartRepo`, `chartRevision`, `chartPath` | Required | Where the burst runner chart lives |

Change any of them, apply the file, and the policy updates the twin within a minute. A change doesn't stop jobs that are already running.

[The burst chart](../charts/burst-runners/values.yaml) has a few more values with sensible defaults, such as `resources`, `image`, `idleTimeoutSeconds` and `activeDeadlineSeconds`. Change them in the chart.

## How the label works

The label does nothing by itself. [An ACM policy](../platform/hub/policy-arc-twin.yaml) on the hub watches for it and writes the burst side for you, so the two sides can't drift apart.

Every 15 seconds the policy looks in `openshift-gitops` for ApplicationSets labelled `bursting.platform.io/arc=true`. For each one it writes a second ApplicationSet, the twin, named `<name>-burst`:

| The twin's | Comes from |
|---|---|
| Scale set name, GitHub URL and Secret name | The scale set's own `valuesObject` |
| Namespace and Argo CD project | The scale set's ApplicationSet |
| Burst size and full-for time | The two annotations, or 10 and 2m if they're missing |
| Chart location and Prometheus | The `burst-settings` ConfigMap |
| Clusters | The `burst-targets` Placement, so every cluster with the `target` role gets a copy |

Argo CD then deploys [the burst chart](../charts/burst-runners) from the twin, the same way it deploys anything else.

The policy enforces what it writes:

- **Change the scale set or the settings** and the twin follows within a minute.
- **Edit the twin by hand** and the policy puts it back. Change the source instead.
- **Remove the label** and the policy deletes the twin, and Argo CD removes the burst runners with it.
- **Delete the `burst-settings` ConfigMap** and the policy removes every twin within seconds, and the burst runners go with them. It still reports Compliant, because it has nothing left to check. Apply the ConfigMap again and the twins come back.
- **Label an ApplicationSet that isn't an ARC scale set** and the policy skips it.

The policy only runs on the hub. It reads and writes ApplicationSets there and never touches the primary or the burst cluster directly.

## How the burst decides

KEDA on the burst cluster asks Prometheus one question every 30 seconds: has every runner on the primary been busy for the whole of `full-for`?

```
min_over_time((max(gha_busy_runners) >= bool max(gha_max_runners))[2m:15s]) * burstRunners
```

The answer is either 0 or `burstRunners`. While it's `burstRunners`, KEDA keeps that many runners going on the burst cluster and replaces each one that finishes. When the primary has a free runner again, the answer drops to 0 and KEDA starts no more.

Two things follow from deciding this way, and you should know both before you size it.

**It can't count the queue.** ARC only reports the jobs it has accepted, and it accepts no more than `maxRunners`. Jobs beyond that wait in GitHub where no ARC metric shows them. So the burst starts a fixed number of runners, not one for each waiting job.

**Some burst runners get no job.** If 2 jobs are waiting and `burst-runners` is 10, 8 runners find nothing to do. Each one stops after `idleTimeoutSeconds`, 10 minutes by default. Until then it will take the next job that's queued, even if the primary has room by then.

A runner that stops this way stays listed under Settings, Actions, Runners for a while. GitHub [removes runners like these](https://docs.github.com/en/actions/how-tos/manage-runners/self-hosted-runners/remove-runners) by itself. In testing they were gone within 20 minutes.

## Sizing

**`maxRunners`** is what the primary's fixed compute can run all day. Multiply it by the runner's CPU and memory requests and make sure that much is free. If it isn't, runner pods sit in Pending, the primary never reports itself full, and nothing bursts.

**`burst-runners`** is how many runners start each time, as well as the limit. Set it near the overflow you normally see, not the worst case. A large number means many idle runners for a small queue.

**`full-for`** trades waiting against false starts. At 2 minutes, a short spike that the primary clears by itself never reaches the burst cluster. Jobs that do burst have waited that long, plus up to a minute for the metric to arrive and KEDA to ask.

**`idleTimeoutSeconds`** is how long an unused burst runner stays. Shorter costs less and gives jobs back to the primary sooner. Keep it well above the time a runner takes to start, or runners stop before a job can reach them.

KEDA only creates pods, so if the burst cluster has no room it needs node autoscaling, and a new node takes minutes.

## Security

A workflow runs whatever code is in the repo, on your cluster. The burst runner pod is built with that in mind:

- **Jobs can't read the GitHub credential.** On the burst cluster only the init container mounts it, and swaps it for a config that registers one runner for one job. On the primary, ARC holds it and runners never do.
- **No cluster access.** The pod has no Kubernetes token.
- **No root.** It runs as user 1001 under the built-in `nonroot-v2` SCC, with every capability dropped.
- **One job per pod**, so nothing is left behind for the next job.

What it doesn't do is limit the network. A job can reach whatever the pod network can reach, so add a NetworkPolicy or an EgressFirewall if that includes anything sensitive.

### Public repos

On a public repo anyone can open a pull request with a workflow in it. GitHub's default only asks for approval the first time someone contributes. Under Settings, Actions, General, choose **Require approval for all external contributors**, and read the workflow changes before you approve. [GitHub's advice](https://docs.github.com/en/actions/reference/security/secure-use#hardening-for-self-hosted-runners) is that self-hosted runners should almost never be used for public repos, so use a private one if you can.

### The token

The Administration permission lets it change the repo's settings, so treat it like an admin password. Give it an expiry date, limit it to the one repo, and keep it in your secret manager. The External Secrets Operator can put it on both clusters.

To replace it, wait until no jobs are running, then update the Secret on both clusters:

```bash
for c in $PRIMARY $BURST; do
  oc --context $c -n $NS create secret generic github-runner --from-file=github_token=./token \
    --dry-run=client -o yaml | oc --context $c apply -f -
done
```

Burst runners read it when they start, so they pick it up by themselves.

A GitHub App is the better choice for a team. It has its own API limit and doesn't belong to one person. ARC supports it, but the burst chart doesn't yet: the init container would have to sign a request first.

## The image

Both clusters pull the runner image from `ghcr.io`, and it's about 1.3 GB. The first pull on a node took 20 to 40 seconds. Mirror it to your own registry if your clusters can't reach `ghcr.io`.

### Keeping the image current

GitHub stops sending jobs to runners that are too far behind, and [gives you 63 days](https://docs.github.com/en/actions/reference/runners/self-hosted-runners#runner-software-updates-on-self-hosted-runners) after a new version. Move the image to the latest [release](https://github.com/actions/runner/releases) every month and you won't get near it. It's set in two places, the scale set's `template` and the burst chart's `image`, and they should match.

### Adding tools to the image

Jobs can't install system packages, so build them in:

```dockerfile
FROM ghcr.io/actions/actions-runner:2.339.0
USER root
RUN apt-get update && apt-get install -y --no-install-recommends build-essential && rm -rf /var/lib/apt/lists/*
USER runner
```

Push it to a registry both clusters can pull from, and set it in both places.

## When something is wrong

Work from GitHub inwards: is the job queued, is the primary full, does Prometheus say so, did KEDA start a pod, did it register.

```bash
oc --context $PRIMARY -n $NS get autoscalingrunnerset,pods
oc --context $PRIMARY -n arc-systems logs -l app.kubernetes.io/component=runner-scale-set-listener
oc --context $BURST -n $NS get scaledjob,jobs,pods
oc --context $BURST -n $NS describe scaledjob burst-runners        # KEDA's view, with events
oc --context $BURST -n $NS logs <pod> -c register                  # did it register
oc --context $BURST -n $NS logs <pod> -c runner                    # what the runner did
```

| What you see | Cause | Fix |
|---|---|---|
| Job queued, no pods on the primary | `runs-on` doesn't match `runnerScaleSetName`, or the listener is down | Make them the same. Check the listener pod in `arc-systems` |
| Runner pods on the primary rejected, mentions SCC | The `nonroot-v2` binding is missing | Apply [platform/arc/access.yaml](../platform/arc/access.yaml) |
| Runner pods on the primary Pending | `maxRunners` is more than the cluster can hold | Lower it. The burst doesn't start while they're Pending |
| The primary is full and nothing bursts, no twin | The label, the policy or its settings | Check the label, that the `burst-arc-twin` policy is Compliant, and that the `burst-settings` ConfigMap exists. The policy stays Compliant without it |
| The primary is full and nothing bursts, twin is there | The metrics aren't in Prometheus | Run [the check in step 4](deploy.md#4-get-the-arc-metrics-into-prometheus) |
| ScaledJob not Ready | KEDA can't reach or query Prometheus | Check `prometheusUrl` and `prometheusAuthSecret`, from the burst cluster |
| `register` says `Bad credentials` | Token wrong, expired or revoked | [Replace it](#the-token) |
| `register` gets a 403 or 404 | Token doesn't cover the repo, or is missing Administration | Fix the token's permissions |
| Burst runners say `no job in 600s, stopping` | More runners than waiting jobs | Normal. Lower `burst-runners` if it happens a lot |
| A build is killed part way | It went over the memory limit or `activeDeadlineSeconds` | Raise it |

## If a cluster goes down

Jobs wait in GitHub, so nothing queued is lost. Jobs that were running on the lost cluster have to be rerun.

**Burst cluster down:** the primary carries on, and the extra jobs wait.

**Primary down:** nothing bursts. With no listener there are no metrics, and no metrics reads as "not full". This is the price of deciding from the primary's metrics alone. To run jobs on the burst cluster meanwhile, point a second ARC scale set at it, or change the query in the burst chart to treat missing metrics as full.

**Prometheus down:** the primary carries on, and nothing new bursts until it's back.

**Hub down:** nothing happens to running or new jobs. You can't change settings until it's back.

**GitHub unreachable:** no new runners on either cluster until it's back.

## Turning it off

```bash
# stop bursting, keep the scale set
oc --context $HUB -n openshift-gitops label applicationset arc-runners bursting.platform.io/arc-

# remove the scale set as well
oc --context $HUB -n openshift-gitops delete applicationset arc-runners
```

Take the label off when no burst runners are busy, because removing the ScaledJob also removes the builds it started. The namespaces and the credential Secret stay, because you made them by hand. Delete those, then revoke the token in GitHub.
