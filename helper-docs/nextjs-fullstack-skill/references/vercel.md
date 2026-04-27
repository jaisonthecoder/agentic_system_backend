# Vercel Deployment Reference — Next.js

## Why Vercel

- Zero-config for Next.js (built by the same team)
- Automatic preview deployments on every PR
- Edge Network CDN globally distributed
- Serverless Functions out of the box
- Free tier generous for personal/startup projects

---

## Setup Steps

### 1. Install Vercel CLI (optional but useful)

```bash
npm install -g vercel
vercel login
```

### 2. Connect via Dashboard (recommended for teams)

1. Go to [vercel.com/new](https://vercel.com/new)
2. Import your Git repository (GitHub / GitLab / Bitbucket)
3. Vercel auto-detects Next.js — no build config needed
4. Set environment variables before first deploy

### 3. `vercel.json` (optional customization)

```json
{
  "framework": "nextjs",
  "buildCommand": "npm run build",
  "outputDirectory": ".next",
  "regions": ["iad1"],
  "headers": [
    {
      "source": "/api/(.*)",
      "headers": [
        { "key": "Access-Control-Allow-Origin", "value": "*" }
      ]
    }
  ],
  "redirects": [
    {
      "source": "/old-path",
      "destination": "/new-path",
      "permanent": true
    }
  ]
}
```

---

## Environment Variables on Vercel

| Type | Where to set | Access |
|------|-------------|--------|
| Production secrets | Vercel Dashboard → Settings → Environment Variables | `main` branch deploys |
| Preview env vars | Same, scope to "Preview" | PR deployments |
| Development | `.env.local` (local only) | `vercel dev` |

**Critical:** `NEXT_PUBLIC_*` vars must be set **before** build — they are baked into the JS bundle.

```bash
# Set via CLI
vercel env add DATABASE_URL production
vercel env add NEXT_PUBLIC_API_URL production
```

---

## Branch → Environment Mapping

| Branch | Vercel Environment | URL Pattern |
|--------|-------------------|-------------|
| `main` | Production | `myapp.com` |
| `develop` | Preview (named) | `myapp-git-develop-team.vercel.app` |
| Any PR | Preview (auto) | `myapp-git-pr-123-team.vercel.app` |

---

## Custom Domain

1. Dashboard → Project → Settings → Domains
2. Add `myapp.com` and `www.myapp.com`
3. Update DNS: add CNAME to `cname.vercel-dns.com` (or A record to Vercel IPs)
4. HTTPS is automatic via Let's Encrypt

---

## GitHub Actions + Vercel (Custom CI)

If you want to run tests in GitHub Actions before Vercel deploys:

```yaml
# .github/workflows/deploy.yml
- name: Deploy to Vercel
  uses: amondnet/vercel-action@v25
  with:
    vercel-token: ${{ secrets.VERCEL_TOKEN }}
    vercel-org-id: ${{ secrets.VERCEL_ORG_ID }}
    vercel-project-id: ${{ secrets.VERCEL_PROJECT_ID }}
    vercel-args: '--prod'   # omit for preview deploy
```

Get tokens: `vercel link` then check `.vercel/project.json` for IDs.

---

## Vercel Edge Functions (optional)

For ultra-low-latency routes, use the Edge Runtime:

```ts
// src/app/api/geo/route.ts
export const runtime = 'edge';

export function GET(request: Request) {
  const country = request.headers.get('x-vercel-ip-country') ?? 'unknown';
  return Response.json({ country });
}
```

**Limitations:** No Node.js APIs, no `fs`, limited npm packages. Use for lightweight middleware.

---

## Vercel Cron Jobs

```json
// vercel.json
{
  "crons": [
    {
      "path": "/api/cron/cleanup",
      "schedule": "0 2 * * *"
    }
  ]
}
```

Secure cron endpoints:
```ts
// src/app/api/cron/cleanup/route.ts
export function GET(request: Request) {
  const authHeader = request.headers.get('authorization');
  if (authHeader !== `Bearer ${process.env.CRON_SECRET}`) {
    return new Response('Unauthorized', { status: 401 });
  }
  // ... cron logic
}
```
