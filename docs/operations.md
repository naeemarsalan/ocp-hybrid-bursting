# Running the pool

What to set, how to keep it safe, and where to look when it stops.

## Settings

Put these under `helm.parameters` in the pool's ApplicationSet. Both clusters read the same values, so the primary's size and the burst cluster's subtraction can't drift apart.

| Setting | Default | Level | What it does |
|---|---|---|---|
| `github.owner`, `github.repo` | none | Required | The repo to serve |
| `primaryRunners` | 4 | Required | Most jobs at once on the primary. 0 pauses it |
| `burstRunners` | 10 | Required | Most jobs at once on the burst cluster |
| `runnerLabel` | `burstable` | Important | What goes in `runs-on` |
| `resources.requests.cpu`, `.memory` | 250m, 512Mi | Important | What each runner reserves. The default is small, so raise it for real builds |
| `resources.limits.memory` | 2Gi | Important | A build that goes over this is killed |
| `activeDeadlineSeconds` | 7200 | Important | Stops any runner after 2 hours. Set it above your longest job |
| `image` | GitHub's, pinned | Important | [Keep it current](#keeping-the-image-current) |
| `pollingInterval` | 30 | Nice to have | Seconds between checks of the queue |
| `credentialSecret` | `github-runner` | Nice to have | Name of the Secret that holds the token |

Commit the change, then `oc apply` the ApplicationSet again. The policy updates the twin. A change doesn't stop jobs that are already running.

## Sizing

Two numbers decide how much this costs and how long people wait.

**`primaryRunners`** is what the primary can run all day next to everything else on it. Multiply it by the CPU and memory requests and make sure that much is free. If it isn't, the runners sit in Pending and the burst cluster doesn't make up for them, because it assumes the primary is taking its share.

**`burstRunners`** is your spending limit. KEDA only creates pods, so if the burst cluster has no room it needs node autoscaling, and a new node takes minutes. Keep some headroom if that's too slow.

**The GitHub API limit** matters with several pools. Each check costs two calls plus one for each active workflow run, on each cluster. Two clusters checking every 30 seconds with 10 active runs is about 2,900 calls an hour at most, and a personal token gets 5,000 for everything its owner does. The chart turns on `enableEtags`, so unchanged answers don't count. Raise `pollingInterval` if you get close.

## Security

A workflow runs whatever code is in the repo, on your cluster. The pod is built with that in mind:

- **Jobs can't read the GitHub credential.** Only the init container mounts it. It swaps it for a config that registers one runner for one job.
- **No cluster access.** The pod has no Kubernetes token.
- **No root.** It runs as user 1001 under the built-in `nonroot-v2` SCC, with every capability dropped.
- **One job per pod**, so nothing is left behind for the next job.

What it doesn't do is limit the network. A job can reach whatever the pod network can reach, so add a NetworkPolicy or an EgressFirewall if that includes anything sensitive.

### Public repos

