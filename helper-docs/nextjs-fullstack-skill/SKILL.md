---
name: nextjs-fullstack-setup
description: >
  End-to-end guide for scaffolding, developing, and deploying a production-grade Next.js project.
  Use this skill whenever a user wants to: start a new Next.js project, set up a Next.js monorepo,
  configure TypeScript/ESLint/Prettier for Next.js, set up CI/CD for Next.js, deploy Next.js to
  Vercel/AWS/GCP/Azure/Docker/Kubernetes, containerize a Next.js app, configure environment
  variables for Next.js, set up GitHub Actions or GitLab CI for Next.js, or asks about any part
  of the Next.js dev-to-deploy lifecycle. Trigger even when the user only mentions one phase (e.g.
  "just Docker for my Next app") — load the full skill and focus on the relevant section.
---

# Next.js Full-Stack Project: Setup → DevOps → Deployment

## Overview

This skill covers the complete lifecycle of a Next.js project:

1. **Project Scaffold** — init, folder structure, TypeScript, ESLint, Prettier
2. **App Development** — App Router conventions, environment variables, data fetching patterns
3. **Testing** — Jest, React Testing Library, Playwright (E2E)
4. **Containerization** — Dockerfile, docker-compose, multi-stage builds
5. **CI/CD Pipeline** — GitHub Actions / GitLab CI
6. **Deployment Targets** — Vercel (simplest), Docker + VPS, Kubernetes (AKS/EKS/GKE), AWS App Runner / Azure Container Apps

Read the relevant reference file when going deep on a specific target:
- `references/vercel.md` — Vercel-specific config, preview deployments, env management
- `references/docker-k8s.md` — Docker multi-stage, Helm charts, Ingress, AKS/EKS
- `references/ci-cd.md` — GitHub Actions & GitLab CI full pipeline templates
- `references/env-secrets.md` — Env var management across environments

---

## Phase 1: Project Scaffold

### 1.1 Initialize

```bash
npx create-next-app@latest my-app \
  --typescript \
  --tailwind \
  --eslint \
  --app \
  --src-dir \
  --import-alias "@/*"

cd my-app
```

**Flags explained:**
- `--app` → uses App Router (Next.js 13+), preferred for new projects
- `--src-dir` → puts code under `src/` for cleaner root
- `--import-alias "@/*"` → clean imports like `@/components/Button`

### 1.2 Recommended Folder Structure

```
my-app/
├── src/
│   ├── app/                   # App Router pages & layouts
│   │   ├── layout.tsx         # Root layout
│   │   ├── page.tsx           # Home route
│   │   ├── (auth)/            # Route group (no URL segment)
│   │   │   ├── login/page.tsx
│   │   │   └── register/page.tsx
│   │   └── api/               # API routes (Route Handlers)
│   │       └── health/route.ts
│   ├── components/
│   │   ├── ui/                # Generic reusable components
│   │   └── features/          # Feature-specific components
│   ├── lib/                   # Utilities, helpers, API clients
│   ├── hooks/                 # Custom React hooks
│   ├── types/                 # Shared TypeScript types
│   └── styles/                # Global CSS
├── public/                    # Static assets
├── tests/
│   ├── unit/
│   └── e2e/
├── .env.local                 # Local dev (git-ignored)
├── .env.example               # Committed template
├── next.config.ts
├── Dockerfile
├── docker-compose.yml
└── .github/workflows/
```

### 1.3 Prettier Setup

```bash
npm install -D prettier eslint-config-prettier prettier-plugin-tailwindcss
```

`.prettierrc`:
```json
{
  "semi": true,
  "singleQuote": true,
  "trailingComma": "es5",
  "printWidth": 100,
  "plugins": ["prettier-plugin-tailwindcss"]
}
```

Add to `package.json` scripts:
```json
"format": "prettier --write .",
"format:check": "prettier --check ."
```

### 1.4 ESLint (extends Next.js defaults)

`eslint.config.mjs` (flat config, Next.js 15+):
```js
import { dirname } from 'path';
import { fileURLToPath } from 'url';
import { FlatCompat } from '@eslint/eslintrc';

const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);

const compat = new FlatCompat({ baseDirectory: __dirname });

export default [
  ...compat.extends('next/core-web-vitals', 'next/typescript', 'prettier'),
];
```

