# The load balancer: bring your own GSLB

You almost certainly own a GSLB already, and this design doesn't ask you to replace it. It asks for one service with two members and a health check. The load balancer isn't told when a burst starts and doesn't talk to OpenShift at all. It checks `/healthz` on each site, and the burst site only answers 200 when KEDA has put a pod there.

## Why a GSLB and not a load balancer with two pools

You could put one L7 load balancer in your data centre and give it a second pool pointing at the burst cluster. You'd get exact per-request weighting and no DNS caching to worry about. You'd also send every burst request into the data centre and back out again, and the data centre would be a single point of failure for the site you're bursting to. With a GSLB the client gets an address and goes straight there, so neither site is in the other's path.

What you give up is precision. A GSLB hands out DNS answers, not requests. A weight of 1:3 means one answer in four, and a resolver with ten thousand users behind it counts once. Expect the split to be roughly right over many clients and badly wrong over a few.

## What it has to do

Any product works if it can do these seven things.

| # | Requirement | Setting | Why |
|---|---|---|---|
| 1 | Two members in one weighted pool | Primary and burst, weights sized as below | Strict priority to the burst site puts 100% of traffic on the first pod |
| 2 | Health check over HTTPS, to the member's own address | `GET /healthz`, port 443 | It has to go through the router and land on a pod. A TCP check passes with zero pods, because the router itself is always listening |
| 3 | `Host` header **and** SNI set to the global name | `app.example.com` | The router picks the Route by hostname. Get this wrong and it answers 503 from a site that's perfectly healthy |
| 4 | Healthy means 200 | Exactly 200 if the product lets you | Some products accept any 2xx or 3xx. If you check port 80 on a Route that redirects to HTTPS, the 302 comes from the router and says nothing about your pods |
| 5 | Fast enough to matter | 10 s interval, 2 failures to mark down | Sets how long users keep getting sent to a site with no pods |
| 6 | Short TTL | 30 s or less | Same reason. Some resolvers ignore very low values |
| 7 | The prober can reach both routers | Firewall, or a prober on your own network | Cloud health checkers come from the internet |

You can test 2 to 4 from any machine that can reach the burst router, before you touch the GSLB:

```bash
curl -s -o /dev/null -w '%{http_code}\n' --resolve app.example.com:443:<burst-router-ip> https://app.example.com/healthz
```

You want 503 with no pods and 200 with one. If that isn't what you get, no GSLB setting will fix it.

