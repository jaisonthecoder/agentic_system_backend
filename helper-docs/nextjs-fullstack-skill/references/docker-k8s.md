# Docker & Kubernetes Deployment Reference — Next.js

## Option A: Docker + VPS (Nginx + Docker Compose)

Best for: single server, small teams, cost-conscious setups.

### Stack
- Docker Compose to run the app
- Nginx as reverse proxy + TLS termination
- Certbot (Let's Encrypt) for HTTPS
- Watchtower for automatic image updates

### `docker-compose.prod.yml`

```yaml
version: '3.9'
services:
  app:
    image: ghcr.io/myorg/myapp:latest
    restart: unless-stopped
    environment:
      NODE_ENV: production
      DATABASE_URL: ${DATABASE_URL}
      NEXTAUTH_SECRET: ${NEXTAUTH_SECRET}
      NEXTAUTH_URL: https://myapp.com
    expose:
      - "3000"
    healthcheck:
      test: ["CMD", "wget", "-qO-", "http://localhost:3000/api/health"]
      interval: 30s
      timeout: 5s
      retries: 3

  nginx:
    image: nginx:alpine
    restart: unless-stopped
    ports:
      - "80:80"
      - "443:443"
    volumes:
      - ./nginx/nginx.conf:/etc/nginx/nginx.conf:ro
      - ./certbot/conf:/etc/letsencrypt:ro
      - ./certbot/www:/var/www/certbot:ro
    depends_on:
      - app

  certbot:
    image: certbot/certbot
    volumes:
      - ./certbot/conf:/etc/letsencrypt
      - ./certbot/www:/var/www/certbot

  watchtower:
    image: containrrr/watchtower
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
    command: --interval 60 --cleanup
```

### Nginx Config

```nginx
# nginx/nginx.conf
events { worker_connections 1024; }

http {
  upstream nextjs {
    server app:3000;
  }

  server {
    listen 80;
    server_name myapp.com www.myapp.com;
    location /.well-known/acme-challenge/ {
      root /var/www/certbot;
    }
    location / {
      return 301 https://$host$request_uri;
    }
  }

  server {
    listen 443 ssl;
    server_name myapp.com www.myapp.com;

    ssl_certificate /etc/letsencrypt/live/myapp.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/myapp.com/privkey.pem;

    location / {
      proxy_pass http://nextjs;
      proxy_http_version 1.1;
      proxy_set_header Upgrade $http_upgrade;
      proxy_set_header Connection 'upgrade';
      proxy_set_header Host $host;
      proxy_set_header X-Real-IP $remote_addr;
      proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
      proxy_set_header X-Forwarded-Proto $scheme;
      proxy_cache_bypass $http_upgrade;
    }
  }
}
```

### Initial TLS Certificate

```bash
# Get first cert
docker compose run --rm certbot certonly \
  --webroot --webroot-path /var/www/certbot \
  -d myapp.com -d www.myapp.com \
  --email admin@myapp.com --agree-tos

# Cron renew (add to crontab)
0 12 * * * docker compose run --rm certbot renew --quiet
```

---

## Option B: Kubernetes (AKS / EKS / GKE)

Best for: enterprise scale, multiple services, advanced networking needs.

### Helm Chart Structure

```
helm/myapp/
├── Chart.yaml
├── values.yaml
├── values.staging.yaml
├── values.prod.yaml
└── templates/
    ├── deployment.yaml
    ├── service.yaml
    ├── ingress.yaml
    ├── hpa.yaml
    ├── configmap.yaml
    └── secret.yaml
```

### `Chart.yaml`

```yaml
apiVersion: v2
name: myapp
description: Next.js Application
type: application
version: 0.1.0
appVersion: "1.0.0"
```

### `values.yaml`

```yaml
replicaCount: 2

image:
  repository: ghcr.io/myorg/myapp
  pullPolicy: IfNotPresent
  tag: "latest"

service:
  type: ClusterIP
  port: 3000

ingress:
  enabled: true
  className: nginx
  annotations:
    cert-manager.io/cluster-issuer: letsencrypt-prod
    nginx.ingress.kubernetes.io/proxy-body-size: "10m"
  hosts:
    - host: myapp.com
      paths:
        - path: /
          pathType: Prefix
  tls:
    - secretName: myapp-tls
      hosts:
        - myapp.com

resources:
  requests:
    cpu: 100m
    memory: 256Mi
  limits:
    cpu: 500m
    memory: 512Mi

autoscaling:
  enabled: true
  minReplicas: 2
  maxReplicas: 10
  targetCPUUtilizationPercentage: 70

env:
  NODE_ENV: production
  PORT: "3000"

# Secrets injected separately via sealed-secrets or external-secrets
secretName: myapp-secrets
```

### `templates/deployment.yaml`

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: {{ include "myapp.fullname" . }}
  labels:
    {{- include "myapp.labels" . | nindent 4 }}
spec:
  replicas: {{ .Values.replicaCount }}
  selector:
    matchLabels:
      {{- include "myapp.selectorLabels" . | nindent 6 }}
  strategy:
    type: RollingUpdate
    rollingUpdate:
      maxSurge: 1
      maxUnavailable: 0
  template:
    metadata:
      labels:
        {{- include "myapp.selectorLabels" . | nindent 8 }}
    spec:
      containers:
        - name: {{ .Chart.Name }}
          image: "{{ .Values.image.repository }}:{{ .Values.image.tag }}"
          imagePullPolicy: {{ .Values.image.pullPolicy }}
          ports:
            - containerPort: 3000
          envFrom:
            - configMapRef:
                name: {{ include "myapp.fullname" . }}-config
            - secretRef:
                name: {{ .Values.secretName }}
          livenessProbe:
            httpGet:
              path: /api/health
              port: 3000
            initialDelaySeconds: 15
            periodSeconds: 20
          readinessProbe:
            httpGet:
              path: /api/health
              port: 3000
            initialDelaySeconds: 5
            periodSeconds: 10
          resources:
            {{- toYaml .Values.resources | nindent 12 }}
```

### Deploy Commands

```bash
# AKS: authenticate
az aks get-credentials --resource-group myRG --name myAKS

# Install/upgrade with Helm
helm upgrade --install myapp ./helm/myapp \
  --namespace production \
  --create-namespace \
  --values helm/myapp/values.prod.yaml \
  --set image.tag=$IMAGE_SHA \
  --wait

# Rollback
helm rollback myapp 1 -n production

# Check status
kubectl get pods -n production
kubectl rollout status deployment/myapp -n production
```

---

## Option C: Azure Container Apps

Best for: Azure ecosystem, serverless containers, pay-per-use.

```bash
# Create environment
az containerapp env create \
  --name myapp-env \
  --resource-group myRG \
  --location eastus

# Deploy
az containerapp create \
  --name myapp \
  --resource-group myRG \
  --environment myapp-env \
  --image ghcr.io/myorg/myapp:$IMAGE_SHA \
  --target-port 3000 \
  --ingress external \
  --min-replicas 1 \
  --max-replicas 10 \
  --cpu 0.5 \
  --memory 1.0Gi \
  --env-vars \
    NODE_ENV=production \
    DATABASE_URL=secretref:db-url \
  --secrets "db-url=$DATABASE_URL"

# Update image (CI/CD step)
az containerapp update \
  --name myapp \
  --resource-group myRG \
  --image ghcr.io/myorg/myapp:$IMAGE_SHA
```

---

## Option D: AWS App Runner

```yaml
# apprunner.yaml
version: 1.0
runtime: nodejs18
build:
  commands:
    build:
      - npm ci
      - npm run build
run:
  command: node .next/standalone/server.js
  network:
    port: 3000
  env:
    - name: NODE_ENV
      value: production
```

Or deploy a pre-built Docker image via the AWS Console / CLI pointing to ECR.

---

## Health Check Endpoint (required for all targets)

```ts
// src/app/api/health/route.ts
export async function GET() {
  return Response.json({
    status: 'ok',
    timestamp: new Date().toISOString(),
    version: process.env.APP_VERSION ?? 'unknown',
  });
}
```
