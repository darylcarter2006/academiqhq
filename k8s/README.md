# Local Kubernetes deployment (kind)

This is a parallel, containerized deployment path for local testing / demos.
It does **not** replace the production deployment (Render for the backend,
Vercel for the frontend) — those are unaffected by anything here.

## Prerequisites

- [Docker](https://docs.docker.com/get-docker/)
- [kubectl](https://kubernetes.io/docs/tasks/tools/#kubectl)
- [kind](https://kind.sigs.k8s.io/docs/user/quick-start/#installation)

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

## 5. Apply the namespace, secret, deployments, and ingress

```bash
kubectl apply -f k8s/namespace.yaml

# Real secret, from your local backend/.env (preferred):
kubectl create secret generic academiqhq-backend-secret \
  --namespace academiqhq \
  --from-env-file=backend/.env

kubectl apply -f k8s/backend-deployment.yaml
kubectl apply -f k8s/frontend-deployment.yaml
kubectl apply -f k8s/ingress.yaml
```

Wait for pods to become ready:

```bash
kubectl get pods -n academiqhq --watch
```

## 6. Point academiqhq.local at the cluster

Add this to `/etc/hosts`:

```
127.0.0.1 academiqhq.local
```

## 7. Verify

```bash
curl http://academiqhq.local:8081/api/health
# {"status":"ok"}

curl -I http://academiqhq.local:8081/
# 200 OK, serves the frontend SPA
```

(`8081` matches `hostPort` in `k8s/kind-cluster.yaml`; adjust if you changed it.)

## 8. Teardown

```bash
kind delete cluster --name academiqhq
```
