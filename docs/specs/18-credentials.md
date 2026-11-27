# F-18 — Credential management

**Status:** Implemented.  
**Evidence:** `credentials/`, `services/settings.py`, `web/pages/settings/sources.py`, `web/api/settings.py`; migrations `0003_credentials.sql`, `0004_app_settings.sql`; tests `tests/credentials/`, `tests/web/test_settings_source_credentials.py`.

## 1. Problem and context
Provider integrations require tokens and secrets. Users need to configure and rotate them without putting credentials in source code, command history or chat. Credentials must remain protected at rest and must be testable before they are activated.

## 2. Goals and non-goals
**Goals:** Store provider credentials encrypted; derive encryption keys from the configured master key; test credentials before saving; support environment-variable overrides; rotate the master key safely; redact secrets in logs and diagnostics.

**Non-goals:** Act as a general-purpose password manager, sync secrets to mobile clients, or expose decrypted credentials through normal REST/MCP tools.

## 3. Current behaviour
Settings UI supports source credentials and test-before-save health checks. Stored values are encrypted using Fernet with PBKDF2-SHA256 key derivation (480k iterations per README). Environment variables take precedence over UI-stored values. Source configuration can hot-reload. Master-key rotation re-encrypts stored credentials transactionally.

## 4. Requirements and acceptance criteria
- **CRED-01:** Credentials are encrypted before persistence.
- **CRED-02:** A failed provider health check does not replace a previously working credential.
- **CRED-03:** Environment variables override stored credentials and the UI indicates the override.
- **CRED-04:** Master-key rotation re-encrypts all stored credentials atomically or leaves the previous state intact.
- **CRED-05:** Diagnostics, error messages and logs redact secret values.
- **CRED-06:** Rotated credentials are used by subsequent source operations without requiring a full application restart where hot reload is supported.

## 5. Edge cases and quality
Handle missing master key, wrong master key, corrupt ciphertext, interrupted rotation, stale environment overrides, provider token expiry and revoked credentials. Backups must include the master-key recovery plan; an encrypted DB without its key cannot be decrypted.

## 6. Alternatives and trade-offs
Environment-only configuration is automation-friendly but awkward for personal users. Database storage improves usability but increases key-management responsibility. The chosen design supports both, with env precedence and encrypted-at-rest UI values.

## 7. Assumptions and open questions
- Define a supported master-key backup and recovery procedure.
- Decide whether credentials need per-source encryption keys or versioned key envelopes.
- Clarify how hot reload behaves when multiple source syncs are in flight.

## 8. Revision history
- 2026-11-26 — Initial specification.
