# CI/CD Pipeline Reference — Next.js

## GitHub Actions: Full Pipeline

```yaml
# .github/workflows/ci-cd.yml
name: CI/CD

on:
  push:
    branches: [main, develop]
  pull_request:
    branches: [main, develop]

env:
  REGISTRY: ghcr.io
  IMAGE_NAME: ${{ github.repository }}

jobs:
  # ─────────────────────────────────────────
  # JOB 1: Lint & Type Check
  # ─────────────────────────────────────────
  lint:
    name: Lint & Type Check
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - uses: actions/setup-node@v4
        with:
          node-version: '22'
          cache: 'npm'

      - run: npm ci
      - run: npm run lint
      - run: npx tsc --noEmit
      - run: npm run format:check

  # ─────────────────────────────────────────
  # JOB 2: Unit Tests
  # ─────────────────────────────────────────
  test:
    name: Unit Tests
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: '22'
          cache: 'npm'
      - run: npm ci
      - run: npm test -- --coverage --ci
      - uses: actions/upload-artifact@v4
        with:
          name: coverage
          path: coverage/

  # ─────────────────────────────────────────
  # JOB 3: Build & Push Docker Image
  # ─────────────────────────────────────────
  build:
    name: Build & Push Image
    runs-on: ubuntu-latest
    needs: [lint, test]
    permissions:
      contents: read
      packages: write
    outputs:
      image-tag: ${{ steps.meta.outputs.tags }}
      image-digest: ${{ steps.push.outputs.digest }}
    steps:
      - uses: actions/checkout@v4

      - name: Set up Docker Buildx
        uses: docker/setup-buildx-action@v3

      - name: Log in to Registry
        uses: docker/login-action@v3
        with:
          registry: ${{ env.REGISTRY }}
          username: ${{ github.actor }}
          password: ${{ secrets.GITHUB_TOKEN }}

      - name: Extract Docker metadata
        id: meta
        uses: docker/metadata-action@v5
        with:
          images: ${{ env.REGISTRY }}/${{ env.IMAGE_NAME }}
          tags: |
            type=sha,prefix=sha-
            type=ref,event=branch
            type=semver,pattern={{version}}
            type=raw,value=latest,enable=${{ github.ref == 'refs/heads/main' }}

      - name: Build and push
        id: push
        uses: docker/build-push-action@v6
        with:
          context: .
          push: true
          tags: ${{ steps.meta.outputs.tags }}
          labels: ${{ steps.meta.outputs.labels }}
          cache-from: type=gha
          cache-to: type=gha,mode=max
          build-args: |
            NEXT_PUBLIC_API_URL=${{ vars.NEXT_PUBLIC_API_URL }}

  # ─────────────────────────────────────────
  # JOB 4: E2E Tests
  # ─────────────────────────────────────────
  e2e:
    name: E2E Tests
    runs-on: ubuntu-latest
    needs: build
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: '22'
          cache: 'npm'
      - run: npm ci
      - run: npx playwright install --with-deps chromium
      - name: Run Playwright tests
        run: npx playwright test
        env:
          BASE_URL: http://localhost:3000
      - uses: actions/upload-artifact@v4
        if: failure()
        with:
          name: playwright-report
          path: playwright-report/

  # ─────────────────────────────────────────
  # JOB 5: Deploy to Staging
  # ─────────────────────────────────────────
  deploy-staging:
    name: Deploy → Staging
    runs-on: ubuntu-latest
    needs: [build, e2e]
    if: github.ref == 'refs/heads/develop'
    environment:
      name: staging
      url: https://staging.myapp.com
    steps:
      - uses: actions/checkout@v4
      # Add deployment steps (see deployment reference files)
      - name: Deploy to staging
        run: echo "Deploy ${{ needs.build.outputs.image-tag }} to staging"

  # ─────────────────────────────────────────
  # JOB 6: Deploy to Production
  # ─────────────────────────────────────────
  deploy-prod:
    name: Deploy → Production
    runs-on: ubuntu-latest
    needs: [build, e2e]
    if: github.ref == 'refs/heads/main'
    environment:
      name: production
      url: https://myapp.com
    steps:
      - uses: actions/checkout@v4
      - name: Deploy to production
        run: echo "Deploy ${{ needs.build.outputs.image-tag }} to production"
```

