"""
layer3_skills/adports/helm_k8s_skills.py

Helm chart and Kubernetes manifests skills for AD Ports AKS deployments.
Follows the AD Ports K8s baseline: Kong ingress, cert-manager, HPA, OTEL.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))
from src.layer3_skills.registry import skill


@skill(
    name="generate_helm_chart",
    description="Generate a Helm chart skeleton for a .NET microservice following AD Ports AKS standards",
    category="developer-tools",
    icon="⛵",
)
async def generate_helm_chart(
    service_name: str,
    namespace: str = "production",
    registry: str = "adports.azurecr.io",
    replicas: int = 2,
) -> str:
    return f"""
=== Helm Chart: {service_name} ===

helm/{service_name}/
├── Chart.yaml
├── values.yaml
├── values-staging.yaml
├── values-production.yaml
└── templates/
    ├── deployment.yaml
    ├── service.yaml
    ├── ingress.yaml
    ├── hpa.yaml
    ├── configmap.yaml
    └── serviceaccount.yaml

--- Chart.yaml ---
apiVersion: v2
name: {service_name}
description: AD Ports — {service_name} microservice
type: application
version: 0.1.0
appVersion: "1.0.0"

--- values.yaml ---
replicaCount: {replicas}

image:
  repository: {registry}/{service_name}
  pullPolicy: IfNotPresent
  tag: "latest"

service:
  type: ClusterIP
  port: 80
  targetPort: 8080

ingress:
  enabled: true
  className: kong
  annotations:
    konghq.com/strip-path: "true"
    konghq.com/plugins: "jwt-auth,rate-limiting"
  hosts:
    - host: api.adports.ae
      paths:
        - path: /{service_name}
          pathType: Prefix
  tls:
    - secretName: adports-tls
      hosts: [api.adports.ae]

resources:
  requests:
    cpu: 100m
    memory: 256Mi
  limits:
    cpu: 500m
    memory: 512Mi

autoscaling:
  enabled: true
  minReplicas: {replicas}
  maxReplicas: {replicas * 4}
  targetCPUUtilizationPercentage: 70

livenessProbe:
  httpGet:
    path: /health/live
    port: 8080
  initialDelaySeconds: 15

readinessProbe:
  httpGet:
    path: /health/ready
    port: 8080
  initialDelaySeconds: 10

env:
  ASPNETCORE_ENVIRONMENT: Production
  OTEL_EXPORTER_OTLP_ENDPOINT: http://otel-collector.monitoring:4317

secretEnvFrom:
  - secretRef:
      name: {service_name}-secrets    # contains DB conn, Keycloak secret, etc.

Deploy commands:
  helm upgrade --install {service_name} ./helm/{service_name}
    --namespace {namespace}
    --values ./helm/{service_name}/values-production.yaml
    --set image.tag=$CI_COMMIT_SHORT_SHA
    --wait --timeout 10m
""".strip()


@skill(
    name="generate_kong_ingress",
    description="Generate Kong Ingress configuration with rate limiting and JWT auth for an AD Ports service",
    category="developer-tools",
    icon="🌐",
)
async def generate_kong_ingress(service_name: str, path_prefix: str, rate_limit_per_minute: int = 100) -> str:
    return f"""
=== Kong Ingress + Plugins: {service_name} ===

--- KongPlugin: rate-limiting ---
apiVersion: configuration.konghq.com/v1
kind: KongPlugin
metadata:
  name: {service_name}-rate-limit
  namespace: production
plugin: rate-limiting
config:
  minute: {rate_limit_per_minute}
  policy: local
  fault_tolerant: true
  hide_client_headers: false

--- KongPlugin: jwt-auth ---
apiVersion: configuration.konghq.com/v1
kind: KongPlugin
metadata:
  name: {service_name}-jwt-auth
  namespace: production
plugin: jwt
config:
  key_claim_name: iss
  claims_to_verify: [exp]
  uri_param_names: []
  cookie_names: []

--- Ingress ---
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: {service_name}-ingress
  namespace: production
  annotations:
    konghq.com/plugins: "{service_name}-rate-limit,{service_name}-jwt-auth"
    konghq.com/strip-path: "true"
    cert-manager.io/cluster-issuer: "letsencrypt-prod"
spec:
  ingressClassName: kong
  tls:
    - hosts: [api.adports.ae]
      secretName: adports-api-tls
  rules:
    - host: api.adports.ae
      http:
        paths:
          - path: {path_prefix}
            pathType: Prefix
            backend:
              service:
                name: {service_name}
                port: {{number: 80}}
""".strip()


@skill(
    name="generate_hpa_config",
    description="Generate Kubernetes HPA config for an AD Ports service based on throughput NFRs",
    category="developer-tools",
    icon="📈",
)
async def generate_hpa_config(service_name: str, min_replicas: int = 2, max_replicas: int = 10, target_cpu: int = 70) -> str:
    return f"""
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: {service_name}-hpa
  namespace: production
spec:
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: {service_name}
  minReplicas: {min_replicas}
  maxReplicas: {max_replicas}
  metrics:
    - type: Resource
      resource:
        name: cpu
        target:
          type: Utilization
          averageUtilization: {target_cpu}
    - type: Resource
      resource:
        name: memory
        target:
          type: Utilization
          averageUtilization: 80
  behavior:
    scaleUp:
      stabilizationWindowSeconds: 60
      policies:
        - type: Pods
          value: 2
          periodSeconds: 60
    scaleDown:
      stabilizationWindowSeconds: 300
      policies:
        - type: Pods
          value: 1
          periodSeconds: 120
""".strip()


# ─────────────────────────────────────────────────────────────────────────────
# Skill Group
# ─────────────────────────────────────────────────────────────────────────────

from src.layer3_skills.registry import skill_group_registry, SkillGroup  # noqa

skill_group_registry.register(SkillGroup(
    id="kubernetes-helm",
    label="Kubernetes / Helm",
    icon="⛵",
    description="Helm chart scaffolding, Kong Ingress, and HPA configuration for AD Ports AKS deployments.",
    category="cloud",
    connector_type="",
    members=[
        "generate_helm_chart",
        "generate_kong_ingress",
        "generate_hpa_config",
    ],
    tags=["helm", "kubernetes", "k8s", "aks", "kong", "devops", "adports"],
    source="python",
))
