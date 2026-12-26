# Security checklist

This page is for anyone running NotesMCP where other devices can reach it. It explains the secrets you hold, how access is controlled, and what NotesMCP does not protect against, and it ends with a checklist to go through before you open the server.

## The master key

The master key is one secret. NotesMCP looks for it in this order:

1. the `NOTESMCP_MASTER_KEY` environment variable, which always wins when set;
2. the file `master.key` in the config folder (`NOTESMCP_CONFIG_DIR`, by default `%LOCALAPPDATA%\notesmcp` on Windows, `~/Library/Application Support/notesmcp` on macOS, `~/.config/notesmcp` on Linux);
3. otherwise it generates a random key and writes it to that file, readable only by its owner.

`notesmcp --doctor` prints which one is in use and where the file is, never the key itself. Settings › Master key shows the same.

| Depends on the master key | Does not depend on it |
|---|---|
| Source credentials saved in Settings (GitHub tokens, Notion keys and so on), encrypted with it | Notes, tasks, projects, tags and records |
| The browser sign-in cookie, signed with it: a new key signs every browser out | API keys (stored only as SHA-256 hashes) |
| Signing in to Settings before a password is set | The sign-in password (stored as a scrypt hash) |
| Signing secrets of outbound webhooks and automation channels, saved beside the source credentials | |
| The sign-in code secret, when sign-in codes are on | |

!!! danger "Losing the master key loses the saved source credentials"
    Nothing you wrote is lost and the server still starts, but every saved source credential becomes unreadable. Keep a copy of the key somewhere other than the server, such as a password manager, and never in the same place as your database backups.

**If the key is lost:**

1. Create a new one: delete `master.key` and start the server (a new one is generated), or set `NOTESMCP_MASTER_KEY`.
2. Sign in again. Sources whose credentials can no longer be decrypted show as not connected; the log names each affected source and field, never the value. If sign-in codes were on, they stop working too: run `notesmcp --reset-password` (on Postgres, with the server stopped), sign in, and set them up again.
3. Under Settings › Sources, enter each affected source's credentials again. Saving replaces the unreadable values.
4. Run `notesmcp --doctor`: it reports "FAIL: its saved credentials cannot be read with this master key" for each source you have not re-entered yet.

**Changing the key on purpose:** under Settings › Master key, choose **Change key…**, enter the current key and the new one twice, and confirm with **Change key and sign everyone out**. Every saved credential is re-encrypted under the new key in one transaction, so a mistake cannot half-change the store, and every browser has to sign in again. Then run `notesmcp --doctor` to confirm the credentials decrypt. Replace the copy of the key you keep off the server with the new one. Keep the old key too, stored apart from your backups like the current one, and note which backups were taken before the change: restoring such a backup needs the old key to read that backup's saved credentials.

!!! warning "Turn sign-in codes off before changing the key"
    Changing the key re-encrypts the saved credentials but not the sign-in code secret, so with sign-in codes on, neither app codes nor recovery codes are accepted afterwards. Turn sign-in codes off under Settings › Sign-in first, change the key, then set the codes up again. If you are already locked out this way, run `notesmcp --reset-password` on the computer that runs NotesMCP (on Postgres, stop the server first and start it again afterwards): it clears the password and the codes, and the new master key signs in.

If the key comes from `NOTESMCP_MASTER_KEY`, Settings › Master key is information only: the variable wins at every start. To change it, change the variable, restart, and enter your source credentials again.

## API keys

Every device and AI tool that connects from another computer needs an API key, sent as `Authorization: Bearer nmcp_...` (or the `X-NotesMCP-API-Key` header). Create keys under Settings › API keys (**New key**) or on the server with `notesmcp --mint-key LABEL`. The key is shown once.

Each key has a scope and a kind:

| Scope (in Settings) | `--scope` | May do |
|---|---|---|
| Read only | `read` | Find and read notes and tasks; changes nothing. |
| Read and change | `write` | Also add, edit and complete items. |
| Everything | `admin` | Also manage keys, sources and settings. Cannot be limited to projects. |

| Kind (in Settings) | `--kind` | Its changes |
|---|---|---|
| An AI tool | `agent` | Shown in Review for you to keep or revert. |
| An app I use myself | `person` | Apply directly and count as yours. |

