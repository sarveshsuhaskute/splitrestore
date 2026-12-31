# Shared by all scripts in this folder. Every command names its cluster, so a different current context cannot be hit.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CLUSTER=medroute
CONTEXT=kind-$CLUSTER
VERSION=1.0.0

k() { kubectl --context "$CONTEXT" "$@"; }
m() { k -n medroute "$@"; }
say() { printf '\n== %s\n' "$*"; }

assert_our_cluster() {
  kind get clusters 2>/dev/null | grep -qx "$CLUSTER" || { echo "The kind cluster '$CLUSTER' does not exist. Run: make platform-up"; exit 1; }
  local server
  server=$(kubectl config view -o jsonpath="{.clusters[?(@.name=='$CONTEXT')].cluster.server}")
  [[ $server == https://127.0.0.1:* ]] || { echo "Refusing to continue: $CONTEXT points to '$server', not to this computer"; exit 1; }
}
