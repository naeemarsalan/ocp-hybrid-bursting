# Running this on self-managed OpenShift, ROSA, OSD and ARO

The architecture is the same everywhere. A cluster can be the primary, the burst target, or both for different apps, and the roles are just labels on the ManagedCluster. What differs between platforms is who is allowed to touch what.

The reference build is two self-managed clusters. The hosted columns come from the docs listed at the bottom, so check them against your version.

## The short version

Most of it is the same everywhere. The differences are in metrics and in how nodes are added.

| | Self-managed OCP | ROSA HCP | ROSA Classic | OSD | ARO |
|---|---|---|---|---|---|
| Import into ACM, sync from Argo CD | Yes | Yes | Yes | Yes | Yes |
| Scale on router metrics | Yes | Yes | No | No | Yes |
| Scale on the app's own counter | Yes | Yes | Yes | Yes | Yes |
| Custom Metrics Autoscaler | Yes | Yes | Yes | Yes. On non-CCS clusters you have to request cluster-admin | Yes |
| Adding nodes | ClusterAutoscaler + MachineAutoscaler, where there's a Machine API | Machine pool autoscaling | Machine pool autoscaling | Machine pool autoscaling | ClusterAutoscaler + MachineAutoscaler |

## Which metric you scale on

The default signal is `haproxy_backend_http_responses_total`, the router's own count of responses per Route. I like it because the app doesn't have to do anything. The design assumes your Prometheus already has it from both clusters.

On some hosted services it won't. It's a platform metric, and on ROSA Classic and OSD the docs say not to change the platform monitoring stack, so you can't send it anywhere. ARO with hosted control planes is in preview, and Microsoft's metrics guide for it only covers user workload metrics. Check the current docs for your service before you plan around this.

There you scale on the app's own request counter. Three things change:

1. **Both clusters need the same counter.** You're summing across clusters, so if one side is on ROSA Classic, use the app counter on both.
2. **The primary's replica count needs another route.** `kube_deployment_spec_replicas` is a platform metric too. If the primary is the restricted one, put its capacity in the query as a number.
3. **The probe can't expect the burst cluster to be reporting.** A Route exists at zero pods, an app counter doesn't. Checks 5 and 6 have to settle for the primary, which means the burst side's metrics aren't proven until the first real burst.

`burst-kit` only does the router version today. The query lives in one helper, [charts/burst-kit/templates/_helpers.tpl](../charts/burst-kit/templates/_helpers.tpl), and the app-counter version is:

```promql
clamp_min(
  sum(max without (prometheus_replica) (rate(http_requests_total{namespace="app-x"}[2m])))
  - 200          # primary capacity: 4 replicas x 50 rps
, 0)
```

## Nodes on the burst cluster

KEDA only makes pods. If they don't fit, something has to add a worker, and that's where the minutes go.

**Self-managed and ARO** use the same pair of objects. You need both. The MachineAutoscaler sets the range per MachineSet, the ClusterAutoscaler does the scaling:

```yaml
apiVersion: autoscaling.openshift.io/v1
kind: ClusterAutoscaler
metadata: { name: default }
spec:
  resourceLimits: { maxNodesTotal: 12 }
  scaleDown: { enabled: true, delayAfterAdd: 10m, unneededTime: 5m }
---
apiVersion: autoscaling.openshift.io/v1beta1
kind: MachineAutoscaler
metadata: { name: burst, namespace: openshift-machine-api }
spec:
  minReplicas: 1
  maxReplicas: 6
  scaleTargetRef: { apiVersion: machine.openshift.io/v1beta1, kind: MachineSet, name: <machineset> }
```

`maxNodesTotal` counts control plane nodes as well, so leave room for them. Check your cloud quota too, because the autoscaler will ask for machines you can't have and the pods will sit in Pending.

**ROSA** does it on the machine pool:

```bash
rosa edit machinepool --cluster=<cluster> <pool> --enable-autoscaling --min-replicas=2 --max-replicas=6
```

On ROSA HCP a dedicated pool can idle at zero, which is the cheapest shape for this. There are two catches. Red Hat's guide says you can't set a zero minimum through the `rosa` CLI or the console, only through the OCM API or Terraform, and the cluster always needs two untainted workers. So the burst pool gets a taint, and the app chart needs the matching toleration, which is the one place "the app chart is untouched" stops being true.

**OSD** has machine pool autoscaling as well, through OpenShift Cluster Manager.

## Ingress

The Route on each cluster uses the global hostname, `app.example.com`, not `*.apps.<cluster>`. Each cluster's router then has to present a certificate for that name. Put it on the Route with `spec.tls.certificate`, or let cert-manager do it.

What your GSLB can reach matters more than which service you picked. A cloud provider's health checkers come from the public internet. If the burst cluster was created with private ingress, they can't see it and you need a prober that lives on your network. On ARO, ingress visibility is chosen when you create the cluster, so decide this first.

## Sources

- ARO with hosted control planes, forwarding metrics: https://learn.microsoft.com/en-us/azure/openshift/howto-forward-metrics-azure-monitor
- OSD, configuring the monitoring stack: https://docs.redhat.com/en/documentation/openshift_dedicated/4/html/monitoring/configuring-the-monitoring-stack
- ROSA, configuring the monitoring stack: https://docs.openshift.com/rosa/observability/monitoring/configuring-the-monitoring-stack.html
- Custom Metrics Autoscaler on OpenShift Dedicated: https://docs.redhat.com/en/documentation/openshift_dedicated/4/html/nodes/automatically-scaling-pods-with-the-custom-metrics-autoscaler-operator
- ROSA, autoscaling machine pools: https://docs.openshift.com/rosa/rosa_cluster_admin/rosa_nodes/rosa-nodes-about-autoscaling-nodes.html
- ROSA HCP, scaling a machine pool to zero: https://cloud.redhat.com/experts/rosa/scale-to-zero/
- ClusterAutoscaler and MachineAutoscaler: https://docs.redhat.com/en/documentation/openshift_container_platform/4.21/html/machine_management/applying-autoscaling
