# Omni Frontend — Phase 1 Skeleton

Minimal Next.js 14 (App Router) frontend matching the Phase 1 backend's API
surface 1:1. The point is to prove the full stack works end-to-end with
real permission filtering, not to ship pretty UI.

## What's here

```
frontend/
├── package.json              # next 14 + react 18 + ts 5 + tailwind 3
├── tsconfig.json
├── tailwind.config.ts
├── postcss.config.mjs
├── next.config.mjs           # rewrites /api/* → backend
├── lib/
│   ├── api.ts                # typed client for tenancy / files / audit
│   └── auth.tsx              # AuthProvider + useAuth hook
├── components/
│   ├── Shell.tsx             # nav + workspace switcher + role pill
│   └── WorkspaceSwitcher.tsx
└── app/
    ├── layout.tsx            # root, wires Shell + AuthProvider
    ├── globals.css           # tailwind + a few custom components
    ├── login/page.tsx        # paste-a-JWT (Phase 2 → SSO)
    ├── page.tsx              # home / dashboard
    ├── files/page.tsx        # file list with filter + visibility tabs
    ├── files/[id]/page.tsx   # file detail + visibility editor + delete
    ├── audit/page.tsx        # admin-only audit log viewer
    └── settings/page.tsx     # identity, workspaces, sign out
```

## Quick start

```bash
cd frontend
npm install
npm run dev
# → http://localhost:3000
```

The dev server proxies `/api/*` to `OMNI_API_URL` (default `http://localhost:8000`),
so CORS isn't an issue.

To get a JWT for the login page:

```bash
# in another terminal, from omni/ root
make seed-demo
python -m omni.cli mint-token --user-email henry@acme.com
```

Paste that JWT into the login page and you're in.

## Environment

| Var | Default | Purpose |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000` | Shown in footer; used for client-side hints |
| `OMNI_API_URL` | `http://localhost:8000` | Proxy target for `/api/*` rewrite |

## Phase 2 will replace

- Login page → SSO redirect (SAML/OIDC)
- Files page upload button → real multipart upload (OMNI-005)
- Files page search → server-side semantic search via pgvector
- New: question-answering page (RAG over knowledge)
- New: proposals page (collaborative restructure approvals)

## What this skeleton intentionally does NOT do

- Server-side rendering of authed pages (everything is client-rendered)
- Service worker / offline mode
- I18n (Phase 3+)
- Animations beyond Tailwind transitions
- Tests (added when more substantive logic lands)