For which of these are essential and which can wait, see [the component settings](components.md#gslb).

## Product by product

These settings come from each vendor's docs, linked at the bottom. Check them against your version.

| Product | Weights | Health check | Watch for |
|---|---|---|---|
| **F5 BIG-IP DNS** | Ratio method on the pool, a ratio on each member | `gtm monitor https` with a send string carrying the `Host` header and a receive string matching the 200 | Both routers are generic hosts unless they sit behind BIG-IP. Leave send and receive empty and it only checks that it can connect. SNI is the monitor's `sni-server-name` property. It seems to have arrived in 16.1, so check your version has it |
| **Azure Traffic Manager** | 1 to 1000, weighted routing with external endpoints | HTTPS, custom `Host` header, 30 s interval or 10 s at extra cost, 0 to 9 tolerated failures | Won't take private IPs. Doesn't validate the certificate. All endpoints degraded means it answers as if they were all up |
| **Amazon Route 53** | 0 to 255 on weighted records | HTTPS with SNI enabled, host name set explicitly, 30 s or 10 s, 3 failures by default | Any 2xx or 3xx counts as healthy. Public checkers can't reach private addresses, so use a private endpoint health check or a CloudWatch alarm. Check by IP without a host name and it sends the IP as the `Host` |
| **Google Cloud DNS** | 0 to 1000, weighted round robin | HTTP, HTTPS or TCP against external endpoints, 30 to 300 s interval | 30 s is the fastest it goes. External checks only work in public zones, and the endpoint has to be reachable from the internet |
| **Avi (VMware)** | Ratio per member inside one GSLB pool | Data plane HTTPS monitor. Add the routers as members that aren't Avi virtual services | Pools are chosen by priority, so keep both members in the same pool. If Avi is already the ingress on both clusters, AMKO can pick up Routes by label |

Two behaviours are worth checking on whatever you use:

**Fail open.** When every member is down, Traffic Manager, Cloud DNS and Route 53 all answer as if they were up. Think about the primary failing its check for a minute while the burst copy is at zero: half your users could be sent to a site with no pods at all. Route 53 and Cloud DNS have a neat way out. They only fall back to weight 0 records when all the weighted ones are unhealthy, so a second record for the primary at weight 0 gives you a last resort that isn't the burst site. On Route 53, leave the health check off that record. If it has one and that fails too, you're back to getting everything.

**Who creates the GSLB service.** The label deploys everything on the clusters. It doesn't create the DNS name, because that's a change in a system the hub doesn't own. Do it once per app with whatever already drives your GSLB, Terraform or Ansible for most people. Both members can exist from day one, since the burst one just sits there down.

## Sizing the weights

Equal weights look harmless and usually aren't. A fixed ratio has no idea what the primary can take. These are the numbers from my own drill, where the primary is declared at 20 requests/s and the load was 60:

| Weights, primary : burst | Primary gets | Against its 20 rps | Burst gets | Pods KEDA runs | Per pod, declared 10 |
|---|---|---|---|---|---|
| 1 : 1, what I ran | 30 | 150% | 30 | 4 | 7.5 |
| 1 : 2 | 20 | 100% | 40 | 4 | 10 |
| 1 : 3 | 15 | 75% | 45 | 4 | 11.3 |

With equal weights the primary ran at one and a half times its declared capacity while the burst pods had room to spare. My sample app is nginx returning one line, so it didn't notice. Yours would.

Start from the two ceilings, primary capacity to burst capacity at `max-replicas`. Mine would be 20 to 60, so 1:3. That protects the primary all the way up to the maximum the design can serve.

It isn't free. KEDA sizes the burst copy for the overflow, but the GSLB sends it a fixed share, and the two only agree at full load. At 60 requests/s with 1:3 the burst pods run about 13% hot. Just past the threshold it's worse: at 24 requests/s the overflow is 4, which is one pod, and that pod is sent 18.

The way to close it is to size the burst copy for the share it will be sent and not for the overflow:

```promql
# 0.75 = burst weight / total weight. Non-zero only when demand is over primary capacity.
(0.75 * demand and demand > capacity) or vector(0)
```

`burst-kit` doesn't do this yet. Until it does, set `rps-per-pod` with some margin.

## The gap when the last pod goes

The GSLB only finds out the burst copy has gone after it's gone. Between the last pod terminating and the last cached DNS answer expiring, clients can be sent to a router that answers 503. The worst case is:

```
gap = check interval x failures to mark down  +  TTL
    = 10 s x 2  +  30 s
    = 50 s
```

I measured this with HAProxy, which checks every 5 seconds, takes 2 failures and has no DNS in front of it, so the formula gives 10 seconds. I kept 10 requests a second running while the burst copy scaled to zero. 56 requests failed, over about 11 seconds. That was every request sent to the burst site in that time, and half of all traffic, because the weights are equal.

They failed in two ways. 25 got no answer within the client's 5 second timeout, and the other 31 got a 503. At 5 requests a second to that site, that's about 5 seconds of hanging and then 6 of 503s. My reading is that the router was still sending to pods that had already gone until it caught up, but I only have the client's side of it.

A DNS GSLB would be worse. HAProxy is in the request path, so the first request after it marks the site down goes to the primary. A GSLB can only change the next answer it gives. Clients that already hold the burst site's address keep using it until the TTL runs out, or longer if their resolver ignores the TTL. With the settings above that's up to 50 seconds and not 11.

A `preStop` sleep doesn't close it. It might turn the hung requests into served ones, by keeping the pod alive while the router catches up, but that's untested. But once the router has dropped a terminating pod it sends it nothing, whatever the pod is still willing to serve, and the 503s start then.

What would close it is taking the site out of DNS before the pods go. KEDA gives you the window for that: when the trigger goes inactive it keeps the last pod for the whole `cooldownPeriod`, 120 seconds here. If the GSLB checked an endpoint that turned red when the trigger went inactive, and not when the pods went away, the site would drain while there was still a pod to serve the stragglers. That needs a small health responder on the burst cluster that reads the ScaledObject's `Active` condition. It isn't in this repo yet.

Without it, retries are your friend. A client or proxy that retries a 503 hides part of this. It needs a short timeout and a retry on that too, or the requests that hang still get through to the user.

## The open source version

The reference build uses HAProxy for this job. [platform/haproxy](../platform/haproxy) is one instance outside both clusters, with two weighted backends and the same health check. It's enough to run the whole bursting loop end to end. It works on requests where a GSLB works on DNS, and these are the differences that matter:

| | HAProxy | DNS-based GSLB |
|---|---|---|
| Where it sits | In the request path | In DNS only |
| Split | Exact, per request | Approximate, per DNS answer |
| Dropping a site | Next request after the check fails | After the check fails and cached answers expire |
| Adding an app | Edit a file | Your GSLB's API |

If you want the DNS behaviour and want to stay open source, k8gb and PowerDNS with Lua records are the two to look at. Neither is set up here.

[docs/poc-plan.md](poc-plan.md) has a short list of things to prove on whichever one you pick.

## Sources

- F5 BIG-IP DNS, load balancing and ratio: https://techdocs.f5.com/en-us/bigip-15-0-0/big-ip-dns-load-balancing/about-load-balancing-and-resource-availability.html
- F5, `gtm monitor https`: https://clouddocs.f5.com/cli/tmsh-reference/v16/modules/gtm/gtm_monitor_https.html
- Azure Traffic Manager, endpoint monitoring: https://learn.microsoft.com/en-us/azure/traffic-manager/traffic-manager-monitoring
- Azure Traffic Manager, routing methods and FAQ: https://learn.microsoft.com/en-us/azure/traffic-manager/traffic-manager-routing-methods and https://learn.microsoft.com/en-us/azure/traffic-manager/traffic-manager-faqs
- Route 53, health check settings: https://docs.aws.amazon.com/Route53/latest/DeveloperGuide/health-checks-creating-values.html
- Route 53, weighted routing: https://docs.aws.amazon.com/Route53/latest/DeveloperGuide/routing-policy-weighted.html
- Google Cloud DNS, routing policies and health checks: https://docs.cloud.google.com/dns/docs/routing-policies-overview
- Avi, GSLB service and pool algorithms: https://docs.vmware.com/en/VMware-Avi-Load-Balancer/30.2/GSLB-Guide/GUID-FB40B786-DD19-4ED3-975B-B31898BB5C8A.html
- AMKO, selecting objects by label: https://avinetworks.github.io/avi-helm-charts/docs/AMKO/crds/gdp.html
