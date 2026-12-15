# Deploying it, step by step

This takes you from two OpenShift clusters and a hub to a working burst, using the demo app in this repo. Do it once with the demo app, then swap in your own. Each step ends with a check. Don't move on until it passes, because a problem in step 2 looks like a mystery in step 8.

[docs/components.md](components.md) goes with this. It lists the settings for each component, the GSLB included, and marks which are required, important or nice to have.

| Step | Where | Who usually does it |
|---|---|---|
| [1. Prepare the repo](#1-prepare-the-repo) | Git | Platform team |
| [2. Set up the hub](#2-set-up-the-hub) | Hub | Platform team |
| [3. Install KEDA](#3-install-keda-on-the-burst-cluster) | Burst cluster | Platform team |
| [4. Check Prometheus](#4-check-prometheus) | External Prometheus | Platform or monitoring team |
| [5. Deploy the app to the primary](#5-deploy-the-app-to-the-primary) | Hub | App team |
| [6. Configure the GSLB](#6-configure-the-gslb) | GSLB | Network team |
| [7. Install the burst policy](#7-install-the-burst-policy) | Hub | Platform team |
| [8. Add the label](#8-add-the-label) | Hub | App team |
| [9. Run a burst](#9-run-a-burst) | Anywhere | Both |

Steps 1 to 4 and 7 are done once. Steps 5, 6, 8 and 9 are repeated for each app.

## Before you start

Most failed installs come from something missing here, so run the checks before step 1.

| You need | Check |
|---|---|
| A hub with [ACM](https://docs.redhat.com/en/documentation/red_hat_advanced_cluster_management_for_kubernetes/2.15/html-single/gitops/index) and [OpenShift GitOps](https://docs.redhat.com/en/documentation/red_hat_openshift_gitops/1.20/html-single/installing_gitops/index) | Both operators show Succeeded in `oc get csv -A` |
| A primary and a burst cluster, both imported into ACM | `oc get managedclusters` shows both Available |
| The `application-manager` add-on on both | `oc get managedclusteraddon -n <cluster>` |
| The hub managing itself as `local-cluster`, with the `config-policy-controller` and `governance-policy-framework` add-ons. The burst policy runs there | `oc get managedclusteraddon -n local-cluster` |
| An external Prometheus that has metrics from both clusters | Step 4 |
| A load balancer in front of both that can weight and health check | Step 6 |
| A hostname for the app that isn't under either cluster's `*.apps` domain, with a certificate | `app.example.com` in this guide |

### Where the hub sits

The hub can be its own cluster or double as the primary. The steps are the same except where this table says otherwise:

| | Hub on its own cluster | Hub is also the primary |
|---|---|---|
| Recommended for | Production. Losing the primary doesn't take the hub with it | Labs, or when you only have two clusters |
| `PRIMARY_NAME` | The primary's ManagedCluster name | `local-cluster` |
| Role label on the hub | None | `role=primary` |
| Cluster sets to bind in step 2 | The hub's, the primary's and the burst cluster's | The hub's and the burst cluster's |
| [in-cluster-primary.yaml](../platform/hub/in-cluster-primary.yaml) | Don't apply it | Apply it in step 2 |
| How Argo CD reaches the primary | Over the network, to the primary's API | In-cluster |

The [reference build](lab.md) has the hub on the primary. If you renamed `local-cluster` in ACM, change it in the GitOpsCluster in [placements.yaml](../platform/hub/placements.yaml) as well.

On ROSA, OSD or ARO, read [docs/platforms.md](platforms.md) first. It affects which metric you can scale on.

The commands are for a Linux shell. On macOS, use `sed -i ''` in place of `sed -i`.

These variables are used all the way through. Set them again in every new terminal:

```bash
HUB=<hub context>            # from: oc config get-contexts
BURST=<burst cluster context>
PRIMARY_NAME=<primary>       # ManagedCluster names in ACM, local-cluster if it's the hub
BURST_NAME=<burst>
APP=burst-demo               # ApplicationSet, namespace and Deployment name
APP_HOST=app.example.com
PROM=https://prometheus.example.com
REPO=https://git.example.com/team/cluster-bursting.git
```

## 1. Prepare the repo

Argo CD deploys from Git, so the cluster only ever sees what's in your repo. The files ship with example addresses, and they have to be yours before anything is applied.

Copy this repo to your own Git server. Check the variables are set, because an empty one would blank out the files. This should print three values and no error:

```bash
echo "${REPO:?}" "${PROM:?}" "${APP_HOST:?}"
```

Then put your values in:

```bash
sed -i "s|git@github.com:naeemarsalan/ocp-hybrid-bursting.git|$REPO|" \
  apps/burst-demo-appset.yaml platform/hub/policy-burst-twin.yaml
sed -i "s|http://172.16.2.252:9090|$PROM|" platform/hub/policy-burst-twin.yaml
sed -i "s|^host:.*|host: $APP_HOST|" charts/demo-app/values.yaml
git commit -am "Set our repo, Prometheus and hostname" && git push
```

If the repo is private, Argo CD needs a [repository secret](https://argo-cd.readthedocs.io/en/stable/operator-manual/declarative-setup/#repositories) in `openshift-gitops`. A read-only deploy key is enough.

**Check:** the first command prints nothing, the second shows your values, and the third doesn't say `ahead`.

```bash
grep -rn 'naeemarsalan\|172.16' --include=*.yaml apps charts platform/hub
grep -rnE "repoURL:|prometheus.url|^host:" apps platform/hub charts/demo-app/values.yaml
git status -sb
```

## 2. Set up the hub

The hub decides which cluster is home and which one takes the overflow. You tell it with one label per cluster, so app teams never have to name a cluster.

The Placements can only see clusters in a ManagedClusterSet that's bound to `openshift-gitops`. Find the sets your clusters are in, the hub's own `local-cluster` included, and bind each one that isn't already. The hub is often in a different set, and if it's missed the policy in step 7 never runs:

```bash
oc --context $HUB get managedclusters -L cluster.open-cluster-management.io/clusterset
oc --context $HUB -n openshift-gitops get managedclustersetbinding

oc --context $HUB apply -f - <<EOF
apiVersion: cluster.open-cluster-management.io/v1beta2
kind: ManagedClusterSetBinding
metadata: { name: <set>, namespace: openshift-gitops }
spec: { clusterSet: <set> }
EOF
```

Give each cluster its role, then apply [the Placements](../platform/hub/placements.yaml):

```bash
oc --context $HUB label managedcluster $PRIMARY_NAME bursting.platform.io/role=primary
oc --context $HUB label managedcluster $BURST_NAME   bursting.platform.io/role=target
oc --context $HUB apply -f platform/hub/placements.yaml
```

Only if the hub is also your primary, apply [in-cluster-primary.yaml](../platform/hub/in-cluster-primary.yaml) as well.

**Check:** `burst-primary` lists the primary, `burst-targets` lists the burst cluster, and the GitOpsCluster says `successful`.

```bash
oc --context $HUB -n openshift-gitops get placementdecisions \
  -o custom-columns=NAME:.metadata.name,CLUSTERS:.status.decisions[*].clusterName
oc --context $HUB -n openshift-gitops get gitopscluster burst-gitops -o jsonpath='{.status.phase}{"\n"}'
```

An empty list nearly always means the binding is missing or the label is on the wrong cluster.

Settings: [ACM and Argo CD](components.md#acm-and-argo-cd).

## 3. Install KEDA on the burst cluster

KEDA is what takes the app from zero pods to many and back. The normal OpenShift autoscaler can't start from zero.

This is the [Custom Metrics Autoscaler](https://docs.redhat.com/en/documentation/openshift_container_platform/4.22/html/nodes/automatically-scaling-pods-with-the-custom-metrics-autoscaler-operator), Red Hat's build of KEDA. Remove the community operator first if it's there. The primary doesn't need it.

```bash
oc --context $BURST apply -f platform/burst-cluster/keda.yaml
oc --context $BURST -n openshift-keda get csv -w      # wait for custom-metrics-autoscaler to say Succeeded, then Ctrl-C
oc --context $BURST apply -f platform/burst-cluster/kedacontroller.yaml
```

**Check:** `keda-operator` and `keda-metrics-apiserver` are Running.

```bash
oc --context $BURST -n openshift-keda get pods
```

Settings: [KEDA](components.md#keda).

## 4. Check Prometheus

Prometheus holds the number that starts a burst. If one cluster's metrics are missing, everything still looks healthy and bursting quietly does the wrong thing.

Nothing to install. You're checking that the two series the query uses are there, from both clusters, with a `cluster` label that matches the ManagedCluster names:

```bash
q() { curl -sG "$PROM/api/v1/query" "${AUTH[@]}" --data-urlencode "query=$1"; echo; }

# only if it needs a token or has a private CA
AUTH=(-H "Authorization: Bearer $(cat ./token)" --cacert ./ca.crt)

q 'count by (cluster) (haproxy_backend_http_responses_total)'
q 'count by (cluster) (kube_deployment_spec_replicas)'
```

**Check:** both answers name both clusters, spelled as in `oc get managedclusters`.

If your Prometheus needs a token, the burst cluster needs it too. Do this for every app, in the app's own namespace:

```bash
oc --context $BURST create namespace $APP
oc --context $BURST -n $APP create secret generic burst-prometheus \
  --from-file=token=./token --from-file=ca.crt=./ca.crt
```

Then, once, add a line to [policy-burst-twin.yaml](../platform/hub/policy-burst-twin.yaml), straight after `prometheus.url` and with the same indent:

```yaml
- { name: prometheus.authSecret, value: burst-prometheus }
```

Commit that change as well, so Git matches what you apply in step 7.

Settings: [Prometheus](components.md#prometheus).

## 5. Deploy the app to the primary

Get the app working normally first. If it isn't healthy at home, bursting only gives you a second broken copy.

Only if the hub is also your primary, let Argo CD write to the app's namespace first. Its default role on the hub can't create Deployments, Services or Routes:

```bash
oc --context $HUB create namespace $APP
oc --context $HUB -n $APP create rolebinding argocd-admin --clusterrole=admin \
  --serviceaccount=openshift-gitops:openshift-gitops-argocd-application-controller
```

Then deploy it:

```bash
oc --context $HUB apply -f apps/$APP-appset.yaml
```

This is an ordinary [ApplicationSet](../apps/burst-demo-appset.yaml). There's no bursting yet.

**Check:** the Application is Synced and Healthy, and the primary's router answers 200 for the global name.

```bash
oc --context $HUB -n openshift-gitops get applications.argoproj.io | grep $APP
curl -sk -o /dev/null -w '%{http_code}\n' \
  --resolve $APP_HOST:443:<primary-router-ip> https://$APP_HOST/healthz
```

The `-k` skips the certificate check, because the demo chart uses the router's default certificate. For a real app, put a certificate for the global name on the Route and run it without `-k`.

Settings: [The app](components.md#the-app).

## 6. Configure the GSLB

The GSLB sends users to the burst site, and only while its health check passes. Set it up before the label, so the burst site is already known when the first pod starts.

Create one service for `app.example.com` with both routers as members. The burst member will be down, and that's right.

| Setting | Start with |
|---|---|
| Members | Primary router and burst router, in the same weighted pool |
| Weights | Primary capacity to burst capacity. The demo app is 20 to 60 requests/s, so 1:3 |
| Health check | HTTPS `GET /healthz` on 443, `Host` and SNI both `app.example.com`, healthy on 200 only |
| Interval | 10 s, down after 2 failures |
| TTL | 30 s |

[The GSLB section](components.md#gslb) says which of these matter most, and [docs/load-balancing.md](load-balancing.md#product-by-product) has the details for F5, Azure Traffic Manager, Route 53, Google Cloud DNS and Avi.

No GSLB to hand? Use [HAProxy](components.md#haproxy-the-open-source-option) on a host outside both clusters.

**Check:** the primary member is up and the burst member is down. With a DNS-based GSLB, the name resolves to the primary only:

```bash
dig +short $APP_HOST
```

With HAProxy the name always resolves to HAProxy itself, so look at its stats page instead, `http://<haproxy>:8404/`.

## 7. Install the burst policy

This is the automation behind the label. It watches for labelled apps and creates the burst copy for each one, so nobody writes that by hand.

```bash
oc --context $HUB apply -f platform/hub/policy-burst-twin.yaml
```

It does nothing until an ApplicationSet has the label.

**Check:** the policy is Compliant. If the state is blank, the hub wasn't selected. Its cluster set isn't bound, see step 2.

```bash
oc --context $HUB -n openshift-gitops get policy burst-twin-generator
```

## 8. Add the label

This is the only thing an app team does to turn bursting on. The optional probe then proves the wiring works, before you need it.

```bash
oc --context $HUB -n openshift-gitops label applicationset $APP bursting.platform.io/enabled=true
```

Give it a minute or two. The policy writes the twin, Argo CD syncs it to the burst cluster, KEDA takes the app to zero, and the probe runs. If you don't want the probe, [turn it off](verification.md) before you add the label.

**Check:** the twin is Synced, the ScaledObject is Ready at 0 pods, and the probe, if it's on, ends with `ALL CHECKS PASSED`.

```bash
oc --context $HUB -n openshift-gitops get applications.argoproj.io | grep $APP-burst
oc --context $BURST -n $APP get deploy,scaledobject      # 0 pods, READY True, ACTIVE False

# the probe starts after the sync, so wait for it
until oc --context $BURST -n $APP get job $APP-burst-probe >/dev/null 2>&1; do sleep 5; done
oc --context $BURST -n $APP wait --for=condition=complete job/$APP-burst-probe --timeout=10m
oc --context $BURST -n $APP logs job/$APP-burst-probe
```

The Application can say Synced and Healthy before the probe has finished, so go by the probe's own result.

If the probe fails, its last line names the broken layer:

| Last line | Look at |
|---|---|
| `FAIL 1` or `FAIL 2` | DNS, firewall or the CA, from the burst cluster to Prometheus |
| `FAIL 3` | The token. Does the Secret exist in the app's namespace? |
| `FAIL 4` | The query. Compare it with the one in [docs/scaling-signal.md](scaling-signal.md#the-query) |
| `FAIL 5` or `FAIL 6` | One cluster's metrics are missing or old. Back to step 4 |
| `FAIL 7` | KEDA. `oc describe scaledobject` says why |
| `FAIL 8` | The Route on the burst cluster, or its hostname |

[docs/verification.md](verification.md) explains each check.

## 9. Run a burst

The probe shows the parts can talk to each other. Only real load shows that the app scales out, holds steady and comes back down.

The demo app declares 10 requests/s per pod and runs 2 pods, so anything over 20 is overflow. This runs 10 requests/s, then 60, then 10 again:

```bash
python3 scripts/loadgen.py http://$APP_HOST/ $APP_HOST 10:150 60:420 10:540
```

It takes about 18 minutes. Watch the burst cluster from a second terminal while it runs:

```bash
watch -n5 "oc --context $BURST -n $APP get deploy,hpa"
```

With a DNS-based GSLB, one load generator sits behind one resolver and will mostly hit one site. Run it from several places that use different resolvers, and add the results up.

**Check:**

| When | You should see |
|---|---|
| At 10 requests/s | 0 burst pods, everything on the primary |
| A minute or two after 60 starts | 4 burst pods, the GSLB member up, both sites answering |
| While 60 holds | The pod count stays at 4. This is the one that proves the design |
| A few minutes after the drop to 10 | 0 pods, member down, primary only. Expect [a few seconds of errors](load-balancing.md#the-gap-when-the-last-pod-goes) as the last pod goes |

[docs/poc-plan.md](poc-plan.md) has the full test list.

## Your own app

The demo app proves the platform. These are the things that change when the app is real.

1. Check it against [the contract](../README.md#the-contract).
2. Load test one pod and set `bursting.platform.io/rps-per-pod` to what it handles inside your latency target.
3. Set `bursting.platform.io/max-replicas` to what the burst cluster can hold.
4. Put any Secret or ConfigMap that isn't in the chart on the burst cluster. The twin only brings what's in the chart.
5. Copy `apps/burst-demo-appset.yaml` to `apps/<app>-appset.yaml`. Change the ApplicationSet name, the template name, the namespace, `releaseName`, the repo and path, and the two annotations.
6. If the Deployment or the Route isn't named after the ApplicationSet, add the `bursting.platform.io/target` and `bursting.platform.io/route` annotations.
7. Set `APP` and `APP_HOST` to the new names and repeat steps 5, 6, 8 and 9. If Prometheus needs a token, create the Secret from step 4 in the new namespace too.

To try it with a second copy of the demo app, keep the repo and path and add `- { name: host, value: <hostname> }` under `helm.parameters`.

## Turning it off

For one app, remove the label. Everything Argo CD created on the burst cluster is pruned. The namespace stays, and so does anything you made by hand, such as the token Secret:

```bash
oc --context $HUB -n openshift-gitops label applicationset $APP bursting.platform.io/enabled-
```

To remove the lot, see [Tear down](lab.md#tear-down).
