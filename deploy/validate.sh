#!/usr/bin/env bash
# Checks all files of this folder without a cluster. CI runs the same script.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
cd "$ROOT/deploy"
PROMTOOL_IMAGE=prom/prometheus:v3.17.0

say "Kubernetes files match the official schemas"
for d in base monitoring; do kubectl kustomize "$d" | kubeconform -strict -summary -kubernetes-version 1.37.0; done

say "Our own rules"
kubectl kustomize base > "${TMPDIR:-/tmp}/medroute-rendered.yaml"
"${PYTHON:-python3}" check_manifests.py "${TMPDIR:-/tmp}/medroute-rendered.yaml"

say "Alert rules: syntax and unit tests"
# The files go in through a pipe, because mounting a folder below ~/Downloads can hang on a Mac (DECISIONS.md, 11)
tar -C monitoring -cf - alerts.yaml alerts_test.yaml | docker run --rm -i --network none --entrypoint sh "$PROMTOOL_IMAGE" -c \
  'cd /tmp && tar xf - && promtool check rules alerts.yaml && promtool test rules alerts_test.yaml'

say "Dashboard and scripts"
python3 -m json.tool monitoring/dashboard.json >/dev/null && echo "dashboard.json is valid JSON"
for f in ./*.sh; do bash -n "$f"; done && echo "scripts have no syntax error"
echo; echo "All checks passed"
