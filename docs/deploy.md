# Deploying it, step by step

This takes you from two OpenShift clusters and a hub to jobs bursting between them. Each step ends with a check. Don't move on until it passes.

| Step | Where | How often |
|---|---|---|
| [1. Prepare the repo](#1-prepare-the-repo) | Git | Once |
| [2. Set up the hub](#2-set-up-the-hub) | Hub | Once |
| [3. Install KEDA](#3-install-keda-on-both-clusters) | Both clusters | Once |
| [4. Create the GitHub credential](#4-create-the-github-credential) | GitHub, both clusters | Per pool |
| [5. Deploy the pool](#5-deploy-the-pool) | Hub | Per pool |
| [6. Turn bursting on](#6-turn-bursting-on) | Hub | Per pool |
| [7. Prove it](#7-prove-it) | GitHub | Per pool |

## Before you start

Most failed installs come from something missing here.

| You need | Check |
|---|---|
| A hub with ACM and [OpenShift GitOps](https://docs.redhat.com/en/documentation/red_hat_openshift_gitops/1.20/html-single/installing_gitops/index) | Both operators show Succeeded in `oc get csv -A` |
| A primary and a burst cluster, both imported into ACM | `oc get managedclusters` shows both Available |
| The `application-manager` add-on on both | `oc get managedclusteraddon -n <cluster>` |
| The hub managing itself as `local-cluster`, with the `config-policy-controller` and `governance-policy-framework` add-ons | `oc get managedclusteraddon -n local-cluster` |
| Both clusters able to reach GitHub over HTTPS | [The hosts a runner needs](https://docs.github.com/en/actions/reference/runners/self-hosted-runners#accessible-domains-by-function), plus `ghcr.io` for the image |
| Admin on the GitHub repo whose jobs will run here | The repo has a Settings tab |

The hub can be its own cluster or double as the primary. Its own cluster is better for production, because losing the primary doesn't take the hub with it. The steps say where it matters.

Set these in every terminal you use:

```bash
HUB=<hub context>              # from: oc config get-contexts
PRIMARY=<primary context>      # same as HUB if the hub is the primary
BURST=<burst cluster context>
PRIMARY_NAME=<primary>         # ManagedCluster names, local-cluster if it's the hub
BURST_NAME=<burst>
POOL=runner-pool               # ApplicationSet, release and namespace name
```

## 1. Prepare the repo

Argo CD deploys from Git, so your settings have to be in a repo it can read. Copy this branch to your own Git server, then edit [apps/runner-pool-appset.yaml](../apps/runner-pool-appset.yaml):

| Field | Set it to |
|---|---|
| `repoURL`, `targetRevision` | Your copy and its branch |
| `github.owner`, `github.repo` | The repo whose jobs will run here. It can be a different one |
| `runnerLabel` | What developers put in `runs-on` |
| `primaryRunners` | The most jobs the primary runs at once |
| `burstRunners` | The most jobs the burst cluster runs at once |

Commit and push. If your copy is private, Argo CD needs a [repository secret](https://argo-cd.readthedocs.io/en/stable/operator-manual/declarative-setup/#repositories) in `openshift-gitops`. An SSH URL always needs one, even for a public repo.

The three workflows in `.github/workflows` belong in the repo whose jobs run here. They start on pushes to `github-runners`, so change the branch name if yours is different, and `runs-on` if you changed the label. Don't push them until step 7.

**Check:** the file shows your values.

```bash
grep -nE 'repoURL|targetRevision|github\.|runnerLabel|Runners' apps/runner-pool-appset.yaml
```

## 2. Set up the hub

The hub decides which cluster is home and which one takes the overflow. You tell it with one label per cluster.

Placements only see clusters in a ManagedClusterSet that's bound to `openshift-gitops`. Bind the sets your clusters are in, the hub's own included, or the policy in step 6 never runs:

```bash
oc --context $HUB get managedclusters -L cluster.open-cluster-management.io/clusterset
oc --context $HUB -n openshift-gitops get managedclustersetbinding

# for each set that isn't bound yet
oc --context $HUB apply -f - <<EOF
apiVersion: cluster.open-cluster-management.io/v1beta2
kind: ManagedClusterSetBinding
metadata: { name: <set>, namespace: openshift-gitops }
spec: { clusterSet: <set> }
EOF
```

Label the clusters and apply [the Placements](../platform/hub/placements.yaml):

```bash
oc --context $HUB label managedcluster $PRIMARY_NAME bursting.platform.io/role=primary
oc --context $HUB label managedcluster $BURST_NAME   bursting.platform.io/role=target
oc --context $HUB apply -f platform/hub/placements.yaml
```

**Only if the hub is also the primary**, register it in Argo CD and let Argo CD write to the pool's namespace. Its default role can't. It needs the second binding because the chart grants that same SCC to the runners:

```bash
oc --context $HUB apply -f platform/hub/in-cluster-primary.yaml
oc --context $HUB create namespace $POOL
SA=openshift-gitops:openshift-gitops-argocd-application-controller
oc --context $HUB -n $POOL create rolebinding argocd-admin --clusterrole=admin --serviceaccount=$SA
oc --context $HUB -n $POOL create rolebinding argocd-nonroot \
  --clusterrole=system:openshift:scc:nonroot-v2 --serviceaccount=$SA
```

**Check:** `burst-primary` lists the primary, `burst-targets` lists the burst cluster, and the GitOpsCluster says `successful`.

```bash
oc --context $HUB -n openshift-gitops get placementdecisions \
  -o custom-columns=NAME:.metadata.name,CLUSTERS:.status.decisions[*].clusterName
oc --context $HUB -n openshift-gitops get gitopscluster burst-gitops -o jsonpath='{.status.phase}{"\n"}'
```

An empty list nearly always means a missing binding or a label on the wrong cluster.

## 3. Install KEDA on both clusters

KEDA watches the GitHub queue and starts the runners. The primary's pool scales the same way, so it needs KEDA too.

This is the Custom Metrics Autoscaler, Red Hat's build of KEDA. Remove the community operator first if it's there.

```bash
for c in $PRIMARY $BURST; do
  oc --context $c apply -f platform/keda/keda.yaml
  until oc --context $c get crd kedacontrollers.keda.sh >/dev/null 2>&1; do sleep 5; done
  oc --context $c apply -f platform/keda/kedacontroller.yaml
done
```

**Check:** `keda-operator` is Running on both.

```bash
for c in $PRIMARY $BURST; do oc --context $c -n openshift-keda get pods; done
```

## 4. Create the GitHub credential

KEDA uses it to read the queue, and each runner pod uses it once to register. Create it before the pool. If KEDA starts without it, it waits longer and longer between retries, so the pool can stay down for minutes after you fix it.

Make a [fine-grained token](https://github.com/settings/personal-access-tokens/new):

| Field | Value |
|---|---|
| Repository access | Only the repo from step 1 |
| Actions | Read-only |
| Administration | Read and write |

Save it to a file without it landing in your shell history, then create the Secret on both clusters:

```bash
(umask 077; read -rsp 'token: ' t; printf %s "$t" > ./token)
for c in $PRIMARY $BURST; do
  oc --context $c get namespace $POOL >/dev/null 2>&1 || oc --context $c create namespace $POOL
  oc --context $c -n $POOL create secret generic github-runner --from-file=token=./token
done
```

**Check:** this says 200. Anything else is the token or its permissions. Replace the owner and repo:

```bash
curl -s -o /dev/null -w '%{http_code}\n' -H @<(echo "Authorization: Bearer $(cat ./token)") \
  https://api.github.com/repos/<owner>/<repo>/actions/runners
```

Then delete the file. Don't commit it.

If the repo is public, [change its approval setting](operations.md#public-repos) before you go on.

## 5. Deploy the pool

This gives you a working pool on the primary, with no bursting yet.

```bash
oc --context $HUB apply -f apps/runner-pool-appset.yaml
```

**Check:** the Application is Synced and Healthy, and the ScaledJob is Ready. There are no pods until there's a job.

```bash
oc --context $HUB -n openshift-gitops get applications.argoproj.io | grep $POOL
oc --context $PRIMARY -n $POOL get scaledjob
```

Degraded means KEDA can't use the credential. See [troubleshooting](operations.md#when-something-is-wrong).

## 6. Turn bursting on

The policy is the automation behind the label. Apply it once, then label each pool that may burst.

```bash
oc --context $HUB apply -f platform/hub/policy-runner-twin.yaml
oc --context $HUB -n openshift-gitops label applicationset $POOL bursting.platform.io/runners=true
```

**Check:** within a minute there's a second Application, `<pool>-burst-<cluster>`, Synced and Healthy. The ScaledJob on the burst cluster is Ready.

```bash
oc --context $HUB -n openshift-gitops get policy burst-runner-twin      # Compliant
oc --context $HUB -n openshift-gitops get applications.argoproj.io | grep $POOL
oc --context $BURST -n $POOL get scaledjob
```

## 7. Prove it

The only real proof is a job that ran on the burst cluster. [The smoke workflow](../.github/workflows/runner-smoke.yaml) starts 5 jobs, one more than a primary pool of 4 can take. If you changed `primaryRunners`, change its list of jobs to match.

Push it to the repo from step 1. It runs when the file changes, and `gh run rerun <run id>` runs it again. Watch from two terminals:

```bash
watch "oc --context $PRIMARY -n $POOL get pods"
watch "oc --context $BURST -n $POOL get pods"
```

**Check:** 4 pods on the primary, 1 on the burst cluster, and one job's summary names the burst cluster. All the pods are Completed a few seconds after the last job.

The first run on a node also pulls the image, 1.3 GB, so give it an extra minute. Then push [the drill](../.github/workflows/runner-drill.yaml) to see 20 jobs at once.

After that, send your developers [their page](developers.md).

## Adding another pool

One pool serves one repo, so a second repo gets a second pool. They don't affect each other.

1. Copy `apps/runner-pool-appset.yaml` to a new file. Change the ApplicationSet name, the template name, the namespace, `releaseName`, and the `github.*` and size values.
2. Set `POOL` to the new name.
3. Repeat steps 4 to 7, and the two role bindings from step 2 if the hub is the primary.
