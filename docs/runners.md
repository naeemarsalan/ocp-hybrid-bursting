# Bursting GitHub Actions runners

The same label that bursts a web app can burst a pool of self-hosted GitHub Actions runners. The pool lives on the primary cluster. When more jobs are waiting than it can take, the extra ones run on the burst cluster, and that copy goes back to zero when the queue is empty.

This page covers how it works, how to deploy it and what a burst looks like.

## What it looks like

There's no GSLB in this one. Runners connect out to GitHub and ask for work, so a burst runner gets jobs as soon as it registers.

![Top row, turning it on: a labelled ApplicationSet, the ACM policy, the Placement, Argo CD and a smoke workflow. Bottom row, a burst: developers, the GitHub Actions queue, KEDA on both clusters, burst and primary runners, and the GitHub credential](../images/runners.png)

1. **The platform or app team labels the runner pool's ApplicationSet** with `bursting.platform.io/enabled=true`, and an annotation says it's a `runner`.
2. **The ACM policy writes the twin.** It's the same chart with one extra value, `burst.enabled=true`.
3. **The Placement picks the burst cluster**, exactly as it does for a web app.
4. **Argo CD syncs the twin**, which is a KEDA ScaledJob and no pods.
5. **KEDA on the burst cluster counts the jobs** in GitHub, queued and running, and takes off what the primary handles.
6. **KEDA starts one pod for each job left over**, up to the burst maximum.
7. **Each runner pulls one job, runs it and exits.** KEDA never has to stop a busy runner to scale down.

## The sum

This is the same idea as the web app: total demand, minus what the primary can absorb.

```
burst runners to start = (queued + running jobs) - primaryRunners - burst runners already there
```

With a primary pool of 4:

| Jobs in GitHub | Primary runs | Burst runs |
|---|---|---|
| 3 | 3 | 0 |
| 4 | 4 | 0 |
| 10 | 4 | 6 |
| 20 | 4 | 10, the maximum, and 6 wait |

KEDA does this with its own settings, so there's no exporter and no service to maintain:

```yaml
kind: ScaledJob
spec:
  pollingInterval: 30
  maxReplicaCount: 14                         # primaryRunners + burstRunners
  rollout:
    strategy: gradual                         # a config change leaves running jobs alone
  scalingStrategy:
    strategy: custom
    customScalingQueueLengthDeduction: 4      # primaryRunners
    customScalingRunningJobPercentage: "1.0"  # burst runners already there
  triggers:
    - type: github-runner
      metadata:
        owner: <owner>
        runnerScope: repo
        repos: <repo>
        labels: burstable
      authenticationRef: { name: github-runner }
```

`maxReplicaCount` has to be the two pools added together. KEDA applies that cap to the job count before it takes the deduction off, so 10 here would stop the burst at 6.

The primary gets the same ScaledJob with `maxReplicaCount: 4` and the default strategy.

## The contract

The pool's owner sets everything in one place, and both clusters read the same values. The primary's size and the burst cluster's deduction can't drift apart, because they're the same number.

```yaml
kind: ApplicationSet
metadata:
  name: runner-pool
  labels:
    bursting.platform.io/enabled: "true"
  annotations:
    bursting.platform.io/type: runner
spec:
  template:
    spec:
      source:
        path: charts/runner-pool
        helm:
          parameters:
            - { name: github.owner, value: <owner> }
            - { name: github.repo, value: <repo> }
            - { name: runnerLabel, value: burstable }
            - { name: primaryRunners, value: "4" }
            - { name: burstRunners, value: "10" }
```

Developers change one line in a workflow:

```yaml
runs-on: burstable
```

A job is a good fit if it can run on either cluster. That rules out anything that needs a network only the primary can reach, and anything that needs a privileged pod, such as `docker build`.

## The runner pod

The job runs code from the repo, so the pod is built to keep the GitHub credential away from it.

- **An init container registers the runner.** It's the only container that mounts the credential. It asks GitHub for a just-in-time config, which registers one runner for one job, and leaves it on a shared `emptyDir`.
- **The runner container starts with that config** and nothing else: `./run.sh --jitconfig "$(cat /jit/config)"`.
- **Both use GitHub's own image**, `ghcr.io/actions/actions-runner`, pinned to a version. It runs as user 1001, so the pool's service account gets the built-in `nonroot-v2` SCC. No custom image and no custom SCC.
- **No Kubernetes token is mounted**, and the workspace goes when the pod does.

The only script is the init container's call to GitHub, a few lines of `curl` and `jq`.

## Component settings

What to set, and what happens if you don't.

