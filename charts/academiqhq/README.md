# academiqhq Helm chart (local kind deployment)

This is a parallel, containerized deployment path for local testing / demos.
It does **not** replace the production deployment (Render for the backend,
Vercel for the frontend) — those are unaffected by anything here.

Raw `kubectl apply` manifests have been replaced by this Helm chart. Only
`k8s/kind-cluster.yaml` remains outside the chart, since it configures the
kind cluster itself rather than an in-cluster resource.

## Prerequisites

- [Docker](https://docs.docker.com/get-docker/)
- [kubectl](https://kubernetes.io/docs/tasks/tools/#kubectl)
- [kind](https://kind.sigs.k8s.io/docs/user/quick-start/#installation)
- [Helm 3](https://helm.sh/docs/intro/install/)

## 1. Create the cluster

```bash
kind create cluster --name academiqhq --config k8s/kind-cluster.yaml
```

## 2. Install the nginx ingress controller (kind-specific manifest)

```bash
kubectl apply -f https://raw.githubusercontent.com/kubernetes/ingress-nginx/main/deploy/static/provider/kind/deploy.yaml

kubectl wait --namespace ingress-nginx \
  --for=condition=ready pod \
  --selector=app.kubernetes.io/component=controller \
  --timeout=120s
```

## 3. Build the images

```bash
docker build -t academiqhq-backend:local ./backend
docker build -t academiqhq-frontend:local ./frontend
```

## 4. Load the images into the kind cluster

kind nodes don't have access to your local Docker daemon's image cache, so
images built locally must be explicitly loaded:

```bash
kind load docker-image academiqhq-backend:local --name academiqhq
kind load docker-image academiqhq-frontend:local --name academiqhq
```

## 5. Create the namespace and secret, then install the chart

The chart does **not** manage the namespace (see "Why no namespace template"
below) or the backend secret — both are created directly with `kubectl`, so
create them *before* installing so the backend doesn't spend a few seconds
retrying while the secret is missing:

```bash
kubectl create namespace academiqhq

kubectl create secret generic academiqhq-backend-secret \
  --namespace academiqhq \
  --from-env-file=backend/.env

helm install academiqhq ./charts/academiqhq --namespace academiqhq
```

Wait for pods to become ready:

```bash
kubectl get pods -n academiqhq --watch
```

### Why no namespace template

An earlier version of this chart templated the Namespace as a chart-owned
resource and paired it with `helm install --create-namespace`. That combination
fails: `--create-namespace` creates the namespace *before* Helm processes the
chart's own templates, so when the chart's `Namespace` resource is then
applied, Helm sees a namespace that already exists but isn't annotated as
owned by this release, and errors out. Dropping the namespace from the chart
and creating it directly with `kubectl create namespace` avoids the conflict
entirely.

## 6. Upgrading

Change any value, e.g. scale the backend:

```bash
helm upgrade academiqhq ./charts/academiqhq -n academiqhq --set backend.replicaCount=3
```

`helm upgrade` without new `--set`/`-f` flags **keeps the previous release's
user-supplied values** (Helm 3 default) rather than resetting to the chart's
`values.yaml` defaults. To go back to defaults:

```bash
helm upgrade academiqhq ./charts/academiqhq -n academiqhq --reset-values
```

### Deploying CI-built images instead of local ones

```bash
helm upgrade academiqhq ./charts/academiqhq -n academiqhq \
  --set backend.image.repository=ghcr.io/darylcarter2006/academiqhq-backend \
  --set backend.image.tag=latest \
  --set frontend.image.repository=ghcr.io/darylcarter2006/academiqhq-frontend \
  --set frontend.image.tag=latest
```

## 6b. Autoscaling (HorizontalPodAutoscaler)

The backend Deployment has an HPA (`templates/hpa.yaml`): min 2 / max 5
replicas, targeting 70% average CPU utilization (against the 100m CPU
request per pod). It needs `metrics-server` in the cluster, which kind
does not ship by default:

```bash
kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/latest/download/components.yaml

# kind's kubelet serves a self-signed cert that metrics-server rejects by
# default — patch in --kubelet-insecure-tls (a known kind-specific requirement):
kubectl patch deployment metrics-server -n kube-system --type='json' \
  -p='[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'

kubectl rollout status deployment/metrics-server -n kube-system --timeout=90s
```

Confirm it's returning real numbers before trusting the HPA (`kubectl get hpa`
shows `<unknown>` for a while after metrics-server first starts — this clears
on its own within ~30s once it completes its first scrape):

```bash
kubectl top pods -n academiqhq
kubectl get hpa -n academiqhq
```

Verified live: 40 parallel `curl` loops against `/api/health` through the
ingress for ~150s pushed CPU utilization to 200–500% of the 70% target,
scaling the backend from 2 → 5 replicas (the configured max) within about
a minute. After the load stopped, replicas scaled back down to 2 roughly
6 minutes later — consistent with the HPA's default 5-minute downscale
stabilization window.

## 6c. Monitoring (Prometheus + Grafana)

Installed via the upstream `kube-prometheus-stack` chart into its own
`monitoring` namespace (not part of this chart, since it's a third-party
stack rather than an academiqhq-specific resource):

```bash
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo update

helm install kube-prometheus-stack prometheus-community/kube-prometheus-stack \
  -n monitoring --create-namespace --timeout 10m

kubectl wait --for=condition=ready pod --all -n monitoring --timeout=180s
```

CPU/memory for every pod (including `academiqhq-backend`/`academiqhq-frontend`)
is scraped automatically via the kubelet's cAdvisor endpoint — no
ServiceMonitor or app changes needed, since the app doesn't expose a
`/metrics` endpoint of its own. Confirm real data exists before trusting a
dashboard:

```bash
kubectl port-forward -n monitoring svc/kube-prometheus-stack-prometheus 9090:9090
# in another shell:
curl -s 'http://localhost:9090/api/v1/query?query=container_cpu_usage_seconds_total{namespace="academiqhq"}' | head -c 300
```

Verified live: during a fresh load burst, this query (and the equivalent
query run through Grafana's own datasource proxy, i.e. what a dashboard
panel actually calls) returned real non-zero CPU-rate numbers
(150–300 millicores per pod) for both backend and frontend pods —
confirming Prometheus is genuinely scraping this namespace's containers,
not just that the pods happen to be running.

### Access Grafana

```bash
kubectl port-forward -n monitoring svc/kube-prometheus-stack-grafana 3000:80
```

Then open `http://localhost:3000`. Username `admin`, password:

```bash
kubectl --namespace monitoring get secrets kube-prometheus-stack-grafana \
  -o jsonpath="{.data.admin-password}" | base64 -d ; echo
```

Built-in dashboards under **Dashboards → Kubernetes / Compute Resources /
Namespace (Pods)**, filtered to the `academiqhq` namespace, show the same
real CPU/memory data queried above.

## 7. Point academiqhq.local at the cluster

Add this to `/etc/hosts`:

```
127.0.0.1 academiqhq.local
```

(Or use `curl --resolve academiqhq.local:8081:127.0.0.1 ...` to avoid editing
`/etc/hosts` for a quick local check.)

## 8. Verify

```bash
curl http://academiqhq.local:8081/api/health
# {"status":"ok"}

curl -I http://academiqhq.local:8081/
# 200 OK, serves the frontend SPA
```

(`8081` matches `hostPort` in `k8s/kind-cluster.yaml`; adjust if you changed it.)

## 9. Uninstall / teardown

```bash
helm uninstall academiqhq -n academiqhq
kubectl delete namespace academiqhq
helm uninstall kube-prometheus-stack -n monitoring
kubectl delete namespace monitoring
kind delete cluster --name academiqhq
```
