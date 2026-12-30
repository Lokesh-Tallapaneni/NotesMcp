# Install

This page installs NotesMCP on your computer. Most people install from source with `uv`, which works anywhere Python runs; the desktop app is an alternative for Windows and Linux that needs no Python or terminal.

## Requirements

- **Python 3.11 or newer.** The automated tests run on Python 3.11 and 3.12, on Linux and Windows. Its SQLite must be 3.39 or newer. If your system's is older (Ubuntu 22.04, for example), NotesMCP says so when it starts; run `uv tool install --managed-python .` in step 2 to use a Python that brings its own.
- **[uv](https://docs.astral.sh/uv/)**, the Python package manager the project uses (its lockfile is committed).
- **git**, to get the code.

## Install from source

1. Get the code:

    ```bash
    git clone https://github.com/Lokesh-Tallapaneni/NotesMcp.git NotesMCP
    cd NotesMCP
    ```

2. Install the `notesmcp` command:

    ```bash
    uv tool install .
    ```

    `uv` builds NotesMCP into its own environment and puts `notesmcp` on your `PATH`. If your shell then says it cannot find `notesmcp`, run `uv tool update-shell` and open a new terminal.

3. Check the installation:

    ```bash
    notesmcp --help
    notesmcp --doctor
    ```

    `--doctor` prints the settings NotesMCP resolved (secrets are redacted), creates or upgrades the database, checks each enabled source's saved sign-in, and exits. On a fresh folder it creates the database, so it is safe to run before the first start.

??? note "Running from the clone without installing"
    If you work on the code, or do not want a global command, run NotesMCP inside the clone instead:

    ```bash
    uv sync
    uv run notesmcp --web
    ```

    Every command on these pages then starts with `uv run`, for example `uv run notesmcp --doctor`.

### One command, several modes

`notesmcp` is a single program; a flag picks what it does.

| Command | What it does |
|---|---|
| `notesmcp` | Runs the stdio MCP server, the mode an MCP client starts by itself. |
| `notesmcp --web` | Runs the web server: the web dashboard, REST API, MCP over HTTP, live updates. Listens on `http://127.0.0.1:8765`. |
| `notesmcp --doctor` | Prints the resolved settings, migrates the database, exits. |
| `notesmcp --reset-password` | Clears the sign-in password so the master key signs in again. |
| `notesmcp --mint-key LABEL` | Makes an API key without opening the app and prints it once. |
| `notesmcp --backup DEST` | Writes a consistent copy of the SQLite database to a new file. |

The full list is in [Command line](../reference/cli.md).

## The desktop app

The desktop app runs the same server with a window and a tray icon, so you need no Python and no terminal. It exists for Windows (`NotesMCP.exe`, installed by a setup program) and Linux (an AppImage).

Each release on the [Releases page](https://github.com/Lokesh-Tallapaneni/NotesMcp/releases) has the Windows installer, the Linux AppImage and the Android app. The AppImage is one file for every 64-bit Intel or AMD distribution from about 2022 on: it starts on Ubuntu 22.04 and 24.04, Debian 12, Fedora, Arch, openSUSE Tumbleweed and Rocky Linux 9, and Debian 11 is too old for it. There is no desktop app for macOS. If no release is listed yet, or you use a Mac, install from source as above.

=== "Windows"

    1. Download the installer from the release and run it.
    2. Open NotesMCP like any other app. The window opens the first-run setup.
    3. Closing the window keeps NotesMCP running in the tray. The tray menu has **Open NotesMCP**, **Settings** and **Quit**.

    Commands that print, such as `--doctor` or `--mint-key`, go to `notesmcp-cli.exe`, which sits beside `NotesMCP.exe` in the install folder.

=== "Linux"

    1. Download the AppImage from the release and make it executable (the commands on this page call the file `NotesMCP.AppImage`; use the name of the file you downloaded):

        ```bash
        chmod +x NotesMCP.AppImage
        ./NotesMCP.AppImage
        ```

    2. The window opens the first-run setup. Closing it keeps NotesMCP running in the tray.

    On a server with no desktop, `./NotesMCP.AppImage --setup` asks the setup questions in the terminal, and `sudo ./NotesMCP.AppImage --install-service` installs it as a systemd service. See [Deploy](../deploy/index.md).

Only one copy runs at a time: opening the app again brings the running window forward. If another program already uses port 8765, the app takes the next free port and saves it in `config.toml`. The app checks for updates once a day and installs only downloads that match the release's signed manifest; see [Backups and upgrades](../deploy/backups-upgrades.md).

If the computer has no window engine (WebView2 on Windows, WebKitGTK on Linux), the app opens your browser at the same address instead.

### Desktop app flags

| Flag | What it does |
|---|---|
| `--background` | Starts with only the tray icon. |
| `--serve` | Runs the server without a window, for a service. |
| `--quit` | Stops the running desktop app. |
| `--mcp-bridge` | Relays MCP on stdin and stdout to the running NotesMCP, for AI tools that only speak stdio. |

Every other flag, such as `--doctor` or `--mint-key`, works as it does for `notesmcp`.

## Where your data lives

Both ways of installing keep your data outside the program folder, so reinstalling or upgrading never touches it.

| What | Default location |
|---|---|
| Database (`notes.db`) | Linux: `~/.local/share/notesmcp/`<br>Windows: `%LOCALAPPDATA%\notesmcp\`<br>macOS: `~/Library/Application Support/notesmcp/` |
| `config.toml` and `master.key` | Linux: `~/.config/notesmcp/`<br>Windows: `%LOCALAPPDATA%\notesmcp\`<br>macOS: `~/Library/Application Support/notesmcp/` |

`NOTESMCP_SQLITE_PATH` moves the database and `NOTESMCP_CONFIG_DIR` moves the config folder. Every setting is listed in [Settings](../reference/settings.md).

!!! danger "Keep a copy of the master key"
    `master.key` encrypts the sign-ins you save for your sources. Without it, NotesMCP cannot read the saved source credentials and you have to enter them again. Keep a copy away from the server; see [The master key](../deploy/security.md#the-master-key).

## Update an installation from source

Get the new code and install it again over the old one:

```bash
git pull
uv tool install --reinstall .
```

Restart `notesmcp --web` afterwards. Before a newer version changes the database, read [Backups and upgrades](../deploy/backups-upgrades.md).

## Next step

Start the server and sign in: [First run](first-run.md).
