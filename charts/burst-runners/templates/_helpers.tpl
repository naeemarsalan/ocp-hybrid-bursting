{{/*
1 when every runner of the scale set has been busy for the whole fullFor
window, otherwise 0, times the number of burst runners. OpenShift runs two
Prometheus replicas that each export a copy, so max() folds them into one.
*/}}
{{- define "burst-runners.query" -}}
{{- $sel := printf "name=\"%s\"" .Values.scaleSetName -}}
min_over_time((max(gha_busy_runners{ {{- $sel -}} }) >= bool max(gha_max_runners{ {{- $sel -}} }))[{{ .Values.fullFor }}:15s]) * {{ int .Values.burstRunners }}
{{- end }}