| Setting | Level | Why |
|---|---|---|
| Credential limited to the repo, with Administration read/write and Actions read | Required | KEDA reads the queue and the init container registers runners |
| `maxReplicaCount` = primary + burst | Required | See [the sum](#the-sum) |
| Private repo, or approval for every outside contributor's workflow | Required | Otherwise a pull request from a fork can run its code on your cluster |
| `rollout.strategy: gradual` | Important | By default a change to the ScaledJob deletes the jobs it already started |
| CPU and memory requests on the runner | Important | Builds are heavy, and the burst cluster has to have room or add a node |
| `activeDeadlineSeconds`, above your longest job | Important | Clears a runner that never gets a job |
| A GitHub App in place of a personal token | Important | Its own API limit, and it isn't tied to a person. The init container then has to sign a request first |
| `enableEtags: "true"` | Nice to have | Unchanged answers from GitHub don't count against the limit |
| A cache both clusters can reach | Nice to have | Otherwise each job downloads its dependencies again |

The API limit is worth a quick sum. Each poll costs two calls plus one per active workflow run. With 10 runs and two clusters asking every 30 seconds, that's about 2,900 an hour, and a personal token gets 5,000.

## Deploying it

This assumes the hub, the Placements and the cluster labels from [the deployment guide](deploy.md) are in place. Prometheus and the GSLB aren't needed for runners.

1. **Install KEDA on both clusters.** The primary runs a ScaledJob too. Apply `platform/burst-cluster/keda.yaml`, wait for the operator, then apply `kedacontroller.yaml`.
2. **Create the credential on both clusters, before the pool.** If KEDA starts without it, it waits longer and longer between retries, so the pool can stay down for minutes after you fix it. If that happens, delete the ScaledJob and Argo CD recreates it.

   ```bash
   oc create namespace runner-pool
   oc -n runner-pool create secret generic github-runner --from-file=token=<file>
   ```

3. **Apply the policy and the pool**, with your own repo and owner in the ApplicationSet:

   ```bash
   oc apply -f platform/hub/policy-burst-twin.yaml
   oc apply -f apps/runner-pool-appset.yaml
   ```

4. **Turn bursting on:**

   ```bash
   oc -n openshift-gitops label applicationset runner-pool bursting.platform.io/enabled=true
   ```

5. **Check it.** Both `runner-pool` Applications should be Healthy. Degraded means KEDA can't use the credential.

## Checking it works

`.github/workflows/runner-smoke.yaml` starts one job more than the primary can take, and each job prints the cluster it ran on. The jobs run for three minutes, so a primary runner can't finish early and pick up the extra one. If one of them says the burst cluster, then the label, the policy, the credential, KEDA and the image all work.

`runner-drill.yaml` does the same with 20 jobs. Both start when their file changes on the branch, and `gh run rerun <run id>` runs them again.

## What a burst looks like

Both runs used a primary pool of 4, a burst maximum of 10 and three-minute jobs, with the image already on the nodes.

| | Smoke, 5 jobs | Drill, 20 jobs |
|---|---|---|
| Most at once on the primary | 4 | 4 |
| Most at once on the burst cluster | 1 | 10 |
| Queued to running, first jobs | 19 to 20 s | 28 to 35 s |
| Total on primary / burst | 4 / 1 | 8 / 12 |
| Whole run | 3 min 28 s | 7 min 6 s |
| Failed jobs | 0 | 0 |

In the drill, 14 jobs started straight away and 6 waited for a free slot. When the first 14 finished, KEDA started 4 runners on the primary and only 2 on the burst cluster, so the overflow shrank with the queue. Both sides were at zero within seconds of the last job, with no spare runners left behind.

## What will catch you out

These come from how GitHub and KEDA work.

| Thing | What happens | What to do |
|---|---|---|
| Primary goes down | Its share is a fixed number, so the first 4 jobs wait | Set `primaryRunners` to 0 until it's back |
| Spare runners | GitHub gives a job to any free runner, so a burst runner can take one the primary had room for, or wait with nothing to do | `activeDeadlineSeconds` clears them |
| Label removed mid-burst | Argo CD prunes the ScaledJob and the builds running under it | Take the label off when the queue is empty |
| GitHub API unreachable | No new runners on either side. Jobs already running depend on GitHub too | Jobs stay queued until it's back |
| Image size | It's about 1.3 GB, so the first pull on a node takes 20 to 40 seconds | Pre-pull it on the burst cluster |

## Where ARC fits

GitHub's [Actions Runner Controller](https://docs.github.com/en/actions/concepts/runners/actions-runner-controller) installs from upstream Helm charts and handles registration for you. Two clusters can serve the same pool name from different runner groups, but GitHub decides which one gets each job and you can't set an order. That suits two clusters that are both always on. For primary first and burst after, use the KEDA design above.

## What's in the repo

```
charts/runner-pool                      ScaledJob, TriggerAuthentication, service account, SCC binding
apps/runner-pool-appset.yaml            the labelled ApplicationSet
platform/hub/policy-burst-twin.yaml     writes the twin, for web apps and runners
.github/workflows/runner-smoke.yaml     one job more than the primary can take
.github/workflows/runner-drill.yaml     20 jobs at once
```