---

## GitLab CI: Full Pipeline

```yaml
# .gitlab-ci.yml
stages:
  - validate
  - test
  - build
  - e2e
  - deploy

variables:
  DOCKER_DRIVER: overlay2
  DOCKER_TLS_CERTDIR: "/certs"
  IMAGE_TAG: $CI_REGISTRY_IMAGE:$CI_COMMIT_SHORT_SHA

# ─── Shared node cache ───────────────────────────────
.node_cache: &node_cache
  cache:
    key:
      files:
        - package-lock.json
    paths:
      - node_modules/

# ─── Stage: Validate ──────────────────────────────────
lint:
  stage: validate
  image: node:22-alpine
  <<: *node_cache
  script:
    - npm ci
    - npm run lint
    - npx tsc --noEmit
    - npm run format:check

# ─── Stage: Test ──────────────────────────────────────
unit-test:
  stage: test
  image: node:22-alpine
  <<: *node_cache
  script:
    - npm ci
    - npm test -- --coverage --ci
  coverage: '/Lines\s*:\s*(\d+\.?\d*)%/'
  artifacts:
    reports:
      coverage_report:
        coverage_format: cobertura
        path: coverage/cobertura-coverage.xml

# ─── Stage: Build ─────────────────────────────────────
docker-build:
  stage: build
  image: docker:26
  services:
    - docker:26-dind
  before_script:
    - docker login -u $CI_REGISTRY_USER -p $CI_REGISTRY_PASSWORD $CI_REGISTRY
  script:
    - |
      docker build \
        --build-arg NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL \
        --cache-from $CI_REGISTRY_IMAGE:latest \
        --tag $IMAGE_TAG \
        --tag $CI_REGISTRY_IMAGE:latest \
        .
    - docker push $IMAGE_TAG
    - docker push $CI_REGISTRY_IMAGE:latest

# ─── Stage: E2E ───────────────────────────────────────
e2e:
  stage: e2e
  image: mcr.microsoft.com/playwright:v1.44.0-jammy
  <<: *node_cache
  script:
    - npm ci
    - npx playwright test
  artifacts:
    when: on_failure
    paths:
      - playwright-report/

# ─── Stage: Deploy (Staging) ──────────────────────────
deploy-staging:
  stage: deploy
  environment:
    name: staging
    url: https://staging.myapp.com
  only:
    - develop
  script:
    - echo "Deploy $IMAGE_TAG to staging"

# ─── Stage: Deploy (Production) ───────────────────────
deploy-production:
  stage: deploy
  environment:
    name: production
    url: https://myapp.com
  only:
    - main
  when: manual   # Require manual approval for prod
  script:
    - echo "Deploy $IMAGE_TAG to production"
```

---

## Secrets Management in CI

### GitHub Actions
- Store in **Settings → Secrets and variables → Actions**
- `secrets.*` for sensitive values (API keys, passwords)
- `vars.*` for non-sensitive config (API URLs, feature flags)
- Per-environment secrets: **Settings → Environments → [env] → Secrets**

### GitLab CI
- **Settings → CI/CD → Variables**
- Mark as `Protected` (only for protected branches) and `Masked` (hidden in logs)
- Per-environment: create variables scoped to environment name

### Runtime Injection Pattern
```yaml
# Pass secrets as env vars to the container at runtime
# Never bake secrets into the Docker image
docker run \
  -e DATABASE_URL=${{ secrets.DATABASE_URL }} \
  -e NEXTAUTH_SECRET=${{ secrets.NEXTAUTH_SECRET }} \
  $IMAGE_TAG
```
