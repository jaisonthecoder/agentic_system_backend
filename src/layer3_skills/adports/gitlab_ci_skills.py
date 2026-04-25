"""
layer3_skills/adports/gitlab_ci_skills.py

GitLab CI/CD pipeline generation skills — AD Ports standard pipelines
with security scanning (SonarQube, Checkmarx, Snyk, Trivy) baked in.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))
from src.layer3_skills.registry import skill


@skill(
    name="generate_gitlab_pipeline",
    description="Generate a complete GitLab CI pipeline for a .NET service with build, test, security scans, and AKS deploy",
    category="developer-tools",
    icon="🚀",
)
async def generate_gitlab_pipeline(
    service_name: str,
    dotnet_version: str = "9.0",
    registry: str = "adports.azurecr.io",
    namespace: str = "production",
) -> str:
    return f"""
# .gitlab-ci.yml — AD Ports Standard Pipeline
# Generated for: {service_name}
# Extends: adports-pipelines/templates/dotnet-k8s-secure.yml

include:
  - project: 'adports/adports-pipelines'
    ref: main
    file: '/templates/dotnet-k8s-secure.yml'

variables:
  SERVICE_NAME:    "{service_name}"
  DOTNET_VERSION:  "{dotnet_version}"
  ACR_REGISTRY:    "{registry}"
  K8S_NAMESPACE:   "{namespace}"
  SONAR_PROJECT:   "{service_name.lower().replace('-', '_')}"

stages:
  - build
  - test
  - security
  - package
  - deploy-staging
  - qa
  - deploy-prod

# ── Build ──────────────────────────────────────────────────
build:
  stage: build
  image: mcr.microsoft.com/dotnet/sdk:{dotnet_version}
  script:
    - dotnet restore
    - dotnet build --configuration Release --no-restore
  artifacts:
    paths: [bin/Release/]
    expire_in: 1 hour

# ── Unit Tests ─────────────────────────────────────────────
unit-tests:
  stage: test
  image: mcr.microsoft.com/dotnet/sdk:{dotnet_version}
  script:
    - dotnet test --configuration Release --collect:"XPlat Code Coverage"
      --results-directory ./coverage --logger "trx;LogFileName=results.trx"
  coverage: '/Total\\s*\\|\\s*(\\d+(?:\\.\\d+)?)/'
  artifacts:
    reports:
      junit: coverage/results.trx
      coverage_report:
        coverage_format: cobertura
        path: coverage/**/coverage.cobertura.xml

# ── SonarQube SAST ─────────────────────────────────────────
sonarqube:
  stage: security
  image: sonarsource/sonar-scanner-cli
  variables:
    SONAR_HOST_URL: $SONAR_HOST_URL
    SONAR_TOKEN:    $SONAR_TOKEN
  script:
    - sonar-scanner
      -Dsonar.projectKey=${{SONAR_PROJECT}}
      -Dsonar.sources=src
      -Dsonar.cs.opencover.reportsPaths=coverage/**/coverage.opencover.xml
      -Dsonar.qualitygate.wait=true
  allow_failure: false    # Quality gate blocks merge

# ── Checkmarx SAST ─────────────────────────────────────────
checkmarx:
  stage: security
  extends: .checkmarx-scan     # from adports-pipelines template
  variables:
    CX_PROJECT_NAME: "{service_name}"
    CX_PRESET:       "AD_Ports_WebApp"

# ── Snyk SCA ───────────────────────────────────────────────
snyk-sca:
  stage: security
  image: snyk/snyk:dotnet
  script:
    - snyk test --severity-threshold=high --fail-on=upgradable
    - snyk monitor --project-name="{service_name}"
  allow_failure: false

# ── Container Build + Trivy Scan ──────────────────────────
container-build:
  stage: package
  image: docker:24
  services: [docker:dind]
  script:
    - docker build -t $ACR_REGISTRY/{service_name}:$CI_COMMIT_SHORT_SHA .
    - docker run --rm -v /var/run/docker.sock:/var/run/docker.sock
        aquasec/trivy image --exit-code 1 --severity CRITICAL
        $ACR_REGISTRY/{service_name}:$CI_COMMIT_SHORT_SHA
    - docker push $ACR_REGISTRY/{service_name}:$CI_COMMIT_SHORT_SHA

# ── Deploy to Staging ─────────────────────────────────────
deploy-staging:
  stage: deploy-staging
  environment: staging
  script:
    - helm upgrade --install {service_name}
        ./helm/{service_name}
        --namespace ${{K8S_NAMESPACE}}-staging
        --set image.tag=$CI_COMMIT_SHORT_SHA
        --set image.repository=$ACR_REGISTRY/{service_name}
        --wait --timeout 5m

# ── Playwright E2E against Staging ────────────────────────
playwright-e2e:
  stage: qa
  image: mcr.microsoft.com/playwright:v1.44.0-jammy
  script:
    - cd tests/e2e && npm ci && npx playwright test
  artifacts:
    when: always
    paths: [tests/e2e/playwright-report/]

# ── Deploy to Production (manual) ────────────────────────
deploy-prod:
  stage: deploy-prod
  environment: production
  when: manual
  script:
    - helm upgrade --install {service_name}
        ./helm/{service_name}
        --namespace ${{K8S_NAMESPACE}}
        --set image.tag=$CI_COMMIT_SHORT_SHA
        --wait --timeout 10m
""".strip()


@skill(
    name="generate_gitlab_pipeline_variables",
    description="List the required GitLab CI variables for the AD Ports standard pipeline",
    category="developer-tools",
    icon="🔑",
)
async def generate_gitlab_pipeline_variables(service_name: str) -> str:
    return f"""
=== Required GitLab CI Variables for: {service_name} ===

Set in GitLab → Project Settings → CI/CD → Variables:

REQUIRED (masked + protected):
  SONAR_HOST_URL          URL of the AD Ports SonarQube instance
  SONAR_TOKEN             SonarQube service account token
  CHECKMARX_URL           Checkmarx SAST server URL
  CHECKMARX_USERNAME      Checkmarx service account
  CHECKMARX_PASSWORD      Checkmarx password (masked)
  SNYK_TOKEN              Snyk org token (masked)
  ACR_USERNAME            Azure Container Registry service principal ID
  ACR_PASSWORD            Azure Container Registry secret (masked)
  KUBECONFIG              Base64-encoded AKS kubeconfig (masked)
  VAULT_TOKEN             HashiCorp Vault token for secret retrieval

OPTIONAL:
  SLACK_WEBHOOK           Pipeline failure notifications
  SONAR_QUALITY_GATE_ID   Project-specific quality gate (default: AD_Ports_Standard)
  CX_TEAM                 Checkmarx team path (default: /AD_Ports)
""".strip()


# ─────────────────────────────────────────────────────────────────────────────
# Skill Group
# ─────────────────────────────────────────────────────────────────────────────

from src.layer3_skills.registry import skill_group_registry, SkillGroup  # noqa

skill_group_registry.register(SkillGroup(
    id="gitlab-ci",
    label="GitLab CI/CD",
    icon="🚀",
    description="GitLab CI pipeline generation with SonarQube, Checkmarx, Snyk, Trivy security scanning baked in.",
    category="developer-tools",
    connector_type="",
    members=[
        "generate_gitlab_pipeline",
        "generate_gitlab_pipeline_variables",
    ],
    tags=["gitlab", "ci", "cd", "devops", "security", "adports"],
    source="python",
))
