# Deploying it, step by step

This takes you from an ARC runner scale set on one OpenShift cluster to jobs bursting onto a second one. Each step ends with a check. Don't move on until it passes.

| Step | Where | How often |
|---|---|---|
| [1. Prepare the repo](#1-prepare-the-repo) | Git | Once |
| [2. Set up the hub](#2-set-up-the-hub) | Hub | Once |
| [3. Install ARC on both clusters](#3-install-arc-on-both-clusters) | Primary, burst cluster | Once |
| [4. Get the ARC metrics into Prometheus](#4-get-the-arc-metrics-into-prometheus) | Primary, Prometheus | Once |
| [5. Install KEDA on the burst cluster](#5-install-keda-on-the-burst-cluster) | Burst cluster | Once |
| [6. Create the GitHub credential](#6-create-the-github-credential) | GitHub, both clusters | Per scale set |
| [7. Deploy the scale set](#7-deploy-the-scale-set) | Hub | Per scale set |
| [8. Turn bursting on](#8-turn-bursting-on) | Hub | Per scale set |
| [9. Prove it](#9-prove-it) | GitHub | Per scale set |

## Before you start

Most failed installs come from something missing here.

| You need | Check |
|---|---|
| A hub with ACM and [OpenShift GitOps](https://docs.redhat.com/en/documentation/red_hat_openshift_gitops/1.20/html-single/installing_gitops/index) | Both operators show Succeeded in `oc get csv -A` |
| A primary and a burst cluster, both imported into ACM | `oc get managedclusters` shows both Available |
| The `application-manager` add-on on both, and the `config-policy-controller` and `governance-policy-framework` add-ons on the burst cluster | `oc get managedclusteraddon -n <cluster>` |
| The hub managing itself as `local-cluster`, with the `config-policy-controller` and `governance-policy-framework` add-ons | `oc get managedclusteraddon -n local-cluster` |
| A Prometheus the burst cluster can query, that can receive metrics from the primary | `curl <url>/api/v1/query?query=up` from the burst cluster |
| Both clusters able to reach GitHub over HTTPS | [The hosts a runner needs](https://docs.github.com/en/actions/reference/runners/self-hosted-runners#accessible-domains-by-function), plus `ghcr.io` for the images |
| The hub able to reach `ghcr.io` and your Git server | Argo CD on the hub pulls GitHub's chart and the burst chart from there |
| Admin on the GitHub repo whose jobs will run here | The repo has a Settings tab |
| `helm` on your machine | `helm version` |

### Where the primary is

The primary is wherever ARC runs. It can be a cluster the hub manages or the hub itself, and both were tested.

| The primary is | What's different |
|---|---|
| A managed cluster | Nothing. This is the layout the steps assume, and the better one for production, because losing the primary doesn't take the hub with it |
| The hub | Two extra things in [step 2](#2-set-up-the-hub), marked there |

Every command says which cluster it's for with `--context`. Steps 3, 4 and 6 run against the primary or the burst cluster, not the hub, so check `PRIMARY` and `BURST` before you paste.

Set these in every terminal you use:

```bash
HUB=<hub context>              # from: oc config get-contexts
PRIMARY=<primary context>      # same as HUB if the hub is the primary
BURST=<burst cluster context>
PRIMARY_NAME=<primary>         # ManagedCluster names, local-cluster if it's the hub
BURST_NAME=<burst>
NS=arc-runners                 # namespace of the scale set, the same on both clusters
```

## 1. Prepare the repo

Argo CD deploys from Git, so your settings have to be in a repo it can read. Copy this branch to your own Git server, without the `.github` folder for now, then edit two files.

[apps/arc-runners-appset.yaml](../apps/arc-runners-appset.yaml) is the scale set. Its values are the ones GitHub's chart takes:

| Field | Set it to |
|---|---|
| `githubConfigUrl` | The repo whose jobs will run here |
| `runnerScaleSetName` | What developers put in `runs-on` |
| `maxRunners` | The most jobs the primary runs at once |
| `bursting.platform.io/burst-runners` | The most jobs the burst cluster runs at once |
| `bursting.platform.io/full-for` | How long the primary must stay full before the burst starts |

[platform/hub/burst-settings.yaml](../platform/hub/burst-settings.yaml) is shared by every scale set:

| Field | Set it to |
|---|---|
| `chartRepo`, `chartRevision` | Your copy and its branch |
| `prometheusUrl` | The Prometheus from the table above |
| `prometheusAuthSecret` | Empty, or the name of a Secret if Prometheus needs a token |

Commit and push. If your copy is private, Argo CD needs a [repository secret](https://argo-cd.readthedocs.io/en/stable/operator-manual/declarative-setup/#repositories) in `openshift-gitops`. An SSH URL always needs one, even for a public repo.

The two workflows in `.github/workflows` belong in the repo whose jobs run here, which can be the same repo or another. They start as soon as they're pushed to a branch called `arc-burst`, so keep them back until step 9. Change the branch name in them if yours is different, and `runs-on` if you changed the name.

**Check:** the files show your values.

```bash
grep -nE 'githubConfigUrl|runnerScaleSetName|maxRunners|bursting.platform.io' apps/arc-runners-appset.yaml
grep -nE 'chart|prometheus' platform/hub/burst-settings.yaml
```

## 2. Set up the hub

The hub decides which cluster is home and which one takes the overflow. You tell it with one label per cluster.

Placements only see clusters in a ManagedClusterSet that's bound to `openshift-gitops`. Bind the sets your clusters are in, the hub's own included, or the policy in step 8 never runs:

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

The role labels also register the clusters in Argo CD. A managed cluster needs nothing more: Argo CD reaches it with the access ACM already has, and that's enough to install the scale set.

**Only if the hub is also the primary**, do two more things. Register the hub in Argo CD under its ACM name:

```bash
oc --context $HUB apply -f platform/hub/in-cluster-primary.yaml
```

And make sure Argo CD is allowed to create what GitHub's chart contains on its own cluster, which includes a Role for the ARC controller. Its default rights there don't cover that. This was tested with an Argo CD that has cluster-admin on the hub.

**Check:** `burst-primary` lists the primary, `burst-targets` lists the burst cluster, and the GitOpsCluster says `successful`. A managed primary also has a cluster secret in Argo CD.

```bash
oc --context $HUB -n openshift-gitops get placementdecisions \
  -o custom-columns=NAME:.metadata.name,CLUSTERS:.status.decisions[*].clusterName
oc --context $HUB -n openshift-gitops get gitopscluster burst-gitops -o jsonpath='{.status.phase}{"\n"}'
oc --context $HUB -n openshift-gitops get secret -l argocd.argoproj.io/secret-type=cluster
```

An empty list nearly always means a missing binding or a label on the wrong cluster.

## 3. Install ARC on both clusters

ARC is GitHub's controller, and the same one runs the scale set on each cluster. It's a platform component like KEDA, so it's installed once per cluster and every scale set uses it. Skip the install where you already run it, but check its metrics are on.

```bash
for c in $PRIMARY $BURST; do
  helm --kube-context $c install arc \
    oci://ghcr.io/actions/actions-runner-controller-charts/gha-runner-scale-set-controller \
    --version 0.15.1 -n arc-systems --create-namespace -f platform/arc/controller-values.yaml
done
```

[The values file](../platform/arc/controller-values.yaml) turns the metrics on. They're off by default and the burst depends on the primary's.

GitHub's runner image runs as user 1001, which OpenShift's default SCC doesn't allow. [This binding](../platform/arc/access.yaml) lets the runner pods on the primary use the built-in `nonroot-v2` SCC. The burst cluster gets the same binding from the twin, so there's nothing to apply there:

```bash
oc --context $PRIMARY create namespace $NS
oc --context $PRIMARY apply -f platform/arc/access.yaml
```

The file names the `arc-runners` namespace. Change it there if yours is different.

**Check:** the controller is Running on both.

```bash
for c in $PRIMARY $BURST; do oc --context $c -n arc-systems get pods; done
```

## 4. Get the ARC metrics into Prometheus

The burst cluster decides from two numbers the primary's ARC listener reports: how many runners are busy and how many it may have. They have to be in a Prometheus the burst cluster can query.

Scrape the listeners. [This PodMonitor](../platform/arc/metrics.yaml) needs [monitoring for user-defined projects](https://docs.redhat.com/en/documentation/openshift_container_platform/4.19/html/monitoring/configuring-user-workload-monitoring) turned on:

```bash
oc --context $PRIMARY apply -f platform/arc/metrics.yaml
```

Then send them on. How depends on what you run:

| You have | Do this |
|---|---|
| A Prometheus or Thanos outside the clusters | Add a `remoteWrite` to the primary's user workload monitoring config, as below |
| ACM Observability | Add `gha_busy_runners` and `gha_max_runners` to its custom metrics allowlist |
| Neither | Expose the primary's Thanos Querier to the burst cluster and use it as `prometheusUrl`, with a token in `prometheusAuthSecret` |

For the first one, this goes under `prometheus:` in the `user-workload-monitoring-config` ConfigMap, in `openshift-user-workload-monitoring` on the primary. It keeps only the ARC metrics:

```yaml
remoteWrite:
  - url: <prometheus>/api/v1/write
    writeRelabelConfigs:
      - { action: keep, regex: gha_.*, sourceLabels: [__name__] }
```

Look at the ConfigMap before you change it, and add to what's there. On a cluster managed by ACM it often exists already, with settings ACM Observability wrote, and replacing it removes them:

```bash
oc --context $PRIMARY -n openshift-user-workload-monitoring get configmap user-workload-monitoring-config -o yaml
oc --context $PRIMARY -n openshift-user-workload-monitoring edit configmap user-workload-monitoring-config
```

**Check:** you can only finish this one after step 7, because the listener starts with the scale set. Come back then, and this should return the scale set's `maxRunners`. Use your `runnerScaleSetName` if you changed it:

```bash
curl -s "<prometheusUrl>/api/v1/query" --data-urlencode 'query=max(gha_max_runners{name="arc-burst"})'
```

## 5. Install KEDA on the burst cluster

KEDA reads Prometheus and opens the burst scale set when the primary is full. Only the burst cluster needs it. It doesn't start runners: ARC does that on both clusters.

This is the Custom Metrics Autoscaler, Red Hat's build of KEDA. Remove the community operator first if it's there.

```bash
oc --context $BURST apply -f platform/keda/keda.yaml
until oc --context $BURST get crd kedacontrollers.keda.sh >/dev/null 2>&1; do sleep 5; done
oc --context $BURST apply -f platform/keda/kedacontroller.yaml
```

**Check:** `keda-operator` is Running.

```bash
oc --context $BURST -n openshift-keda get pods
```

## 6. Create the GitHub credential

ARC uses it to register the scale set and its runners, on both clusters. KEDA doesn't use it at all.

Make a [fine-grained token](https://github.com/settings/personal-access-tokens/new):

| Field | Value |
|---|---|
| Repository access | Only the repo from step 1 |
| Administration | Read and write |

Save it to a file without it landing in your shell history, then create the same Secret on both clusters:

```bash
(umask 077; read -rsp 'token: ' t; printf %s "$t" > ./token)
for c in $PRIMARY $BURST; do
  oc --context $c get namespace $NS >/dev/null 2>&1 || oc --context $c create namespace $NS
  oc --context $c -n $NS create secret generic github-runner --from-file=github_token=./token
done
```

**Check:** this says 200. Anything else is the token or its permissions. Replace the owner and repo:

```bash
curl -s -o /dev/null -w '%{http_code}\n' -H @<(echo "Authorization: Bearer $(cat ./token)") \
  https://api.github.com/repos/<owner>/<repo>/actions/runners
```

Then delete the file. Don't commit it.

If the repo is public, [change its approval setting](operations.md#public-repos) before you go on.

## 7. Deploy the scale set

This gives you a working ARC scale set on the primary, with no bursting yet.

```bash
oc --context $HUB apply -f apps/arc-runners-appset.yaml
```

**Check:** the Application is Synced and Healthy, the scale set shows your maximum, and a listener pod is Running next to the controller. There are no runner pods until there's a job.

```bash
oc --context $HUB -n openshift-gitops get applications.argoproj.io | grep arc-runners
oc --context $PRIMARY -n $NS get autoscalingrunnerset
oc --context $PRIMARY -n arc-systems get pods
```

Now go back and finish [the check in step 4](#4-get-the-arc-metrics-into-prometheus).

## 8. Turn bursting on

Two policies are the automation behind the label. One writes the burst side, the other opens and closes it. Apply them and their settings once, then label each scale set that may burst. [How the label works](operations.md#how-the-label-works) says what it reads and what it writes.

If you set `prometheusAuthSecret`, create that Secret first, in the scale set's namespace on the burst cluster. It needs two keys, `token` and `ca.crt`:

```bash
oc --context $BURST -n $NS create secret generic <name> --from-file=token=./prom-token --from-file=ca.crt=./prom-ca.crt
```

Then:

```bash
oc --context $HUB apply -f platform/hub/burst-settings.yaml
oc --context $HUB apply -f platform/hub/policy-arc-twin.yaml -f platform/hub/policy-arc-gate.yaml
oc --context $HUB -n openshift-gitops label applicationset arc-runners bursting.platform.io/arc=true
```

**Check:** within a minute there's a second Application, `arc-runners-burst-<cluster>`, Synced and Healthy. On the burst cluster there's a scale set named after the primary's and the cluster, with a maximum of 0, a gate Deployment with 0 replicas and a ScaledObject that's Ready.

```bash
oc --context $HUB -n openshift-gitops get policy burst-arc-twin burst-arc-gate      # both Compliant
oc --context $HUB -n openshift-gitops get applications.argoproj.io | grep arc-runners
oc --context $BURST -n $NS get autoscalingrunnerset,deployment,scaledobject
```

## 9. Prove it

The only real proof is a job that ran on the burst cluster. [The smoke workflow](../.github/workflows/arc-smoke.yaml) starts 6 jobs, two more than a primary with `maxRunners: 4` can take. If you changed `maxRunners`, change its list of jobs to match.

Push it to the repo from step 1. It runs when the file changes, and `gh run rerun <run id>` runs it again. Watch from two terminals:

```bash
watch "oc --context $PRIMARY -n $NS get pods"
watch "oc --context $BURST -n $NS get pods"
```

**Check:** 4 pods on the primary straight away. About three minutes later the gate Deployment goes to 1, the burst scale set's maximum goes up, and exactly 2 runner pods appear on the burst cluster. Two jobs' summaries name it.

The jobs are five minutes long on purpose. The burst only starts after the primary has been full for `full-for`, so shorter jobs would finish on the primary before it's needed.

After that, send your developers [their page](developers.md).

## Adding another scale set

Each scale set bursts on its own, and they share the controller, KEDA, the policy and the settings.

1. Copy `apps/arc-runners-appset.yaml` to a new file. Change the ApplicationSet name, the template name, the namespace, `releaseName` and the values.
2. Set `NS` to the new namespace and apply `platform/arc/access.yaml` on the primary with that namespace in it.
3. Repeat steps 6 to 9.
