<#
.SYNOPSIS
  StreamExtractor - one-shot k3s + Argo CD + monitoring setup for Windows.

.DESCRIPTION
  k3s does not run natively on Windows, so this script runs k3s inside Docker
  using k3d (or uses any cluster in your current kubectl context):

    1. Checks Docker and installs k3d / kubectl / helm with winget if missing
    2. Creates a single-node k3s cluster with k3d (unless -UseExistingCluster)
    3. Installs Argo CD with Helm (deploy/argocd/argocd-values.yaml)
    4. Creates secrets that must never live in Git (Grafana admin, optional repo token)
    5. Applies the root "app of apps"; Argo CD then deploys everything from Git:
       StreamExtractor, kube-prometheus-stack, Loki and Alloy

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File deploy\scripts\setup-windows.ps1

.EXAMPLE
  # Build the image locally instead of pulling it from GHCR
  powershell -ExecutionPolicy Bypass -File deploy\scripts\setup-windows.ps1 -LocalImage
#>
[CmdletBinding()]
param(
  [string]$ClusterName = "streamextractor",
  # Host port mapped to the cluster's ingress (80 inside the cluster).
  [int]$HttpPort = 8080,
  [switch]$UseExistingCluster,
  [string]$RepoUrl = "",
  [string]$Revision = "main",
  [string]$GitToken = "",
  [string]$AppHost = "",
  [switch]$LocalImage,
  [switch]$NoLogs,
  [int]$TimeoutSeconds = 900
)

$ErrorActionPreference = "Continue"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path

function Write-Step([string]$Message) { Write-Host "==> $Message" -ForegroundColor Cyan }
function Write-Warn([string]$Message) { Write-Host "WARN: $Message" -ForegroundColor Yellow }
function Stop-Setup([string]$Message) { Write-Host "ERROR: $Message" -ForegroundColor Red; exit 1 }
function Test-Command([string]$Name) { [bool](Get-Command $Name -ErrorAction SilentlyContinue) }

# Run a native command and abort on a non-zero exit code.
# (A simple function on purpose: $args passes flags like --port through untouched.)
function Invoke-Native {
  $exe = $args[0]
  $rest = @($args | Select-Object -Skip 1)
  & $exe @rest
  if ($LASTEXITCODE -ne 0) { Stop-Setup "'$exe $($rest -join ' ')' failed (exit $LASTEXITCODE)" }
}

