# Reference

Exact lists of everything you can set, run and call: settings, commands, MCP tools, REST routes, sources and error codes. Use these pages when you need a precise name, default or limit; the guides elsewhere explain how to use them.

!!! info "Generated from the code on every build"
    Every page below except this one is built from the NotesMCP source code each time the documentation is built: the settings model, the command-line parser, the tools the MCP server publishes, the web server's OpenAPI document, the provider registry and the error classes. They always match the version they ship with, and no one edits them by hand.

| Page | What it lists | Read it when you |
|---|---|---|
| [Settings](settings.md) | Every `NOTESMCP_*` setting with its type, default and meaning; where settings are read from and in what order; retired names that stop startup | configure a server by hand, in a shell, `.env`, container or `config.toml` |
| [Command line](cli.md) | Every flag and subcommand of the `notesmcp` program | run the server by hand, mint a key, back up or move a database |
| [MCP tools](mcp-tools.md) | Every MCP tool with its arguments, hints and matching HTTP route; the `full`, `core` and `search` toolsets | write prompts or code against the tools, or choose what an agent may see |
| [REST API](rest-api.md) | Every HTTP route, grouped by area, with the key scope and action group it needs and the MCP tool that matches it | call the server from a script or another program |
| [Sources](sources.md) | Every built-in source: what NotesMCP can change in it, its credentials and webhook support | check whether a source supports an action, or set credentials by variable |
| [Error codes](errors.md) | Every error code with its HTTP status, and the error body all surfaces answer with | handle errors in a script, integration or agent prompt |

## Conventions

- Names are shown exactly as the code spells them. A setting's `config.toml` key is its variable name without `NOTESMCP_`, in lower case.
- REST paths in the API tables are relative to `/api/v1`. Routes under `/api/ui` feed the app's own pages and change with them; do not build integrations on them.
- Examples use placeholders: `YOUR_TOKEN` for an API key and `notes.example.com` for your server's address.