### 1.5 Path Aliases (`tsconfig.json`)

```json
{
  "compilerOptions": {
    "baseUrl": ".",
    "paths": {
      "@/*": ["./src/*"],
      "@/components/*": ["./src/components/*"],
      "@/lib/*": ["./src/lib/*"]
    }
  }
}
```

---

## Phase 2: App Router Essentials

### 2.1 Key File Conventions

| File | Purpose |
|------|---------|
| `layout.tsx` | Persistent UI wrapper (nav, footer) |
| `page.tsx` | Route UI, must be default export |
| `loading.tsx` | Suspense fallback for the route |
| `error.tsx` | Error boundary (`'use client'` required) |
| `not-found.tsx` | 404 handler |
| `route.ts` | API route handler (GET, POST, etc.) |

### 2.2 Server vs Client Components

```tsx
// DEFAULT: Server Component — runs on server, no hooks, direct DB/API access
export default async function ProductList() {
  const products = await db.products.findMany(); // direct DB call
  return <ul>{products.map(p => <li key={p.id}>{p.name}</li>)}</ul>;
}

// Client Component — needs interactivity
'use client';
import { useState } from 'react';
export function Counter() {
  const [count, setCount] = useState(0);
  return <button onClick={() => setCount(c => c + 1)}>{count}</button>;
}
```

**Rule:** Push `'use client'` as far down the tree as possible.

### 2.3 Environment Variables

```bash
# .env.local (never commit)
DATABASE_URL=postgresql://...
NEXTAUTH_SECRET=supersecret

# Prefix with NEXT_PUBLIC_ to expose to browser
NEXT_PUBLIC_API_URL=https://api.example.com
```

Access in code:
```ts
// Server-only (secure)
const dbUrl = process.env.DATABASE_URL;

// Browser-safe
const apiUrl = process.env.NEXT_PUBLIC_API_URL;
```

**Always create `.env.example`** with all keys (empty values) and commit it.

---

## Phase 3: Testing

### 3.1 Unit / Integration — Jest + RTL

```bash
npm install -D jest jest-environment-jsdom @testing-library/react \
  @testing-library/jest-dom @testing-library/user-event \
  @types/jest ts-jest
```

`jest.config.ts`:
```ts
import type { Config } from 'jest';
import nextJest from 'next/jest';

const createJestConfig = nextJest({ dir: './' });

const config: Config = {
  coverageProvider: 'v8',
  testEnvironment: 'jsdom',
  setupFilesAfterFramework: ['<rootDir>/jest.setup.ts'],
};

export default createJestConfig(config);
```

`jest.setup.ts`:
```ts
import '@testing-library/jest-dom';
```

### 3.2 E2E — Playwright

```bash
npm install -D @playwright/test
npx playwright install
```

`playwright.config.ts`:
```ts
import { defineConfig } from '@playwright/test';
export default defineConfig({
  testDir: './tests/e2e',
  webServer: {
    command: 'npm run build && npm start',
    url: 'http://localhost:3000',
    reuseExistingServer: !process.env.CI,
  },
  use: { baseURL: 'http://localhost:3000' },
});
```

---

## Phase 4: Containerization

### 4.1 Production Dockerfile (Multi-Stage)

```dockerfile
# Stage 1: Dependencies
FROM node:22-alpine AS deps
RUN apk add --no-cache libc6-compat
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

# Stage 2: Builder
FROM node:22-alpine AS builder
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .

# Disable telemetry during build
ENV NEXT_TELEMETRY_DISABLED=1

RUN npm run build

# Stage 3: Runner (minimal image)
FROM node:22-alpine AS runner
WORKDIR /app

ENV NODE_ENV=production
ENV NEXT_TELEMETRY_DISABLED=1

RUN addgroup --system --gid 1001 nodejs
RUN adduser --system --uid 1001 nextjs

COPY --from=builder /app/public ./public
COPY --from=builder --chown=nextjs:nodejs /app/.next/standalone ./
COPY --from=builder --chown=nextjs:nodejs /app/.next/static ./.next/static

USER nextjs

EXPOSE 3000
ENV PORT=3000
ENV HOSTNAME="0.0.0.0"

CMD ["node", "server.js"]
```

