# First run

This page walks you through starting NotesMCP for the first time: choosing a sign-in password, deciding who can reach it, and connecting your first source. It assumes you have [installed](install.md) the `notesmcp` command. If you use the desktop app, its window opens the same setup for you, so skip to [Choose a sign-in password](#choose-a-sign-in-password).

## Start the server

Run the web server:

```bash
notesmcp --web
```

On a first run it prints a block like this:

```text
  NotesMCP is running.

    Open      http://127.0.0.1:8765
    First time? Choose a sign-in password here (works only on this computer):
              http://127.0.0.1:8765/setup?token=...

  The master key is in ~/.config/notesmcp/master.key. It encrypts your source credentials; keep it safe.
  Connect Claude or a phone: Settings > MCP server, or open http://127.0.0.1:8765/welcome.
```

By default NotesMCP listens only on `127.0.0.1`, port `8765`, so nothing outside this computer can reach it yet. Leave the terminal open: stopping the command stops the server.

### The master key

On its first start NotesMCP makes a random master key and saves it as `master.key` in the config folder; the printed block says where. The master key encrypts the source sign-ins you save, signs browser sessions, and can be used to sign in until you choose a password.

NotesMCP looks for the key in this order:

1. The `NOTESMCP_MASTER_KEY` environment variable.
2. The `master.key` file in the config folder (`NOTESMCP_CONFIG_DIR`, or the default folder listed in [Install](install.md#where-your-data-lives)).
3. If neither exists, it makes a new key and writes `master.key`.

!!! danger "Keep a copy of the master key"
    If you lose the master key, the saved source sign-ins cannot be decrypted and you must enter them again. Keep a copy away from the server; [The master key](../deploy/security.md#the-master-key) covers what depends on it and how to change it.

## Choose a sign-in password

1. Open the setup address from the printed block, on the same computer that runs NotesMCP. The address carries a one-time token, and setup refuses visitors from other computers.
2. Type a password of at least 10 characters, then repeat it. It must differ from the master key.
3. Under **Who has to sign in?** pick one:

    | Choice | What it means |
    |---|---|
    | **Everyone** (recommended) | Every page asks for your password, on this computer too. Programs on this computer still reach the API and MCP without a key. |
    | **Only other computers** | Pages open without signing in on this computer. Settings always ask, and other computers always need a key or a sign-in. |

4. Select **Set password and continue**.

??? note "The setup page says the link has expired, or asks for the link"
    If you open `http://127.0.0.1:8765` instead of the setup address, NotesMCP shows **Finish setting up NotesMCP** and asks for the link it printed. Every restart prints a new link and the old one stops working, so copy the whole `/setup?token=...` address printed under the line "First time? Choose a sign-in password" at the latest start.

    - Started in a terminal: the link is in that window.
    - Running in Docker: `docker logs` with the container's name shows it.
    - Running as a service: it is in the service's log.

    You can also select **sign in with the master key** and set a password later in **Settings › Sign-in**, or **do this later**, which opens Today in this browser and keeps the setup link working.

## Decide who can reach NotesMCP

After the password, setup asks **Where can NotesMCP be reached from?**

| Choice | Use it when |
|---|---|
| **This computer only** | You use NotesMCP only on this computer. Programs here need no key. This is the default. |
| **My home network** | Your phone or another computer on your Wi-Fi should connect. NotesMCP makes the phone's key now and shows a QR code. Traffic stays on your network, without HTTPS. |
| **The internet** | You want to reach NotesMCP from anywhere. HTTPS and a key or a sign-in are always required. You choose **How it is reached** (**My own domain**, offered only where NotesMCP can open ports 80 and 443, or **A tunnel I already use**) and enter the **Public address**, such as `https://notes.example.com`. |

Select **Continue** to save the choice. If you chose **My home network**, the phone's QR code appears first; select **Continue** again once you have scanned it, or come back to it later from **Settings › MCP server** (see [The phone app](phone.md)).

The desktop app also offers **Start NotesMCP when I sign in** here, which keeps it in the tray so AI tools and your phone can reach it.

!!! note "A new choice needs a restart"
    Opening NotesMCP to your network or the internet changes the address it listens on. The desktop app restarts itself when you select **Finish** at the end of setup, and in Settings it offers **Restart now**. With `notesmcp --web`, stop it with ++ctrl+c++ and start it again. You can change the choice at any time in **Settings › Network**. If `NOTESMCP_WEB_HOST` is set in the environment, it decides instead, and Settings says so.

Opening NotesMCP beyond this computer is covered in detail in [Reaching your server](../deploy/network.md) and [Security checklist](../deploy/security.md).

## Connect an AI tool

The last setup step, **Connect an AI tool**, gives you the text to paste into Claude Code, Claude Desktop, Cursor or another MCP client. It is described in [Connect an AI client](connect-ai.md). You can skip it now and do it later from **Settings › MCP server**.

Select **Finish** to open the Welcome page.

## The Welcome page

Welcome (`/welcome`) is a short checklist that tracks what you have done:

1. **Write your first note or task.** Press ++c++ anywhere, or capture on Today. On a touch screen, tap **+** on any list.
2. **Connect a source.** Optional: pull in work from the tools you already use. **Skip this step** marks it skipped in this browser, and **Undo** brings it back.
3. **Connect an agent.** Its **Connect an AI tool** button opens **Settings › MCP server**. The step is done once any AI tool has connected.
4. **Jump anywhere with Ctrl K** (⌘K on a Mac). The command palette searches items, tags and pages from one box. Touch screens do not show this step.

When every step is done or skipped, Welcome says **You're set up** and offers **Open Today**.

## Connect your first source

NotesMCP starts with **Local notes**, which need no sign-in. To bring in another tool:

1. Open **Connect a source** from the Welcome page, or go to `/settings/connect`.
2. Pick a tool and select **Connect**. Services (GitHub, Todoist, Notion, Azure DevOps) sync both ways; file feeds (Dropbox, Amazon S3, Google Drive), listed under **Imported files**, are task files NotesMCP reads on each sync and never writes to.
3. Fill in the sign-in fields and select **Test connection**. NotesMCP checks the credentials with the provider before saving them, encrypted with the master key.
4. Select **Run first sync** to pull your existing items in, or **Skip for now**. Later syncs fetch only what changed.
5. Select **See your items** to open them, or **Go to Sources** to watch sync health.

What each source needs, such as a token and its permissions, is on its own page under [Sources](../sources/index.md). You can change or remove a sign-in later in **Settings › Sources**.

!!! tip "A source is missing from the list"
    NotesMCP offers every registered source unless `NOTESMCP_SOURCES` lists only some of them. Add the source's name to that comma-separated list, or remove the variable, and restart NotesMCP.

!!! tip "Credentials are locked"
    If Connect a source says **Your source credentials are locked**, this run has no master key to decrypt them. Put the key back in `NOTESMCP_MASTER_KEY` or the `master.key` file and restart NotesMCP.

## Signing in later

- Sign in at `/settings/login` with your password. Until you choose one, the master key signs in.
- **Settings › Sign-in** changes the password, turns on sign-in codes from an authenticator app, and signs out every browser.
- Forgot the password? Run `notesmcp --reset-password` on the computer that runs NotesMCP. The master key then signs in again, and sign-in codes are turned off.

## Next step

Give an AI tool access to your notes: [Connect an AI client](connect-ai.md).
