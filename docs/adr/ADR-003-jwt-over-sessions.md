# ADR-003 — JWT-based authentication (Phase 1)

**Status:** Accepted (Phase 1) · superseded in Phase 2 by SSO-issued tokens · 2026-04-30

## Context

Phase 1 needs an authentication scheme for the API. Options: stateless JWT, server-side sessions in Redis, opaque API tokens.

## Decision

**HS256 JWT** signed with a server-side secret. Phase 2 switches to IdP-issued tokens (SAML/OIDC) which we verify rather than mint.

## Why JWT for Phase 1

1. **Stateless.** API workers can scale without sticky sessions or shared session store.
2. **Self-describing.** `sub` and `org` claims let `get_tenant_context` resolve scope from the token alone, no DB hit needed before that. (We still hit the DB to verify the user is active, but we *can* short-circuit on bad tokens cheaply.)
3. **Operations.** No Redis for sessions in Phase 1 means one fewer thing to provision, monitor, back up.
4. **Phase 2 path.** Switching to SSO is orthogonal — verification logic for HS256 vs RS256/EdDSA is a swap; the rest of the request pipeline doesn't change.

## What we accept

- **Token revocation is hard.** Mitigated by short TTL (60 min) + tightening user invalidation: `User.is_active` checked on every request.
- **Token theft = full account compromise until exp.** Same as any bearer-token model. Mitigated by HTTPS, audit on suspicious geo, and session revocation hook (Phase 2: revoke a JWT family by jti).
- **Secret leak = global compromise.** `JWT_SECRET` lives in KMS-backed env; rotated quarterly via a rolling JWKS in Phase 2.

## Why not server-side sessions

Adds Redis as a critical path dependency. Doesn't materially improve security if we already ship audit + short TTL. Pinning sessions makes worker scaling fragile.

## Why not opaque API tokens (only)

We do support these for service accounts (long-lived, IP-restricted, individually revokable). They live alongside JWTs. But for human users JWT is leaner.

## Consequences

- `omni/tenancy/middleware.py` decodes JWT and queries User + memberships
- `JWT_SECRET` length enforced ≥ 32 chars at startup
- `iat` + `exp` checked; `aud` + `iss` checked in Phase 2 SSO swap
- Phase 2 supersedes this with: ADR-XXX (SSO) — to be written when M5 lands
