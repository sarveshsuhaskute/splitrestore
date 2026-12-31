#!/usr/bin/env bash
# up      creates the kind cluster and starts everything on it
# down    deletes this cluster and the images built for it, nothing else
# status  shows pods, alerts and addresses
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
cd "$ROOT"
STORES=(postgres:17.12-alpine3.25 rabbitmq:4.3.9-management-alpine chrislusf/seaweedfs:4.59)
PROMETHEUS_CHART=31.3.1
GRAFANA_CHART=15.5.4

need() { for t in "$@"; do command -v "$t" >/dev/null || { echo "Missing: $t  (brew install $t)"; exit 1; }; done; }

secret() {  # secret NAME key=value...   created once, random, never written to a file
  local name=$1; shift
  m get secret "$name" >/dev/null 2>&1 && return
  m create secret generic "$name" "${@/#/--from-literal=}" >/dev/null
  echo "created secret $name"
}

random() { openssl rand -hex 24; }

secrets() {
  if ! m get secret store-secrets >/dev/null 2>&1; then
    local pg mq; pg=$(random); mq=$(random)
    secret app-secrets "SR_PG_DSN=postgresql://medroute:$pg@postgres:5432" \
      "SR_RABBIT_URL=amqps://medroute:$mq@rabbitmq:5671/%2F" "SR_S3_KEY=$(openssl rand -hex 10)" "SR_S3_SECRET=$(random)"
    secret backup-secrets "SR_BACKUP_KEY=$(openssl rand -hex 32)"
    secret store-secrets "POSTGRES_PASSWORD=$pg" "RABBITMQ_PASSWORD=$mq"
  fi
  m get secret postgres-tls >/dev/null 2>&1 && return
  certificates
}

# The same script as in Compose makes the certificates. They pass through a temporary folder that is deleted at once.
# The function is a subshell (round brackets), so its trap ends with it, also after an error.
certificates() (
  tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
  docker run --rm --user root --network none "medroute-app:$VERSION" \
    sh -c 'python -m medroute.certs >&2 && tar -C / -cf - certs ca' | tar -C "$tmp" -xf -
  m create secret generic postgres-tls --from-file="$tmp/certs/postgres" >/dev/null
  m create secret generic rabbitmq-tls --from-file="$tmp/certs/rabbitmq" >/dev/null
  m create secret generic seaweedfs-tls --from-file="$tmp/certs/seaweedfs" >/dev/null
  m create configmap ca --from-file="$tmp/ca/ca.crt" >/dev/null
  echo "created certificates"
)

up() {
  need docker kind kubectl helm uv
  docker info >/dev/null 2>&1 || { echo "Start Docker Desktop first"; exit 1; }
  kind get clusters 2>/dev/null | grep -qx "$CLUSTER" || { say "Creating the cluster"; kind create cluster --config deploy/kind.yaml --wait 120s; }
  assert_our_cluster

  say "Images"
  make -s build/requirements.txt
  docker build -q --target app -t "medroute-app:$VERSION" -f docker/app.Dockerfile . >/dev/null
  for i in "${STORES[@]}"; do docker image inspect "$i" >/dev/null 2>&1 || docker pull -q "$i"; done
  # Copied straight into the node: no registry is needed, and nothing is downloaded twice.
  docker save "medroute-app:$VERSION" "${STORES[@]}" | docker exec -i "$CLUSTER-control-plane" ctr -n k8s.io images import --all-platforms=false - >/dev/null

  say "App and stores"
  k apply -f deploy/base/namespace.yaml >/dev/null
  secrets
  local update=; m get deployment api >/dev/null 2>&1 && update=yes
  m delete job init --ignore-not-found >/dev/null  # a finished Job cannot be changed, only replaced
  k apply -k deploy/base >/dev/null
  m wait --for=condition=complete job/init --timeout=300s
  # The image may be new under the same tag, and Kubernetes would not notice that
  [ -z "$update" ] || m rollout restart deployment/api deployment/worker deployment/checker >/dev/null
  for d in api worker checker; do m rollout status "deployment/$d" --timeout=180s; done
  m delete job first-backup --ignore-not-found >/dev/null
  m create job --from=cronjob/backup first-backup >/dev/null

  say "Prometheus and Grafana"
  k apply -k deploy/monitoring >/dev/null
  helm upgrade --install prometheus prometheus --repo https://prometheus-community.github.io/helm-charts --version "$PROMETHEUS_CHART" \
    --kube-context "$CONTEXT" -n monitoring -f deploy/monitoring/prometheus-values.yaml --wait --timeout 6m >/dev/null &
  local p1=$!
  helm upgrade --install grafana grafana --repo https://grafana-community.github.io/helm-charts --version "$GRAFANA_CHART" \
    --kube-context "$CONTEXT" -n monitoring -f deploy/monitoring/grafana-values.yaml --wait --timeout 6m >/dev/null &
  wait $p1; wait $!
  status
}

status() {
  assert_our_cluster
  k get pods -A -l 'tier!=control-plane' --field-selector metadata.namespace!=kube-system
  cat <<T

API         http://127.0.0.1:47410/status
Prometheus  http://127.0.0.1:47411/alerts
Grafana     http://127.0.0.1:47412/d/medroute
T
}

down() {
  # Names are fixed: another kind cluster or another project's image cannot match.
  kind delete cluster --name "$CLUSTER"
  docker images -q --filter "reference=medroute-app" | sort -u | xargs docker rmi -f 2>/dev/null || true
  echo "Removed the cluster with all its data, and the medroute-app images. Compose and results were not touched."
}

case "${1:-}" in up|down|status) "$1" ;; *) echo "Usage: $0 up|down|status"; exit 1 ;; esac
