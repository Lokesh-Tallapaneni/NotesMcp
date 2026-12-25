# Reaching your server

This page explains how other devices reach NotesMCP: your phone on the same Wi-Fi, your laptop from anywhere, or AI tools on another computer. Read it before you open NotesMCP beyond the computer it runs on.

There are two ways to set this up:

- **Settings › Network**, which chooses between three modes and, for the internet, sets up HTTPS with your own domain or a tunnel. This suits the desktop app and a plain install.
- **Your own reverse proxy** (Caddy, nginx) in front of the server, configured with environment variables. This is what the [Docker](docker.md) and [Render](render-supabase.md) setups do.

## Settings › Network

Under Settings › Network, choose where NotesMCP can be reached from:

| Choice | Listens on | Who can connect | Encryption |
|---|---|---|---|
| **This computer only** (default) | `127.0.0.1` | Programs on this computer, without a key. | Not needed: traffic never leaves the computer. |
| **My home network** | `0.0.0.0` (every interface) | Phones and computers on your network, with a key. | None: plain HTTP on your network. |
| **The internet** | `127.0.0.1`, plus a second listener for the public side | Anyone with a key or a sign-in, through HTTPS. | HTTPS, always. |

The choice is saved in `config.toml` (in the NotesMCP config folder) and takes effect when the server restarts. The desktop app offers **Restart now**; otherwise stop NotesMCP and start it again. On a server with no browser, the packaged app's `--setup` asks the same question in the terminal.

!!! note "When the choice is read-only"
    If `NOTESMCP_WEB_HOST` is set in the environment (the Docker image and the Render Blueprint set it), Settings › Network cannot change where NotesMCP listens: it shows the saved choice as information and says `NOTESMCP_WEB_HOST` is set where NotesMCP starts. Change it there.

### This computer only

NotesMCP listens on `127.0.0.1`. Programs on this computer, such as Claude Code or Claude Desktop, connect without a key. Choose this unless you use NotesMCP from your phone or another computer.

Programs on this computer need a key too when `NOTESMCP_REQUIRE_AUTH=1` is set (for `/api`, `/mcp` and `/metrics`). Once a managed agent exists on the Agents page, they need one for the API: an agent can run commands here, so a call from this computer no longer counts as you, and the dashboard asks you to sign in.

### My home network

NotesMCP listens on every interface, so devices on your network reach it at `http://<this computer's address>:8765`. Saving this choice also makes a key for your phone and shows it as a QR code: on the phone app's **Connect to your server** screen, tap **Scan QR code**. The key in the code is shown only once, and its changes apply directly, as yours.

- Traffic is plain HTTP. Use this only on a network you trust.
- On Windows, the system asks once whether NotesMCP may use the network: choose Allow, for private networks.
- If the computer has no network address at that moment, no QR code is made; connect to your Wi-Fi, then open Settings › MCP server and use Connect a phone.

A VPN such as Tailscale works the same way: in this mode NotesMCP also listens on the VPN address, and the VPN encrypts traffic between your devices.

### The internet

In this mode the main port stays on `127.0.0.1`, and NotesMCP opens a second listener on `127.0.0.1:8766` (`public_port`). Your HTTPS front end connects only to that second port. On it, every caller counts as remote, whatever its address or forwarding headers say, so a key or a sign-in is always needed. This matters for tunnels that connect from `127.0.0.1` and add no headers: on the main port, every internet caller would look local.

Choose **How it is reached**, and enter the **Public address** (it must start with `https://`, for example `https://notes.example.com`):

