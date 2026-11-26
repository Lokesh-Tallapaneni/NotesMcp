# F-17 — Authentication, API keys and access control

**Status:** Implemented.  
**Evidence:** `security/`, `web/pages/settings/security.py`, `web/api/settings.py`; tests `tests/security/`, `tests/web/test_sign_in_password.py`, `tests/web/test_web_ui_hardening.py`.

## 1. Problem and context
NotesMCP exposes personal information and can write to connected services. Every browser, mobile app and AI client needs an identity and a clear permission boundary. A compromised or over-scoped key must be revocable without changing other clients.

## 2. Goals and non-goals
**Goals:** Password-protect Settings, issue scoped API keys, authenticate remote clients, enforce permissions consistently across REST/MCP/messaging, support expiry and revocation, and apply browser origin/IP protections.

**Non-goals:** Multi-tenant enterprise identity management, SSO/SAML, organization roles or device management in v1.

## 3. Current behaviour
API keys support read, write and admin scopes, optional expiry, agent/person kind and revocation. Keys are stored as hashes rather than raw secrets. Settings access uses a master-key-derived sign-in and session. Settings mutations require appropriate session/CSRF or admin key. Browser guards include allowed-origin and allowed-IP/CIDR policies. Remote callers require bearer keys; loopback trust is configurable. Rate limiting and login backoff are applied. Legacy keys retain admin scope as documented.

## 4. Requirements and acceptance criteria
- **AUTH-01:** A valid key is authenticated on every request; revoked, expired and unknown keys return 401.
- **AUTH-02:** Read, write and admin operations enforce minimum scope and return 403 on insufficient scope.
- **AUTH-03:** Raw API key secrets are displayed only at creation and are not recoverable from the database.
- **AUTH-04:** Revoking a key prevents subsequent REST, MCP and agent operations.
- **AUTH-05:** Settings changes require an authorized Settings session with CSRF protection or an admin key.
- **AUTH-06:** Remote binds refuse unsafe unauthenticated access according to deployment configuration.
- **AUTH-07:** Rate-limit responses expose retry information.
- **AUTH-08:** Security diagnostics redact credentials and tokens.

## 5. Edge cases and quality
Handle expiry during active sessions, key rotation, lost devices, reverse proxies, spoofed forwarding headers, origin mismatch, CSRF attempts, lockout and stale verification caches. Cookie security must match HTTPS deployment. Avoid leaking whether a key prefix belongs to a valid key.

## 6. Alternatives and trade-offs
A single master key for all clients is easy but grants excessive privilege and makes revocation coarse. Per-client scoped keys allow least privilege and attribution. Loopback trust eases local setup but must be disabled or understood for phone/reverse-proxy deployments.

## 7. Assumptions and open questions
- Define whether legacy admin keys should be downgraded through a migration or remain grandfathered.
- Add stronger account recovery and optional MFA only if the product moves beyond personal deployment.
- Document the exact threat model for public internet exposure.

## 8. Revision history
- 2026-11-26 — Initial specification.