# Append Machine/User PATH entries this session doesn't know yet (keeps session-only entries).
function Update-SessionPath {
  $current = $env:Path -split ';'
  $registry = ([Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
               [Environment]::GetEnvironmentVariable("Path", "User")) -split ';'
  $missing = $registry | Where-Object { $_ -and ($current -notcontains $_) }
  if ($missing) { $env:Path = ($current + $missing) -join ';' }
}

function Install-Tool([string]$Command, [string]$WingetId) {
  if (Test-Command $Command) { return }
  if (-not (Test-Command "winget")) { Stop-Setup "$Command is missing and winget is unavailable. Install $Command manually." }
  Write-Step "Installing $Command ($WingetId) with winget"
  winget install --exact --id $WingetId --silent --accept-package-agreements --accept-source-agreements | Out-Host
  Update-SessionPath
  if (-not (Test-Command $Command)) { Stop-Setup "$Command was installed but is not on PATH yet. Open a new terminal and re-run." }
}

function ConvertFrom-Base64([string]$Value) {
  [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($Value))
}

function New-RandomPassword([int]$Length = 20) {
  $chars = [char[]]"ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
  $bytes = New-Object byte[] $Length
  [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
  -join ($bytes | ForEach-Object { $chars[$_ % $chars.Length] })
}

function Ensure-HostsEntry([string]$HostName) {
  if (-not $HostName -or $HostName -eq "localhost" -or $HostName -match '^\d+\.\d+\.\d+\.\d+$') { return }
  if ($HostName -notmatch '^[a-zA-Z0-9.-]+$') { return }
  $hostsPath = "$env:SystemRoot\System32\drivers\etc\hosts"
  $hasEntry = $false
  try {
    $hostsContent = Get-Content $hostsPath -ErrorAction SilentlyContinue
    $hasEntry = [bool]($hostsContent | Where-Object { $_ -match "^\s*127\.0\.0\.1\s+([^#]*\s)?$([regex]::Escape($HostName))(\s|#|$)" })
  } catch {}

  if (-not $hasEntry) {
    $entry = "127.0.0.1 $HostName"
    try {
      $existing = Get-Content $hostsPath -Raw -ErrorAction Stop
      $prefix = if ($existing -and -not $existing.EndsWith("`n")) { [Environment]::NewLine } else { "" }
      Add-Content -Path $hostsPath -Value "$prefix$entry" -ErrorAction Stop
      Write-Step "Added '$entry' to $hostsPath"
      return
    } catch {
      try {
        Write-Step "Requesting elevation to add '$HostName' to $hostsPath..."
        $psScript = "`$p='$hostsPath'; `$r=Get-Content `$p -Raw -ErrorAction SilentlyContinue; `$nl=if(`$r -and -not `$r.EndsWith(`"`n`")){[Environment]::NewLine}else{''}; Add-Content -Path `$p -Value (`$nl + '$entry')"
        $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($psScript))
        $p = Start-Process powershell -Verb RunAs -ArgumentList "-NoProfile -EncodedCommand $encoded" -PassThru -Wait
        if ($p.ExitCode -eq 0) {
          Write-Step "Added '$entry' to $hostsPath via elevated prompt."
          return
        }
      } catch {}
    }
    Write-Warn "Could not update $hostsPath automatically.`n      To access via $HostName, run this in an Administrator PowerShell:`n      Add-Content -Path `"$hostsPath`" -Value `"$entry`"`n      (Alternatively, access directly via http://localhost:$HttpPort/)"
  }
}

# ------------------------------------------------------------------ prerequisites
# Pick up tools installed earlier (e.g. by winget) even if this terminal predates them.
Update-SessionPath

if (-not $RepoUrl) {
  $RepoUrl = (git -C $RepoRoot remote get-url origin 2>$null)
  if (-not $RepoUrl) { $RepoUrl = "https://github.com/sidharthhhh/stremextractor.git" }
  $RepoUrl = $RepoUrl -replace '^git@github\.com:', 'https://github.com/'
}
if (-not $RepoUrl.EndsWith(".git")) { $RepoUrl = "$RepoUrl.git" }

if (-not $UseExistingCluster -or $LocalImage) {
  if (-not (Test-Command "docker")) { Stop-Setup "Docker Desktop is required. Install it from https://www.docker.com/products/docker-desktop/" }
  docker info *> $null
  if ($LASTEXITCODE -ne 0) { Stop-Setup "Docker is installed but not running. Start Docker Desktop and re-run." }
}
Install-Tool "kubectl" "Kubernetes.kubectl"
Install-Tool "helm" "Helm.Helm"

# ------------------------------------------------------------------ cluster
if (-not $UseExistingCluster) {
  Install-Tool "k3d" "k3d.k3d"
  k3d cluster get $ClusterName *> $null
  if ($LASTEXITCODE -eq 0) {
    Write-Step "k3d cluster '$ClusterName' already exists"
    k3d cluster start $ClusterName *> $null
  } else {
    Write-Step "Creating k3s cluster '$ClusterName' with k3d (ingress on http://localhost:$HttpPort)"
    Invoke-Native k3d cluster create $ClusterName --servers 1 --agents 0 `
      --port "${HttpPort}:80@loadbalancer" --wait --timeout 300s
  }
  Invoke-Native kubectl config use-context "k3d-$ClusterName"

  # k3d writes https://host.docker.internal:<port> into the kubeconfig. On many Windows
  # machines that name resolves to the LAN IP, where the API port isn't reachable.
  # Point kubectl at the loopback address of the published API port instead.
  $apiBinding = docker port "k3d-$ClusterName-serverlb" 6443 | Select-Object -First 1
  if ($apiBinding -match ':(\d+)\s*$') {
    Invoke-Native kubectl config set-cluster "k3d-$ClusterName" "--server=https://127.0.0.1:$($Matches[1])"
  } else {
    Write-Warn "Could not determine the k3d API port; keeping the kubeconfig server as written by k3d."
  }
}

kubectl cluster-info *> $null
if ($LASTEXITCODE -ne 0) { Stop-Setup "Cannot reach the Kubernetes cluster in the current kubectl context." }
Write-Step "Using kubectl context: $(kubectl config current-context)"
Invoke-Native kubectl wait --for=condition=Ready nodes --all --timeout=180s

# ------------------------------------------------------------------ app overrides
# Rendered under root-app valuesObject.streamextractor.values (12-space indent).
$appValues = @()
if ($LocalImage) {
  Write-Step "Building image streamextractor:local"
  Invoke-Native docker build -t streamextractor:local $RepoRoot
  if ($UseExistingCluster) {
    Write-Warn "-LocalImage with -UseExistingCluster: make sure the cluster can see the local Docker image."
  } else {
    Write-Step "Importing image into the k3d cluster"
    Invoke-Native k3d image import streamextractor:local --cluster $ClusterName
  }
  $appValues += "            image:"
  $appValues += "              repository: docker.io/library/streamextractor"
  $appValues += "              tag: local"
  $appValues += "              pullPolicy: Never"
}
if ($AppHost) {
  $appValues += "            ingress:"
  $appValues += "              host: `"$AppHost`""
}
if ($appValues.Count -eq 0) { $appValues += "            {}" }

# ------------------------------------------------------------------ Argo CD
$appsValues = Get-Content (Join-Path $RepoRoot "deploy\argocd\apps\values.yaml")
$argoIndex = [Array]::IndexOf($appsValues, "  argocd:")
$argoVersion = ($appsValues[$argoIndex..($argoIndex + 4)] | Where-Object { $_ -match "version:" } | Select-Object -First 1) -replace '.*version:\s*', ''
Write-Step "Installing Argo CD (chart $argoVersion)"
helm repo add argo https://argoproj.github.io/argo-helm *> $null
Invoke-Native helm repo update argo
Invoke-Native helm upgrade --install argocd argo/argo-cd `
  --namespace argocd --create-namespace `
  --version $argoVersion `
  -f (Join-Path $RepoRoot "deploy\argocd\argocd-values.yaml") `
  --wait --timeout 10m

# ------------------------------------------------------------------ secrets (never in Git)
kubectl get namespace monitoring *> $null
if ($LASTEXITCODE -ne 0) { Invoke-Native kubectl create namespace monitoring }
kubectl -n monitoring get secret grafana-admin *> $null
if ($LASTEXITCODE -ne 0) {
  Write-Step "Creating Grafana admin secret"
  Invoke-Native kubectl -n monitoring create secret generic grafana-admin `
    --from-literal=admin-user=admin "--from-literal=admin-password=$(New-RandomPassword)"
}

if ($GitToken) {
  Write-Step "Registering private repository credentials with Argo CD"
  kubectl -n argocd delete secret repo-streamextractor --ignore-not-found *> $null
  Invoke-Native kubectl -n argocd create secret generic repo-streamextractor `
    --from-literal=type=git "--from-literal=url=$RepoUrl" `
    --from-literal=username=git "--from-literal=password=$GitToken"
  Invoke-Native kubectl -n argocd label secret repo-streamextractor argocd.argoproj.io/secret-type=repository
}

# ------------------------------------------------------------------ root app
Write-Step "Applying root application ($RepoUrl @ $Revision)"
$logs = if ($NoLogs) { "false" } else { "true" }
$rootApp = @"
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
    repoURL: $RepoUrl
    targetRevision: $Revision
    path: deploy/argocd/apps
    helm:
      valuesObject:
        repoURL: $RepoUrl
        targetRevision: $Revision
        monitoring:
          logs: $logs
        streamextractor:
          values:
$($appValues -join "`n")
  destination:
    server: https://kubernetes.default.svc
    namespace: argocd
  syncPolicy:
    automated:
      prune: true
      selfHeal: true
"@
$rootFile = Join-Path $env:TEMP "streamextractor-root-app.yaml"
[IO.File]::WriteAllText($rootFile, $rootApp)
Invoke-Native kubectl apply -f $rootFile
Remove-Item $rootFile -ErrorAction SilentlyContinue

# ------------------------------------------------------------------ wait
Write-Step "Waiting for Argo CD to sync everything (up to ${TimeoutSeconds}s; the first run pulls many images)"
$deadline = (Get-Date).AddSeconds($TimeoutSeconds)
# Give Argo CD time to notice the (possibly changed) root app before trusting old statuses,
# and require two consecutive all-healthy checks.
Start-Sleep -Seconds 20
$healthyStreak = 0
while ($true) {
  $json = kubectl -n argocd get applications.argoproj.io -o json 2>$null
  $apps = @()
  if ($LASTEXITCODE -eq 0 -and $json) { $apps = @((($json | Out-String) | ConvertFrom-Json).items) }
  $healthy = @($apps | Where-Object { $_.status.sync.status -eq "Synced" -and $_.status.health.status -eq "Healthy" })
  if ($apps.Count -gt 1 -and $healthy.Count -eq $apps.Count) {
    $healthyStreak++
    if ($healthyStreak -ge 2) { break }
  } else {
    $healthyStreak = 0
  }
  if ((Get-Date) -gt $deadline) {
    Write-Warn "Timed out waiting. Inspect with: kubectl -n argocd get applications"
    break
  }
  Write-Host ("   {0}/{1} applications synced and healthy" -f $healthy.Count, $apps.Count)
  Start-Sleep -Seconds 10
}
kubectl -n argocd get applications.argoproj.io

# ------------------------------------------------------------------ summary
Ensure-HostsEntry "streamextractor.local"
if ($AppHost) { Ensure-HostsEntry $AppHost }

$portSuffix = if ($HttpPort -and $HttpPort -ne 80 -and -not $UseExistingCluster) { ":$HttpPort" } else { "" }
$displayHost = if ($AppHost) { $AppHost } else { "localhost" }
$base = "http://${displayHost}${portSuffix}"
$appUrl = "$base/"
$argoUrl = "$base/argocd"
$grafanaUrl = "$base/grafana"
$argoSecret = kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath="{.data.password}" 2>$null
$argoPassword = if ($argoSecret) { ConvertFrom-Base64 $argoSecret } else { "<already rotated>" }
$grafanaPassword = ConvertFrom-Base64 (kubectl -n monitoring get secret grafana-admin -o jsonpath="{.data.admin-password}")

$localDomainBase = "http://streamextractor.local${portSuffix}"

Write-Host ""
Write-Host "=====================================================================" -ForegroundColor Green
Write-Host " StreamExtractor   $appUrl  (or $localDomainBase/)"
Write-Host " Argo CD           $argoUrl  (or $localDomainBase/argocd)     user: admin  password: $argoPassword"
Write-Host " Grafana           $grafanaUrl  (or $localDomainBase/grafana)    user: admin  password: $grafanaPassword"
Write-Host " Prometheus        kubectl -n monitoring port-forward svc/kube-prometheus-stack-prometheus 9090"
Write-Host "=====================================================================" -ForegroundColor Green
if (-not $UseExistingCluster) {
  Write-Host " Stop:    k3d cluster stop $ClusterName      Remove: k3d cluster delete $ClusterName"
}