On a public repo anyone can open a pull request with a workflow in it. GitHub's default only asks for approval the first time someone contributes. Under Settings, Actions, General, choose **Require approval for all external contributors**, and read the workflow changes before you approve. [GitHub's advice](https://docs.github.com/en/actions/reference/security/secure-use#hardening-for-self-hosted-runners) is that self-hosted runners should almost never be used for public repos, so use a private one if you can.

### The token

The Administration permission lets it change the repo's settings, so treat it like an admin password. Give it an expiry date, limit it to the one repo, and keep it in your secret manager. The External Secrets Operator can put it on both clusters.

To replace it, wait until no jobs are running, then:

```bash
for c in $PRIMARY $BURST; do
  oc --context $c -n $POOL create secret generic github-runner --from-file=token=./token \
    --dry-run=client -o yaml | oc --context $c apply -f -
  oc --context $c -n $POOL delete scaledjob $POOL      # Argo CD recreates it with the new token
done
```

A GitHub App is the better choice for a team. It has its own API limit and doesn't belong to one person. KEDA supports it, but the chart doesn't yet: the init container would have to sign a request first.

## The image

Both clusters pull the runner image from `ghcr.io`, and it's about 1.3 GB. The first pull on a node took 20 to 40 seconds. Mirror it to your own registry if your clusters can't reach `ghcr.io`.

### Keeping the image current

GitHub stops sending jobs to runners that are too far behind, and [gives you 63 days](https://docs.github.com/en/actions/reference/runners/self-hosted-runners#runner-software-updates-on-self-hosted-runners) after a new version. Move `image` to the latest [release](https://github.com/actions/runner/releases) every month and you won't get near it.

### Adding tools to the image

Jobs can't install system packages, so build them in:

```dockerfile
FROM ghcr.io/actions/actions-runner:2.339.0
USER root
RUN apt-get update && apt-get install -y --no-install-recommends build-essential && rm -rf /var/lib/apt/lists/*
USER runner
```

Push it to a registry both clusters can pull from, and set `image` to it.

## When something is wrong

Work from GitHub inwards: is the job queued, does KEDA see it, did a pod start, did it register.

```bash
oc -n $POOL get scaledjob,jobs,pods
oc -n $POOL describe scaledjob $POOL                    # KEDA's view, with events
oc -n $POOL logs <pod> -c register                      # did it register
oc -n $POOL logs <pod> -c runner                        # what the runner did
oc -n openshift-keda logs deploy/keda-operator | grep $POOL
```

| What you see | Cause | Fix |
|---|---|---|
| Application Degraded, ScaledJob not Ready | The Secret was missing when KEDA started | Create it. KEDA retries more and more slowly, so if nothing is running, delete the ScaledJob and Argo CD recreates it |
| `register` says `Bad credentials`, or no pods start and the KEDA log shows a 401 | Token wrong, expired or revoked | [Replace it](#the-token) |
| `register` gets a 403 or 404 | Token doesn't cover the repo, or is missing Administration | Fix the token's permissions |
| Job queued, no pods, ScaledJob Ready | `runs-on` doesn't match `runnerLabel` | Make them the same |
| Pods Pending | No room on the cluster | Lower the requests, or add nodes |
| Pod rejected, mentions SCC | The `<pool>-nonroot` RoleBinding is missing | Check the Application's sync error. On a hub that's also the primary, see [step 2](deploy.md#2-set-up-the-hub) |
| The primary is full and nothing bursts | No twin | Check the label, then that the `burst-runner-twin` policy is Compliant |
| A build is killed part way | It went over `resources.limits.memory` or `activeDeadlineSeconds` | Raise it |

## Spare runners

GitHub gives a job to whichever runner asks first, so now and then a runner starts and finds its job already taken. It stays up and takes the next job. If none comes, `activeDeadlineSeconds` removes it, after 2 hours by default.

You'll see them as Running pods when nothing is queued, mostly on the primary, because it doesn't subtract what the burst cluster is doing. They never go over `primaryRunners`. To clear them sooner, check that they're idle under Settings, Actions, Runners, then delete their Jobs:

```bash
oc -n $POOL get jobs
oc -n $POOL delete job <name>
```

## If a cluster goes down

Jobs wait in GitHub, so nothing queued is lost. Jobs that were running on the lost cluster have to be rerun.

**Burst cluster down:** the primary carries on, and the extra jobs wait.

**Primary down:** the burst cluster still leaves the primary's share for it, so with a pool of 4, the last 4 jobs wait. Set `primaryRunners` to 0 and apply the ApplicationSet to send everything to the burst cluster. It took under 30 seconds in testing, and 5 out of 5 jobs then ran there. If the hub was on the primary too, the hub can't make that change until it's back.

The same setting drains the primary for maintenance. Its ScaledJob is paused, so running jobs finish and no new ones start. Argo CD shows the pool as Suspended, which is right.

**Hub down:** nothing happens to running or new jobs. You can't change settings until it's back.

**GitHub unreachable:** no new runners on either cluster until it's back.

## Turning it off

Do this when no jobs are running, because removing a ScaledJob also removes the builds it started.

```bash
# stop bursting, keep the primary pool
oc --context $HUB -n openshift-gitops label applicationset $POOL bursting.platform.io/runners-

# remove the primary pool as well
oc --context $HUB -n openshift-gitops delete applicationset $POOL
```

The namespaces and the credential Secret stay, because you made them by hand. Delete those, then revoke the token in GitHub.
