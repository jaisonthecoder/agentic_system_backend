# Environment Variables & Secrets Management — Next.js

## The Three Contexts

| Context | File | Committed? | Available at |
|---------|------|-----------|-------------|
| Local dev | `.env.local` | ❌ No | `next dev` only |
| Shared dev defaults | `.env.development` | ✅ Yes (non-sensitive only) | `next dev` |
| Shared prod defaults | `.env.production` | ✅ Yes (non-sensitive only) | `next build` / `next start` |
| All environments | `.env` | ✅ Yes (non-sensitive only) | Always |

**Rule:** Never commit real secrets. `.env.local` always wins and is always git-ignored.

---

## `.env.example` — Always Commit This

```bash
# Application
NODE_ENV=production
NEXT_PUBLIC_APP_NAME=MyApp
NEXT_PUBLIC_API_URL=https://api.myapp.com

# Auth (NEVER commit real values)
NEXTAUTH_URL=https://myapp.com
NEXTAUTH_SECRET=

# Database
DATABASE_URL=

# External services
RESEND_API_KEY=
STRIPE_SECRET_KEY=
STRIPE_WEBHOOK_SECRET=

# Optional: build info
APP_VERSION=
```

---

## Build-time vs Runtime Variables

### Build-time (baked into JS bundle)
- **Prefix:** `NEXT_PUBLIC_`
- Must be available during `next build`
- Exposed to browser — never put secrets here

```bash
# In Docker build
docker build \
  --build-arg NEXT_PUBLIC_API_URL=https://api.myapp.com \
  -t myapp .
```

```dockerfile
# In Dockerfile
ARG NEXT_PUBLIC_API_URL
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL
```

### Runtime (server-only)
- No prefix — only available in Server Components, API Routes, server actions
- Inject at container start, not build time
- **Never** appears in client bundle

```bash
docker run \
  -e DATABASE_URL=postgresql://... \
  -e NEXTAUTH_SECRET=abc123 \
  myapp
```

---

## Secret Management by Platform

### Vercel
```bash
# Set production secret
vercel env add DATABASE_URL production

# Pull to local .env.local
vercel env pull .env.local
```

### GitHub Actions
```yaml
# In workflow, inject from GitHub Secrets
env:
  DATABASE_URL: ${{ secrets.DATABASE_URL }}
  NEXTAUTH_SECRET: ${{ secrets.NEXTAUTH_SECRET }}
```

### Kubernetes — External Secrets Operator (recommended)

Sync from Azure Key Vault / AWS Secrets Manager / HashiCorp Vault:

```yaml
apiVersion: external-secrets.io/v1beta1
kind: ExternalSecret
metadata:
  name: myapp-secrets
spec:
  refreshInterval: 1h
  secretStoreRef:
    name: azure-keyvault-store
    kind: ClusterSecretStore
  target:
    name: myapp-secrets
    creationPolicy: Owner
  data:
    - secretKey: DATABASE_URL
      remoteRef:
        key: myapp-database-url
    - secretKey: NEXTAUTH_SECRET
      remoteRef:
        key: myapp-nextauth-secret
```

### Kubernetes — Sealed Secrets (simpler alternative)

```bash
# Install kubeseal CLI
brew install kubeseal

# Seal a secret
kubectl create secret generic myapp-secrets \
  --from-literal=DATABASE_URL=postgresql://... \
  --dry-run=client -o yaml | \
  kubeseal --format yaml > sealed-secret.yaml

# Commit sealed-secret.yaml safely — it's encrypted
git add sealed-secret.yaml
```

### Docker Compose — `.env` file

```bash
# docker-compose reads .env automatically
# Create .env on server (not in git)
DATABASE_URL=postgresql://...
NEXTAUTH_SECRET=supersecret
```

```yaml
# docker-compose.yml
services:
  app:
    env_file:
      - .env
```

---

## Validation with zod (recommended pattern)

Validate all env vars at startup — fail fast with clear error messages:

```ts
// src/lib/env.ts
import { z } from 'zod';

const envSchema = z.object({
  // Server-only
  DATABASE_URL: z.string().url(),
  NEXTAUTH_SECRET: z.string().min(32),
  
  // Public (available on client)
  NEXT_PUBLIC_API_URL: z.string().url(),
  NEXT_PUBLIC_APP_NAME: z.string().default('MyApp'),
  
  // Optional
  APP_VERSION: z.string().optional(),
});

export const env = envSchema.parse(process.env);
```

Usage:
```ts
import { env } from '@/lib/env';
const url = env.DATABASE_URL; // typed, validated
```

Add to `next.config.ts` to validate at build time:
```ts
import './src/lib/env'; // throws if invalid
```
