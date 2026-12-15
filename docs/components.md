# Component settings

What to set on each component, and how much it matters. Use it with [the deployment guide](deploy.md).

- **Required**: bursting doesn't work, or breaks production, without it.
- **Important**: it works without it, but you'll regret it under load or during a failure.
- **Nice to have**: worth doing once the rest is solid.

| Component | Options | Default here |
|---|---|---|
| [GSLB](#gslb) | F5 BIG-IP DNS, Azure Traffic Manager, Route 53, Google Cloud DNS, Avi, or open source | [HAProxy](#haproxy-the-open-source-option) |
| [Prometheus](#prometheus) | Any Prometheus-compatible query API, such as Thanos or Mimir | Plain Prometheus |
| [KEDA](#keda) | Custom Metrics Autoscaler, or upstream KEDA | Custom Metrics Autoscaler |
| [ACM and Argo CD](#acm-and-argo-cd) | ACM with OpenShift GitOps, or upstream Open Cluster Management with Argo CD | ACM with OpenShift GitOps |
| [Burst cluster nodes](#burst-cluster-nodes) | Fixed headroom, node autoscaling, or both | Depends on [the platform](platforms.md#nodes-on-the-burst-cluster) |

## GSLB

It decides which site users reach. It's the one component that can send production traffic to a cluster with no pods, so the health check matters more than anything else here.

| Setting | Value | Level | Why |
|---|---|---|---|
| Members | Both routers in one weighted pool | Required | With priority to the burst site, the first burst pod gets all of production |
| Health check | HTTPS `GET /healthz` on port 443 of each router | Required | A TCP check passes with zero pods, because the router is always listening |
| `Host` header and SNI | Both set to the global name | Required | The router picks the Route by name. Without them it answers 503 from a healthy site |
| Reachability | The prober can reach both routers | Required | Cloud health checkers come from the internet and can't see private ingress |
| Healthy status | 200 only, if the product allows it | Important | A redirect comes from the router and says nothing about your pods |
| Weights | Primary capacity to burst capacity at `max-replicas` | Important | Equal weights can push the primary past what it can take. [How to size them](load-balancing.md#sizing-the-weights) |
| Check interval | 10 s, down after 2 failures | Important | This is how long users are sent to a site with no pods |
| TTL | 30 s or less | Important | Cached answers outlive the health check |
| All members down | Know what it answers | Important | Several products answer with every site, including the empty one. [Fail open](load-balancing.md#product-by-product) |
| Session persistence | Off | Important | It keeps users on a site that's going away, and the app is stateless anyway |
| Last-resort record | Primary at weight 0, where supported | Nice to have | Gives Route 53 and Cloud DNS something better to fall back to |
| Automation | Terraform or Ansible per app | Nice to have | Otherwise every new app is a ticket |
| Alert on member state | Burst member up for longer than expected | Nice to have | A burst nobody noticed is a bill |

The setting names for each product are in [Product by product](load-balancing.md#product-by-product).

### HAProxy, the open source option

Good for proving the design, and fine to keep if one load balancer in the request path suits you. The config is [haproxy-burst.cfg](../platform/haproxy/haproxy-burst.cfg):

| Line | Change it to | Level |
|---|---|---|
| `bind` | The address `app.example.com` resolves to | Required |
| `server onprem`, `server burst` | Your two router addresses | Required |
| `hdr Host`, `sni`, `check-sni` | The global name, in all three | Required |
| `http-check expect status 200` | Keep it | Required |
| `weight` | By capacity. The file ships with 1 and 1 | Important |
| `inter 5s fall 2 rise 2` | Keep it, or go slower if the routers are far away | Important |
| `ssl verify none` | `ssl verify required ca-file <ca>` | Important |
| `bind` on 443 with a certificate | Add it. The file only listens on 80 | Important |
| A second instance with keepalived | Add it. On its own this is a single point of failure | Important |
| `listen stats` | Restrict who can reach it | Nice to have |

To run it, copy the config to `/etc/haproxy-burst/` and [the unit](../platform/haproxy/haproxy-burst.service) to `/etc/systemd/system/`, then `systemctl enable --now haproxy-burst`.

The file serves one app. For each extra app, add a backend with its own `hdr Host`, `sni` and `check-sni`, and send traffic to it by name:

```
use_backend app-x if { hdr(host) -i app-x.example.com }
```

Without that, a second app follows the first one's health check.

### Open source with DNS

Two options if you want real GSLB behaviour. Neither is set up in this repo, so treat them as a starting point:

| Option | What fits | Check first |
|---|---|---|
| [PowerDNS Lua records](https://doc.powerdns.com/authoritative/lua-records/functions.html) | `ifurlup` does an HTTP check and only answers with addresses that are up | `pickwrandom` has weights but no health check. Getting both in one record needs some Lua |
| [k8gb](https://www.k8gb.io/latest/intro/) | Runs on the clusters. Has a `weightRoundRobin` strategy | It works from Ingress, Gateway API or Services, and OpenShift Routes aren't on its list |

## Prometheus

It supplies the one number KEDA scales on. Missing or late data means no burst, or the wrong size of burst.

| Setting | Value | Level | Why |
|---|---|---|---|
| Address | `prometheus.url` in [the policy](../platform/hub/policy-burst-twin.yaml) | Required | KEDA and the probe both query it |
| Series | `haproxy_backend_http_responses_total` from both clusters, `kube_deployment_spec_replicas` from the primary | Required | They're the query |
| `cluster` label | The ACM ManagedCluster name | Required | It keeps the burst copy out of the capacity figure |
| Reachable from the burst cluster | From the app's namespace and from `openshift-keda` | Required | The probe tests the first, KEDA uses the second |
| Sample age | Well under 2 minutes | Required | The rate window is 2 minutes and the probe fails on anything older |
| TLS and a read-only token | `prometheus.authSecret` in the policy | Important | It holds traffic figures for every app. [How to add it](deploy.md#4-check-prometheus) |
| Availability | More than one replica, outside both clusters | Important | No Prometheus means no new bursts |
| Scrape interval | 30 s or less | Important | The rate needs about four samples in its window |
| Duplicate series | Leave `prometheus_replica` in place, or deduplicate at the receiver | Important | The query collapses it. If your replicas are told apart by another label, change the query or demand doubles |
| Probe alert, if you keep the probe | Age of the last good run | Nice to have | Tells you bursting broke before you need it. [The query](verification.md#when-it-runs) |
| Retention | A few weeks | Nice to have | Bursting needs minutes. You'll want the history for sizing |

## KEDA

The ones starting `bursting.platform.io/` are annotations on the ApplicationSet. The rest are in [charts/burst-kit/values.yaml](../charts/burst-kit/values.yaml) and apply to every app.

| Setting | Default | Level | Why |
|---|---|---|---|
| `bursting.platform.io/rps-per-pod` | 50 | Required | Sets both when bursting starts and how many pods run. Take it from a load test |
| `bursting.platform.io/max-replicas` | 10 | Required | Your cost ceiling. Keep it inside what the burst cluster can hold |
| `cooldownPeriod` | 120 s | Important | The least time after demand ends before KEDA goes to zero. Longer rides out a dip, shorter costs less |
| `fallbackReplicas` | 0 | Important | What happens if Prometheus goes away mid-burst. 0 drops the burst copy, any other number holds it there |
| `bursting.platform.io/target`, `/route` and `/host` | The ApplicationSet's name, and the Route's own host | Required if the names differ | They tell KEDA which Deployment to scale and which Route to count |
| HPA scale-down | 120 s wait, then half the pods a minute | Nice to have | Set in [scaledobject.yaml](../charts/burst-kit/templates/scaledobject.yaml). Slower avoids bouncing on uneven load |
| `window` | 2m | Important | Shorter reacts sooner and is jumpier |
| `activationThreshold` | 1 | Nice to have | Raise it if you get one-pod bursts you don't want |
| `bursting.platform.io/probe` | on | Nice to have | An annotation. Checks the wiring after each sync and every 10 minutes. [What it covers](verification.md) |
| `probe.image` | `ose-cli` from registry.redhat.io | Required if the probe is on | The burst cluster has to be able to pull it |
| `pollingInterval` | 15 s | Nice to have | Only matters for the first pod |

## ACM and Argo CD

They turn the label into a running copy on the right cluster. They're only needed to deploy and change things, not while a burst is running.

| Setting | Value | Level | Why |
|---|---|---|---|
| ManagedClusterSetBinding | Every set in use, the hub's included, bound to `openshift-gitops` | Required | Without it the Placements select nothing and don't say why |
| Hub manages itself | `local-cluster` present, with the policy add-ons | Required | The policy that creates the burst copy runs on the hub |
| Hub on its own cluster | Separate from the primary | Important | If they share a cluster, losing the primary means losing the hub too. [What changes](deploy.md#where-the-hub-sits) |
| Role labels | One `primary`, one `target` | Required | Two targets would each size for the whole overflow |
| Argo CD permissions on the hub | `admin` on the app's namespace | Required if the hub is the primary | Its default role there can't create Deployments, Services or Routes. [How](deploy.md#5-deploy-the-app-to-the-primary) |
| Repository access | Argo CD can read the app repo and this one | Required | The twin uses both |
| Placement tolerations | `unreachable` and `unavailable`, already in the file | Important | Without them, a short loss of contact with the hub deletes the app. [It happened](lab.md#when-the-burst-cluster-dropped-off-the-hub) |
| `targetRevision` for `burst-kit` | A tag, not `main` | Important | Every push to `main` goes to every bursting app at once |
| Argo CD project | Its own AppProject, limited to the bursting clusters | Nice to have | The demo uses `default`, which allows everything |
| KEDA install | An ACM policy for clusters with `role=target` | Nice to have | A new burst cluster then needs only a label |
| Cluster set | A dedicated one for bursting | Nice to have | Limits what the Placements can ever select |

## The app

The burst copy is the same chart on a different cluster, so anything the app quietly relies on at home has to exist there too.

| Setting | Value | Level | Why |
|---|---|---|---|
| Route host | The global name, the same on both clusters | Required | Both routers have to answer for it |
| `/healthz` | 200 when the pod can serve | Required | The GSLB uses it, and so does the probe |
| `helm.releaseName` | Set, if the chart names things after the release | Required | Otherwise the names differ between clusters and the query finds nothing |
| Image | Pullable from the burst cluster | Required | A registry only the primary can reach is found out mid-burst |
| Secrets and config | On the burst cluster before the label | Required | The twin only brings what's in the chart |
| Readiness probe | On the Deployment | Important | Without one, the router sends traffic to a pod that's still starting |
| Certificate | For the global name, on both Routes | Required for HTTPS users | The GSLB sends users straight to either router |
| Resource requests | Set from the load test | Important | The scheduler and the node autoscaler both work from them |
| Clean shutdown | Finish open requests on SIGTERM | Important | Pods leave at every scale-in, not only at the end |
| Small image | As small as you can | Nice to have | It's most of the cold start |

## Burst cluster nodes

KEDA only asks for pods. If there's nowhere to put them, the burst waits for a new node.

| Setting | Value | Level | Why |
|---|---|---|---|
| Room for the first pods | Spare capacity for one or two | Important | A new worker takes minutes, and the primary carries the overload until then |
| Node autoscaling | On, with a maximum that fits `max-replicas` | Important | Otherwise the rest sit in Pending. [How, per platform](platforms.md#nodes-on-the-burst-cluster) |
| Cloud quota | Checked against that maximum | Important | The autoscaler asks for machines you can't have and nothing tells you |
| Dedicated pool | Tainted, scaling from zero where supported | Nice to have | Cheapest when idle, but the app chart needs the toleration |
