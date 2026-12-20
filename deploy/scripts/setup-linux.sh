#!/usr/bin/env bash
# StreamExtractor - one-shot k3s + Argo CD + monitoring setup for Linux.
#
#   1. Installs k3s (single node) unless --skip-k3s
#   2. Installs Helm if missing
#   3. Installs Argo CD with Helm (deploy/argocd/argocd-values.yaml)
#   4. Creates secrets that must never live in Git (Grafana admin, optional repo token)
#   5. Applies the root "app of apps"; Argo CD then deploys everything from Git:
#      StreamExtractor, kube-prometheus-stack, Loki and Alloy
#
# Usage (from a clone of the repo):  ./deploy/scripts/setup-linux.sh [options]
#   --skip-k3s            Use the cluster in $KUBECONFIG instead of installing k3s
#   --repo URL            Git repo Argo CD syncs from (default: this clone's origin)
#   --revision REF        Branch/tag to sync (default: main)
#   --git-token TOKEN     Access token if the repo is private
#   --host HOSTNAME       Serve the app only on this hostname (default: any host)
#   --local-image         Build the image locally and import it into k3s (no registry)
#   --no-logs             Skip Loki + Alloy (saves ~400Mi RAM)
#   --timeout SECONDS     Max wait for everything to become healthy (default: 900)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

SKIP_K3S=false
REPO_URL=""
REVISION="main"
GIT_TOKEN=""
APP_HOST=""
LOCAL_IMAGE=false
LOGS=true
TIMEOUT=900

while [[ $# -gt 0 ]]; do
  case "$1" in
    --skip-k3s) SKIP_K3S=true ;;
    --repo) REPO_URL="$2"; shift ;;
    --revision) REVISION="$2"; shift ;;
    --git-token) GIT_TOKEN="$2"; shift ;;
    --host) APP_HOST="$2"; shift ;;
    --local-image) LOCAL_IMAGE=true ;;
    --no-logs) LOGS=false ;;
    --timeout) TIMEOUT="$2"; shift ;;
    -h|--help) sed -n '2,21p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option: $1 (see --help)" >&2; exit 1 ;;
  esac
  shift
done