=== "My own domain"

    NotesMCP runs Caddy, which gets a free certificate for your domain and renews it.

    1. Point the domain's DNS at your public address.
    2. On your router, forward ports 80 and 443 to this computer.
    3. Choose **My own domain**, enter the address, and save. NotesMCP checks that the name resolves and downloads Caddy once.

    Requirements and details:

    - Ports 80 and 443 must be free. Outside Windows this needs root, or on Linux the system service installed with `--install-service` as root; otherwise only the tunnel option is offered.
    - A packaged build downloads the Caddy version published with its own release and installs it only if the release's signed manifest vouches for it. A source install uses the `caddy` program on your `PATH`; install it yourself.
    - Caddy keeps its program, certificates and log in a `caddy` folder beside the database.
    - If HTTPS cannot start, the app and local tools keep working and Settings › Network shows what went wrong.
    - `NOTESMCP_CADDY_INTERNAL_CA=1` makes Caddy use its own certificate authority instead of a public one: for testing, or a private network whose devices trust that authority.

=== "A tunnel I already use"

    Point Cloudflare Tunnel, Tailscale Funnel or your own reverse proxy at `http://127.0.0.1:8766`, then paste the https address it gives you as the **Public address**.

    If another program already uses port 8766, NotesMCP refuses to start in this mode and says so. Free the port, or set `public_port` in `config.toml` (and point the tunnel there).

## Behind your own reverse proxy

Use this when a proxy you run (Caddy, nginx, Traefik) ends TLS and forwards to the main port. The Docker setup does exactly this.

Set these in the server's environment:

| Setting | Value | Why |
|---|---|---|
| `NOTESMCP_REQUIRE_AUTH` | `1` | Every `/api`, `/mcp` and `/metrics` call needs a key, even from the proxy's address. |
| `NOTESMCP_TRUSTED_PROXIES` | The proxy's address, for example `127.0.0.1` | Forwarded headers are believed only from these comma-separated addresses. |
| `NOTESMCP_WEB_HOST` | `127.0.0.1` when the proxy is on the same machine | Nobody reaches the app except through the proxy. |
| `NOTESMCP_COOKIE_SECURE` | `auto` (default) | The sign-in cookie is marked `Secure` when the browser used https, as reported by a trusted proxy. Use `on` when TLS ends at a proxy you cannot declare. |

From a trusted proxy, the server takes the browser's address (the right-most `X-Forwarded-For` entry, which the proxy appended) and `X-Forwarded-Proto`. That gives each visitor their own rate-limit bucket and sign-in backoff, marks the cookie `Secure`, and sends `Strict-Transport-Security` over https.

`NOTESMCP_TRUST_PROXY_HEADERS=1` is the older switch for a proxy on the same machine: it believes the headers from a loopback peer. With neither setting, any request carrying `X-Forwarded-For`, `Forwarded` or `X-Real-IP` is treated as remote: it needs a key and is never mistaken for this computer, but every visitor shares the proxy's address for rate limits.

!!! warning "Set these in the process environment"
    `NOTESMCP_TRUSTED_PROXIES`, `NOTESMCP_TRUST_PROXY_HEADERS` and `NOTESMCP_ALLOWED_HOSTS` widen who the server trusts, so NotesMCP reads them from the process environment only and refuses to start if it finds them in its `.env` file or `config.toml`. Use systemd `Environment=`, Docker Compose `environment:` or `env_file:`, or your platform's environment settings.

Whatever proxy you use, it must:

- allow responses to take longer than 60 seconds: agents long-poll for messages for up to 60 seconds (the examples use 120 s),
- not buffer `/api/v1/events`, the live update stream (it stays open),
- pass the original `Host` header,
- accept request bodies up to 8 MiB, the server's own limit,
- pass WebSocket upgrades on `/api/v1/messages/ws` and keep that connection open: `notesmcp agent listen` and `agent channel` use it (Caddy does both by default; the nginx example has a block for it).

=== "Caddy"

    ```text title="Caddyfile"
    notes.example.com {
        encode zstd gzip

        reverse_proxy 127.0.0.1:8765 {
            # agent long-polls take up to 60 s and /api/v1/events is a long-lived stream
            flush_interval -1
            transport http {
                read_timeout 120s
                response_header_timeout 120s
            }
        }
    }
    ```

    Caddy sends `X-Forwarded-For` and `X-Forwarded-Proto` by itself.

