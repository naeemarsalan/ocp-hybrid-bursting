# Running it

What to set, how to keep it safe, and where to look when it stops.

## Settings

There are three places, and each has one owner.

**The scale set** is GitHub's chart, so its values are [GitHub's](https://docs.github.com/en/actions/tutorials/use-actions-runner-controller/deploy-runner-scale-sets). They sit under `valuesObject` in [the ApplicationSet](../apps/arc-runners-appset.yaml). The burst side gets a copy of all of them, runner template included, so both clusters always agree:

| Value | Level | What it does |
|---|---|---|
| `githubConfigUrl` | Required | The repo to serve |
| `runnerScaleSetName` | Required | What goes in `runs-on`. The burst scale set carries it as a label, so the same `runs-on` reaches it |
| `maxRunners` | Required | Most jobs at once on the primary. Reaching it is what "full" means |
| `githubConfigSecret` | Nice to have | Name of the Secret that holds the token, the same on both clusters |

**The burst for one scale set** is two annotations on the same ApplicationSet:

| Annotation | Default | Level | What it does |
|---|---|---|---|
| `bursting.platform.io/burst-runners` | 10 | Important | Most jobs at once on the burst cluster while the primary is full |
| `bursting.platform.io/full-for` | 2m | Important | How long the primary must stay full before the burst starts |

**The platform's settings** are in [the `burst-settings` ConfigMap](../platform/hub/burst-settings.yaml) on the hub:

| Key | Level | What it does |
|---|---|---|
| `prometheusUrl` | Required | The Prometheus that holds the primary's ARC metrics |
| `prometheusAuthSecret` | Nice to have | A Secret on the burst cluster with `token` and `ca.crt`, if Prometheus needs them |
| `chartRepo`, `chartRevision`, `chartPath` | Required | Where the gate chart lives |

Change any of them, apply the file, and the policy updates the twin within a minute. A change doesn't stop jobs that are already running.

[The gate chart](../charts/burst-gate/values.yaml) has two more values with sensible defaults, `closeAfterSeconds` and `pollingInterval`. Change them in the chart.

## How the label works

The label does nothing by itself. Two ACM policies do the work, so the two sides can't drift apart.

### The twin policy, on the hub

Every 15 seconds [this policy](../platform/hub/policy-arc-twin.yaml) looks in `openshift-gitops` for ApplicationSets labelled `bursting.platform.io/arc=true`. For each one it writes a second ApplicationSet, the twin, named `<name>-burst`. The twin installs two things on every cluster with the `target` role.

**The same scale set, closed.** It's GitHub's chart again, at the same version, with a copy of the primary's values. Only four things differ:

| Value | On the burst cluster | Why |
|---|---|---|
| `runnerScaleSetName` | `<scale set>-<cluster>` | GitHub wants each scale set's name to be unique |
| `scaleSetLabels` | The primary's, plus the primary's scale set name | So the same `runs-on` reaches both |
| `maxRunners` | 0 | Closed until the gate opens it |
| `minRunners` | 0 | Nothing idles on the burst cluster |

**The gate.** [This chart](../charts/burst-gate) holds a Deployment with one do-nothing pod, a KEDA ScaledObject that scales it between 0 and 1, and the SCC binding the runner pods need. The burst size and the full-for time come from the two annotations, or 10 and 2m if they're missing. The chart location and Prometheus come from the `burst-settings` ConfigMap.

The policy enforces what it writes:

- **Change the scale set or the settings** and the twin follows within a minute.
- **Edit the twin by hand** and the policy puts it back. Change the source instead.
- **Remove the label** and the policy deletes the twin, and Argo CD removes the burst scale set and its gate.
- **Delete the `burst-settings` ConfigMap** and the policy removes every twin within seconds. It still reports Compliant, because it has nothing left to check. Apply the ConfigMap again and the twins come back.
- **Label an ApplicationSet that isn't an ARC scale set** and the policy skips it.

### The gate policy, on the burst cluster

ARC's scale set has nothing KEDA can scale, so KEDA scales the gate Deployment and [this policy](../platform/hub/policy-arc-gate.yaml) carries the answer across. Every 10 seconds it reads each gate's replica count and sets `maxRunners` on the scale set the gate names:

| Gate replicas | `maxRunners` on the burst scale set |
|---|---|
| 0 | 0 |
| 1 | The burst size |

Argo CD is told to leave those two fields alone, so it doesn't undo them.

## How the burst decides

KEDA on the burst cluster asks Prometheus one question every 30 seconds: has every runner on the primary been busy for the whole of `full-for`?

```
min_over_time((max(gha_busy_runners) >= bool max(gha_max_runners))[2m:15s])
```

The answer is 1 or 0. At 1, KEDA sets the gate to 1 replica and the gate policy raises the burst scale set's `maxRunners`. From there it's ARC as usual: the listener on the burst cluster accepts waiting jobs up to that limit and starts one runner for each. No runner starts without a job.

**Opening is slow on purpose, closing is slower.** The gate opens after `full-for`. It closes `closeAfterSeconds` after the answer was last 1, 5 minutes by default. The primary looks free for up to a minute every time a batch of jobs ends and the next starts, and after each of those the answer stays 0 for the whole of `full-for`. At 3 minutes the gate closed and reopened in the middle of a 20-job run. At 5 it stayed open to the end. Keep `closeAfterSeconds` at least two minutes longer than `full-for`.

**While the gate is open, GitHub chooses.** It gives a waiting job to whichever scale set accepts it first, and there's no setting for that. With the primary full that's the burst cluster. In the minutes before the gate closes, a new job can land on either.

**Closing doesn't stop jobs.** A job that's running on the burst cluster when the gate closes carries on to the end. The scale set just accepts no more.

## Sizing

**`maxRunners`** is what the primary's fixed compute can run all day. Multiply it by the runner's CPU and memory requests and make sure that much is free. If it isn't, runner pods sit in Pending, the primary never reports itself full, and nothing bursts.

**`burst-runners`** is a limit, not a batch. The burst cluster starts one runner per waiting job and stops there, so set it to the most the burst cluster should ever run.

**`full-for`** trades waiting against false starts. At 2 minutes, a short spike that the primary clears by itself never reaches the burst cluster. Jobs that do burst have waited that long, plus up to a minute for the metric to arrive, KEDA to ask and the policy to act.

**`closeAfterSeconds`** is how long the burst cluster keeps taking jobs after the primary stops being full. Shorter gives work back to the primary sooner. Too short and the gate closes between jobs.

ARC only creates pods, so if the burst cluster has no room it needs node autoscaling, and a new node takes minutes.

## Security

A workflow runs whatever code is in the repo, on your cluster. ARC's runner pods are built with that in mind, and they're the same on both clusters:

- **Jobs can't read the GitHub credential.** ARC holds it and hands each runner a config that registers one runner for one job. Runner pods never mount the Secret.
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

A GitHub App is the better choice for a team. It has its own API limit and doesn't belong to one person. ARC supports it on both clusters, since the burst side is ARC too: put the App's details in the Secret in place of the token, as [GitHub describes](https://docs.github.com/en/actions/tutorials/use-actions-runner-controller/authenticate-to-the-api).

## The image

Both clusters pull the runner image from `ghcr.io`, and it's about 1.3 GB. The first pull on a node took 20 to 40 seconds. Mirror it to your own registry if your clusters can't reach `ghcr.io`.

### Keeping the image current

GitHub stops sending jobs to runners that are too far behind, and [gives you 63 days](https://docs.github.com/en/actions/reference/runners/self-hosted-runners#runner-software-updates-on-self-hosted-runners) after a new version. Move the image to the latest [release](https://github.com/actions/runner/releases) every month and you won't get near it. It's set in one place, the scale set's `template`, and the burst cluster gets the same one.

### Adding tools to the image

Jobs can't install system packages, so build them in:

```dockerfile
FROM ghcr.io/actions/actions-runner:2.339.0
USER root
RUN apt-get update && apt-get install -y --no-install-recommends build-essential && rm -rf /var/lib/apt/lists/*
USER runner
```

Push it to a registry both clusters can pull from, and set it in the scale set's `template`.

## When something is wrong

Work from GitHub inwards: is the job queued, is the primary full, does Prometheus say so, did the gate open, did `maxRunners` go up, did ARC start a pod.

```bash
oc --context $PRIMARY -n $NS get autoscalingrunnerset,pods
oc --context $PRIMARY -n arc-systems logs -l app.kubernetes.io/component=runner-scale-set-listener
oc --context $BURST -n $NS get scaledobject,deployment,autoscalingrunnerset,pods
oc --context $BURST -n $NS describe scaledobject burst-gate         # KEDA's view, with events
oc --context $HUB -n openshift-gitops get policy burst-arc-twin burst-arc-gate
oc --context $BURST -n arc-systems logs -l app.kubernetes.io/component=runner-scale-set-listener
```

| What you see | Cause | Fix |
|---|---|---|
| Job queued, no pods on the primary | `runs-on` doesn't match `runnerScaleSetName`, or the listener is down | Make them the same. Check the listener pod in `arc-systems` |
| Runner pods on the primary rejected, mentions SCC | The `nonroot-v2` binding is missing | Apply [platform/arc/access.yaml](../platform/arc/access.yaml) |
| Runner pods on the primary Pending | `maxRunners` is more than the cluster can hold | Lower it. The burst doesn't start while they're Pending |
| The primary is full and nothing bursts, no twin | The label, the policy or its settings | Check the label, that the `burst-arc-twin` policy is Compliant, and that the `burst-settings` ConfigMap exists. The policy stays Compliant without it |
| Twin is there, gate stays at 0 | The metrics aren't in Prometheus | Run [the check in step 4](deploy.md#4-get-the-arc-metrics-into-prometheus) |
| ScaledObject not Ready | KEDA can't reach or query Prometheus | Check `prometheusUrl` and `prometheusAuthSecret`, from the burst cluster |
| Gate is at 1, `maxRunners` on the burst cluster stays 0 | The gate policy isn't running there | Check `burst-arc-gate` is Compliant for the burst cluster, and that the cluster has the policy add-ons |
| `maxRunners` is up, no pods on the burst cluster | The burst listener is down or can't log in | Check the listener pod and its log in `arc-systems` on the burst cluster. `Bad credentials` means [the token](#the-token) |
| No scale set on the burst cluster, twin not Synced | ARC isn't installed there | [Step 3](deploy.md#3-install-arc-on-both-clusters) |
| A build is killed part way | It went over the pod's memory limit | Raise it in the scale set's `template` |

## If a cluster goes down

Jobs wait in GitHub, so nothing queued is lost. Jobs that were running on the lost cluster have to be rerun.

**Burst cluster down:** the primary carries on, and the extra jobs wait.

**Primary down:** nothing bursts. With no listener there are no metrics, and no metrics reads as "not full". This is the price of deciding from the primary's metrics alone. To run jobs on the burst cluster meanwhile, set `maxRunners` on its scale set by hand after pausing the gate policy, or change the query in the gate chart to treat missing metrics as full.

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

Take the label off when no burst runners are busy, because removing the burst scale set also removes the runners it started. The namespaces and the credential Secret stay, because you made them by hand. Delete those, then revoke the token in GitHub.