**Required in `next.config.ts`:**
```ts
const nextConfig = {
  output: 'standalone',  // ← enables minimal Docker output
};
export default nextConfig;
```

### 4.2 docker-compose (Local Dev)

```yaml
version: '3.9'
services:
  app:
    build:
      context: .
      target: builder     # Use builder stage for hot-reload in dev
    volumes:
      - .:/app
      - /app/node_modules
      - /app/.next
    ports:
      - "3000:3000"
    environment:
      - NODE_ENV=development
    command: npm run dev

  # Optional: Postgres for local dev
  db:
    image: postgres:16-alpine
    environment:
      POSTGRES_DB: myapp
      POSTGRES_USER: postgres
      POSTGRES_PASSWORD: postgres
    ports:
      - "5432:5432"
    volumes:
      - pgdata:/var/lib/postgresql/data

volumes:
  pgdata:
```

---

## Phase 5: CI/CD

See `references/ci-cd.md` for full pipeline templates.

**Quick summary of stages for any pipeline:**

```
trigger (push/PR)
  → lint & type-check   (npm run lint && npx tsc --noEmit)
  → unit tests          (npm test -- --coverage)
  → build               (npm run build)
  → docker build & push (to registry)
  → e2e tests           (against Docker image)
  → deploy              (to target environment)
```

**Key decisions:**
- **Branch strategy**: `main` → production, `develop` → staging, PRs get preview deployments
- **Registry**: GitHub Container Registry (`ghcr.io`) or Docker Hub or cloud-native (ECR/ACR/GAR)
- **Secrets**: Never hardcode; use CI secret stores → inject as env vars at runtime

---

## Phase 6: Deployment

Choose your target and read the reference file:

| Target | Best For | Reference |
|--------|----------|-----------|
| **Vercel** | Fastest, zero-config, hobby to medium prod | `references/vercel.md` |
| **Docker + VPS** | Full control, single server | `references/docker-k8s.md` |
| **Kubernetes (AKS/EKS/GKE)** | Enterprise scale, multi-region | `references/docker-k8s.md` |
| **Azure Container Apps** | Serverless containers on Azure | `references/docker-k8s.md` |
| **AWS App Runner** | Serverless containers on AWS | `references/docker-k8s.md` |

### Quick Decision Guide

```
Is it a personal project or startup MVP?
  → Vercel (free tier generous, auto-scaling, zero config)

Do you need containers + managed infra without K8s overhead?
  → Azure Container Apps or AWS App Runner

Do you need full K8s control (custom networking, multi-service, enterprise)?
  → AKS / EKS with Helm charts

Do you have a single VPS and want simplicity?
  → Docker + Nginx reverse proxy + Watchtower for auto-updates
```

---

## Common Gotchas

| Issue | Fix |
|-------|-----|
| `output: 'standalone'` not set | Docker image won't have `server.js` |
| `NEXT_PUBLIC_*` vars not in Docker | Pass at **build time** with `--build-arg` + `ARG`/`ENV` in Dockerfile |
| Large Docker image | Use `node:22-alpine`, multi-stage, ensure `.dockerignore` excludes `node_modules`, `.next`, `.git` |
| API routes returning 404 in prod | Check `basePath` in `next.config.ts`; ensure API routes are in `app/api/` |
| Cold starts on serverless | Enable `experimental.ppr` (Partial Prerendering) or move to edge runtime for critical routes |
| Missing env vars at runtime | Distinguish build-time vs runtime vars; use `next.config.ts` `env` block for build-time baking |

### Essential `.dockerignore`

```
node_modules
.next
.git
.env*
!.env.example
README.md
Dockerfile*
docker-compose*
.github
tests
```

---

## Checklist: Production Readiness

- [ ] `output: 'standalone'` in `next.config.ts`
- [ ] All secrets in env vars, `.env.example` committed
- [ ] Multi-stage Dockerfile with non-root user
- [ ] Health check endpoint at `/api/health`
- [ ] CI pipeline: lint → test → build → push → deploy
- [ ] Environment-specific configs (dev / staging / prod)
- [ ] HTTPS enforced (Vercel handles automatically; for custom, use cert-manager or ACM)
- [ ] Image tagged with git SHA (not `latest`) for traceability
- [ ] Rollback strategy defined (Vercel: instant rollback; K8s: `kubectl rollout undo`)