Good practice:

- One key per device or tool, named after it, so you can revoke one without touching the others.
- The least scope that works. An AI tool key can also be limited to some projects or actions (**Limit to some projects or actions**); a key acting as you cannot.
- An expiry where it makes sense (`--expires-days`, or **Expires** in the dialog).
- To rotate a key: create the new one, update the client, then revoke the old one (Revoke asks you to type the key's name). Revoking takes effect on the key's next call.

See [API keys](../ai/api-keys.md) for the full guide.

## Sign-in for the web dashboard

Under Settings › Sign-in:

- **Password.** Until you set one, you sign in with the master key. A password must have at least 10 characters and must not be the master key. Saving it signs out every browser and every phone that signed in with the password.
- **Sign-in codes.** **Set up** adds a second step: after the password, a six-digit code from an authenticator app. You get 10 one-time recovery codes, shown once; save them. Each code works once. Turning codes off needs a current code or a recovery code.
- **Who has to sign in?** **Everyone** asks for the password on every page, on this computer too. **Only other computers** lets pages open without signing in on this computer; Settings always asks, and other computers always need a key or a sign-in.
- **Sign out every browser…** ends every signed-in browser, this one included, for example after losing a device. API keys keep working.

Failed sign-ins back off and are rate limited per client.

**Locked out?** Run `notesmcp --reset-password` on the computer that runs NotesMCP. It clears the password and the sign-in codes, so the master key signs in again. On Postgres the running server holds the database, so stop the server, run the command, then start the server again.

### Limit by website or address

Under Settings › Sign-in › **Limit by website or address**:

| Field | Effect |
|---|---|
| Websites allowed to use the API (one per line) | Browser origins (`https://notes.example.com`) allowed to call the API. Empty allows only pages served by NotesMCP itself. |
| Only these computers (one per line) | IP addresses or CIDR ranges allowed to connect. Empty allows every address. |
| I run NotesMCP behind a proxy on this computer | Makes the address list check the visitor's address forwarded by a proxy on this computer, instead of the proxy's. Turn it on only if a proxy you control forwards it. |

Addresses forwarded by proxies named in `NOTESMCP_TRUSTED_PROXIES` are always used for the check.

## Network exposure

- **Loopback by default.** NotesMCP listens on `127.0.0.1` unless you choose otherwise in Settings › Network or set `NOTESMCP_WEB_HOST`.
- **No key, no public bind.** On any other address it refuses to start until at least one API key exists.
- **`NOTESMCP_REQUIRE_AUTH=1`** makes every `/api`, `/mcp` and `/metrics` call carry a key, even from this computer (a browser signed in to the web dashboard may still use `/api`). Set it on servers behind a proxy.
- **Internet mode has its own listener.** With Settings › Network › The internet, your tunnel or Caddy connects to a second loopback port (`8766` by default) where every caller counts as remote, whatever its address or headers. The main port stays on `127.0.0.1`.
- **Trusted proxies only.** Forwarded headers are believed only from addresses in `NOTESMCP_TRUSTED_PROXIES` (or from a loopback peer with `NOTESMCP_TRUST_PROXY_HEADERS=1`). A proxy setup that makes every request look local would defeat the key check.
- **Trust-widening switches are environment-only.** `NOTESMCP_TRUSTED_PROXIES`, `NOTESMCP_TRUST_PROXY_HEADERS`, `NOTESMCP_ALLOWED_HOSTS`, `NOTESMCP_ALLOW_UNAUTHENTICATED_API` and `NOTESMCP_DISABLE_GATING` stop startup if found in NotesMCP's `.env` or `config.toml`.
- **Browser requests are checked.** State-changing requests need a same-origin marker; cross-site requests and keyless requests with an unexpected `Host` header are refused.

See [Reaching your server](network.md) for the setups.

## Managed agents

Managed agents (the Agents page) can run commands on the computer that runs NotesMCP. While at least one exists:

- a call from this computer no longer counts as you: the dashboard asks you to sign in, and scripts need a key for the API.

Whatever the number of agents:

- adding an agent needs a signed-in browser or a key, not only a call from this computer;
- changing an agent works only from this computer;
- giving an agent full access, adding one whose runtime runs commands without asking, and browsing this computer's folders to pick its working folder also work from another device when you are signed in to the web dashboard, never with an API key. Your dashboard password then protects the whole computer: use a strong one and turn on sign-in codes;
- deleting an agent works from any device, since it only takes power away.

Deleting the last agent restores the earlier behaviour. See [Agents](../agents/index.md) and [Permissions](../agents/permissions.md).

## Outbound connections

- **Outbound webhooks** (Settings › Webhooks, a person key with admin scope) refuse private, loopback and LAN addresses. `NOTESMCP_WEBHOOKS_ALLOW_PRIVATE=1` allows them, for a receiver on your own network; leave it off otherwise, since a webhook could then be pointed at a service only the server can reach. See [Webhooks](../guide/webhooks.md).
- **Pictures in notes** from other sites are fetched by the server through a guarded proxy (public addresses only, images only, 5 MB), never by the browser or phone. `NOTESMCP_REMOTE_IMAGES=0` turns this off and shows such pictures as links.
- **Provider plugins** (`NOTESMCP_PLUGINS=1`) run inside the server process, like built-in sources. Code in that process can reach anything the server can, including decrypted credentials. Install only plugins you would run as the server's own code, and leave the setting off when you need none.

## Escape hatches

| Setting | Effect | Use |
|---|---|---|
| `NOTESMCP_DISABLE_GATING=1` | Turns off the web dashboard's sign-in and the **Limit by website or address** lists. API keys are still checked for `/api` and `/mcp`. | Only when you are locked out of the web dashboard and `notesmcp --reset-password` does not help, on the computer itself, for one start. Remove it afterwards. |
| `NOTESMCP_ALLOW_UNAUTHENTICATED_API=1` | Lets the server listen publicly with no key; while no key exists, a caller without a key acts as a reviewed write agent. | Leave unset. |

## What NotesMCP does not do

- **No encryption in transit on its own port.** The server speaks plain HTTP. Beyond this computer, use HTTPS (internet mode, Caddy, nginx, a tunnel) or a VPN.
- **No encryption at rest.** Anyone who can read the data folder or the database can read your notes. Only saved source credentials, webhook and automation signing secrets, and the sign-in code secret are encrypted.
- **No protection against a determined flood.** Rate limits stop casual abuse, not a denial-of-service attack.
- **One owner.** It is not a multi-tenant service.

## Never expose

- `master.key`, `.env` files, and the environment variables that hold `NOTESMCP_MASTER_KEY` or `NOTESMCP_DATABASE_URL`.
- The data folder or volume (database, attachments, backups).
- NotesMCP's port directly to the internet over plain HTTP. Put HTTPS in front of it.
- The main port in internet mode: only the tunnel or Caddy should reach the public listener, and nothing outside should reach either port directly.
- Your Postgres server to the internet beyond what your provider requires.
- A setup with `NOTESMCP_DISABLE_GATING` or `NOTESMCP_ALLOW_UNAUTHENTICATED_API` left on.

## Checklist

Before you open the server to other devices:

1. A copy of the master key is stored away from the server and its backups.
2. In Docker or on a host without a persistent config folder, `NOTESMCP_MASTER_KEY` is set.
3. A sign-in password is set (Settings › Sign-in), and sign-in codes are on with the recovery codes saved.
4. Every device and tool has its own key with the least scope it needs; unused keys are revoked.
5. Traffic from other devices goes over HTTPS or a VPN.
6. Behind a proxy: `NOTESMCP_REQUIRE_AUTH=1`, `NOTESMCP_TRUSTED_PROXIES` names only the proxy, and the app port is not reachable except through it.
7. `NOTESMCP_DISABLE_GATING` and `NOTESMCP_ALLOW_UNAUTHENTICATED_API` are unset.
8. `NOTESMCP_WEBHOOKS_ALLOW_PRIVATE` and `NOTESMCP_PLUGINS` are off unless you need them.
9. Backups run, and you have done the [restore drill](backups-upgrades.md#restore-drill) once.
10. `notesmcp --doctor` passes.