log()  { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33mWARN:\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31mERROR:\033[0m %s\n' "$*" >&2; exit 1; }
need() { command -v "$1" >/dev/null 2>&1; }

ensure_hosts_entry() {
  local host="$1"
  if [[ -z "$host" || "$host" == "localhost" || "$host" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    return 0
  fi
  if ! grep -qE "^[[:space:]]*127\.0\.0\.1[[:space:]]+([^#]*[[:space:]])?${host//./\\.}([[:space:]]|#|\$)" /etc/hosts 2>/dev/null; then
    log "Adding '${host}' to /etc/hosts (127.0.0.1)"
    if [[ -n "$SUDO" ]]; then
      echo "127.0.0.1 ${host}" | $SUDO tee -a /etc/hosts >/dev/null 2>&1 || warn "Could not write to /etc/hosts. Add manually: 127.0.0.1 ${host}"
    elif [[ -w /etc/hosts ]]; then
      echo "127.0.0.1 ${host}" >> /etc/hosts 2>/dev/null || warn "Could not write to /etc/hosts. Add manually: 127.0.0.1 ${host}"
    else
      warn "Could not update /etc/hosts automatically. Please add manually: 127.0.0.1 ${host}"
    fi
  fi
}

SUDO=""
if [[ $EUID -ne 0 ]]; then
  if need sudo; then SUDO="sudo"; elif ! $SKIP_K3S; then die "Run as root (or install sudo) to install k3s."; fi
fi

# Default repo URL: this clone's origin, normalised to https.
if [[ -z "$REPO_URL" ]]; then
  REPO_URL="$(git -C "$REPO_ROOT" remote get-url origin 2>/dev/null || true)"
  REPO_URL="${REPO_URL/git@github.com:/https://github.com/}"
  [[ -n "$REPO_URL" ]] || REPO_URL="https://github.com/sidharthhhh/stremextractor.git"
fi
[[ "$REPO_URL" == *.git ]] || REPO_URL="$REPO_URL.git"

# ---------------------------------------------------------------- k3s
if ! $SKIP_K3S; then
  if need k3s; then
    log "k3s already installed: $(k3s --version | head -1)"
  else
    log "Installing k3s"
    curl -sfL https://get.k3s.io | $SUDO env INSTALL_K3S_EXEC="--write-kubeconfig-mode 644" sh -
  fi
  export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
fi

need kubectl || die "kubectl not found. k3s installs it automatically; otherwise install it first."
kubectl cluster-info >/dev/null 2>&1 || die "Cannot reach the cluster (KUBECONFIG=${KUBECONFIG:-~/.kube/config})."

log "Waiting for node(s) to be Ready"
kubectl wait --for=condition=Ready nodes --all --timeout=180s >/dev/null

# ---------------------------------------------------------------- helm
if ! need helm; then
  log "Installing Helm"
  curl -fsSL https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | $SUDO bash
fi

# ---------------------------------------------------------------- app overrides
# Rendered under root-app valuesObject.streamextractor.values (12-space indent).
APP_VALUES=""
if $LOCAL_IMAGE; then
  need docker || die "--local-image needs Docker to build the image."
  log "Building image streamextractor:local"
  docker build -t streamextractor:local "$REPO_ROOT"
  log "Importing image into k3s"
  docker save streamextractor:local | $SUDO k3s ctr images import -
  APP_VALUES+="            image:
              repository: docker.io/library/streamextractor
              tag: local
              pullPolicy: Never
"
fi
if [[ -n "$APP_HOST" ]]; then
  APP_VALUES+="            ingress:
              host: \"$APP_HOST\"
"
fi
[[ -n "$APP_VALUES" ]] || APP_VALUES="            {}
"

# ---------------------------------------------------------------- Argo CD
ARGOCD_CHART_VERSION="$(awk '/^  argocd:/{f=1} f&&/version:/{print $2; exit}' "$REPO_ROOT/deploy/argocd/apps/values.yaml")"
log "Installing Argo CD (chart $ARGOCD_CHART_VERSION)"
helm repo add argo https://argoproj.github.io/argo-helm >/dev/null 2>&1 || true
helm repo update argo >/dev/null
helm upgrade --install argocd argo/argo-cd \
  --namespace argocd --create-namespace \
  --version "$ARGOCD_CHART_VERSION" \
  -f "$REPO_ROOT/deploy/argocd/argocd-values.yaml" \
  --wait --timeout 10m

# ---------------------------------------------------------------- secrets (never in Git)
kubectl create namespace monitoring --dry-run=client -o yaml | kubectl apply -f - >/dev/null
if ! kubectl -n monitoring get secret grafana-admin >/dev/null 2>&1; then
  log "Creating Grafana admin secret"
  kubectl -n monitoring create secret generic grafana-admin \
    --from-literal=admin-user=admin \
    --from-literal=admin-password="$(head -c 32 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 20)" >/dev/null
fi

if [[ -n "$GIT_TOKEN" ]]; then
  log "Registering private repository credentials with Argo CD"
  kubectl -n argocd create secret generic repo-streamextractor \
    --from-literal=type=git \
    --from-literal=url="$REPO_URL" \
    --from-literal=username=git \
    --from-literal=password="$GIT_TOKEN" \
    --dry-run=client -o yaml \
    | kubectl label --local -f - argocd.argoproj.io/secret-type=repository -o yaml \
    | kubectl apply -f - >/dev/null
fi

# ---------------------------------------------------------------- root app
log "Applying root application ($REPO_URL @ $REVISION)"
kubectl apply -f - <<EOF
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: root
  namespace: argocd
  finalizers:
    - resources-finalizer.argocd.argoproj.io
spec:
  project: default
  source:
    repoURL: $REPO_URL
    targetRevision: $REVISION
    path: deploy/argocd/apps
    helm:
      valuesObject:
        repoURL: $REPO_URL
        targetRevision: $REVISION
        monitoring:
          logs: $LOGS
        streamextractor:
          values:
${APP_VALUES%$'\n'}
  destination:
    server: https://kubernetes.default.svc
    namespace: argocd
  syncPolicy:
    automated:
      prune: true
      selfHeal: true
EOF

# ---------------------------------------------------------------- wait
log "Waiting for Argo CD to sync everything (up to ${TIMEOUT}s; the first run pulls many images)"
deadline=$((SECONDS + TIMEOUT))
# Give Argo CD time to notice the (possibly changed) root app before trusting old statuses,
# and require two consecutive all-healthy checks.
sleep 20
healthy_streak=0
while :; do
  status="$(kubectl -n argocd get applications.argoproj.io \
    -o jsonpath='{range .items[*]}{.metadata.name}={.status.sync.status}/{.status.health.status}{"\n"}{end}' 2>/dev/null || true)"
  total=$(grep -c '=' <<<"$status" || true)
  ok=$(grep -c '=Synced/Healthy' <<<"$status" || true)
  if [[ $total -gt 1 && $ok -eq $total ]]; then
    healthy_streak=$((healthy_streak + 1))
    (( healthy_streak >= 2 )) && break
  else
    healthy_streak=0
  fi
  if (( SECONDS >= deadline )); then
    warn "Timed out waiting. Inspect with: kubectl -n argocd get applications"
    break
  fi
  printf '   %s/%s applications synced and healthy\r' "$ok" "$total"
  sleep 10
done
echo
kubectl -n argocd get applications.argoproj.io

# ---------------------------------------------------------------- summary
ensure_hosts_entry "streamextractor.local"
if [[ -n "$APP_HOST" ]]; then ensure_hosts_entry "$APP_HOST"; fi

DISPLAY_HOST="${APP_HOST:-localhost}"
BASE="http://${DISPLAY_HOST}"
APP_URL="${BASE}/"
ARGOCD_PASSWORD="$(kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' 2>/dev/null | base64 -d || true)"
GRAFANA_PASSWORD="$(kubectl -n monitoring get secret grafana-admin -o jsonpath='{.data.admin-password}' | base64 -d)"

cat <<EOF

=====================================================================
 StreamExtractor   $APP_URL  (or http://streamextractor.local/)
 Argo CD           $BASE/argocd  (or http://streamextractor.local/argocd)     user: admin  password: ${ARGOCD_PASSWORD:-<already rotated>}
 Grafana           $BASE/grafana  (or http://streamextractor.local/grafana)    user: admin  password: $GRAFANA_PASSWORD
 Prometheus        kubectl -n monitoring port-forward svc/kube-prometheus-stack-prometheus 9090
=====================================================================
 kubectl:  export KUBECONFIG=${KUBECONFIG:-~/.kube/config}
EOF
