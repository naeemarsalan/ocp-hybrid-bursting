{{/*
1 when every runner of the primary's scale set has been busy for the whole
fullFor window, otherwise 0. OpenShift runs two Prometheus replicas that each
export a copy, so max() folds them into one.
*/}}
{{- define "burst-gate.query" -}}
{{- $sel := printf "name=\"%s\"" .Values.scaleSetName -}}
min_over_time((max(gha_busy_runners{ {{- $sel -}} }) >= bool max(gha_max_runners{ {{- $sel -}} }))[{{ .Values.fullFor }}:15s])
{{- end }}