=== "nginx"

    ```nginx title="nginx site (from deploy/nginx.conf.example)"
    server {
        listen 443 ssl http2;
        server_name notes.example.com;
        # ssl_certificate / ssl_certificate_key ...

        client_max_body_size 8m;

        location / {
            proxy_pass http://127.0.0.1:8765;
            proxy_http_version 1.1;
            proxy_set_header Host $host;
            # The app trusts the right-most entry, which is the address nginx saw.
            proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
            proxy_set_header X-Forwarded-Proto $scheme;
            # agent_recv long-polls up to 60 s: the read timeout must be longer.
            proxy_read_timeout 120s;
            proxy_send_timeout 120s;
        }

        # Server-sent events: no buffering, no short timeout.
        location /api/v1/events {
            proxy_pass http://127.0.0.1:8765;
            proxy_http_version 1.1;
            proxy_set_header Host $host;
            proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
            proxy_set_header X-Forwarded-Proto $scheme;
            proxy_set_header Connection "";
            proxy_buffering off;
            proxy_cache off;
            proxy_read_timeout 3600s;
        }
        # The agents' message channel (notesmcp agent listen and channel) is a WebSocket: pass the
        # upgrade through and keep the idle connection open.
        location /api/v1/messages/ws {
            proxy_pass http://127.0.0.1:8765;
            proxy_http_version 1.1;
            proxy_set_header Host $host;
            proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
            proxy_set_header X-Forwarded-Proto $scheme;
            proxy_set_header Upgrade $http_upgrade;
            proxy_set_header Connection "upgrade";
            proxy_read_timeout 3600s;
        }
    }
    ```

=== "systemd unit"

    ```ini title="/etc/systemd/system/notesmcp-web.service"
    [Unit]
    Description=NotesMCP web server
    After=network.target

    [Service]
    User=notesmcp
    WorkingDirectory=/opt/notesmcp
    # master.key and config.toml are read from (or first written to) this folder.
    Environment=NOTESMCP_CONFIG_DIR=/etc/notesmcp
    Environment=NOTESMCP_REQUIRE_AUTH=1
    Environment=NOTESMCP_TRUSTED_PROXIES=127.0.0.1
    ExecStart=/usr/local/bin/uv run notesmcp --web
    Restart=on-failure
    RestartSec=3

    [Install]
    WantedBy=multi-user.target
    ```

    The `notesmcp` user needs write access to `/etc/notesmcp` for the first start, when the master key is generated, or set `NOTESMCP_MASTER_KEY` instead.

### A proxy that forwards a public host name

Without a key, a call from this computer is accepted only when its `Host` header is `localhost`, `127.0.0.1` or `::1`; others are refused with `browser_request_refused`. This stops a web page from reaching the API through DNS rebinding. If a local proxy forwards keyless requests with your public host name, list that name in `NOTESMCP_ALLOWED_HOSTS` (comma-separated). With `NOTESMCP_REQUIRE_AUTH=1`, every call needs a key anyway and this does not apply.

## What happens when you open the server

- **It refuses to start on a non-loopback address until at least one API key exists.** Mint one first with `notesmcp --mint-key LABEL`. `NOTESMCP_ALLOW_UNAUTHENTICATED_API=1` overrides this; leave it unset (with it, while no key exists, a caller without a key acts as a write agent whose changes are listed in Review).
- **The API and MCP need a key from any other computer**, sent as `Authorization: Bearer nmcp_...` or `X-NotesMCP-API-Key`.
- **Pages need a sign-in from another computer**: the password set under Settings › Sign-in, or the master key while no password is set. Settings always asks for a sign-in.
- **Sign-in attempts back off after failures** and are rate limited per client.

For the full list of protections and the checks to make, see the [Security checklist](security.md).
