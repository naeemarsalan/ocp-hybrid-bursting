{{/*
OpenShift runs two Prometheus replicas and each exports its own copy,
told apart by the prometheus_replica label. "max without" collapses them so
demand and capacity are not counted twice.
*/}}
{{/* The one query. Used by the ScaledObject and by the probe. */}}
{{- define "burst-kit.query" -}}
clamp_min(sum(max without (prometheus_replica) (rate(haproxy_backend_http_responses_total{exported_namespace="{{ .Release.Namespace }}",route="{{ .Values.route }}"}[{{ .Values.window }}]))) - (sum(max without (prometheus_replica) (kube_deployment_spec_replicas{namespace="{{ .Release.Namespace }}",deployment="{{ .Values.target }}",cluster!="{{ .Values.cluster }}"})) or vector(0)) * {{ .Values.rpsPerPod }}, 0)
{{- end -}}
{{- define "burst-kit.demand" -}}
haproxy_backend_http_responses_total{exported_namespace="{{ .Release.Namespace }}",route="{{ .Values.route }}"}
{{- end -}}
