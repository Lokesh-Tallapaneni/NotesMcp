# F-14 — Model Context Protocol interface

**Status:** Implemented.  
**Evidence:** `mcp_server/`, `mcp_surface.py`, `agents/mcp_instructions.py`, `tests/mcp_server/`, `tests/security/test_mcp_tool_scopes.py`.

## 1. Problem and context
AI clients need a structured way to discover and operate on NotesMCP information. MCP exposes the domain capabilities without requiring each agent to integrate separately with every provider.

## 2. Goals and non-goals
**Goals:** Expose read, write, search, organization, relationship, sync and agent tools through stdio and HTTP transports; keep tool schemas understandable; enforce the same identity and scope checks as REST.

**Non-goals:** Run model inference inside NotesMCP, guarantee compatibility with every MCP host, or allow tools to bypass domain services.

## 3. Current behaviour
The CLI default starts stdio MCP; `notesmcp --web` exposes HTTP and `/mcp`. Toolsets can be full, core or search. Search tool discovery supports `search_tools`, `describe_tools` and `run_tools`. API-key identity and scope apply to MCP calls. The README reports the measured listing size (about 105 KB for the full set in 2026-12; `scripts/tool_listing_report.py` measures it) and documents full ULID IDs.

## 4. Requirements and acceptance criteria
- **MCP-01:** Each published tool has a stable name, description, input schema and typed result/error behaviour.
- **MCP-02:** Tool operations use the same domain services and authorization rules as REST.
- **MCP-03:** Read, write and admin scopes are enforced on every tool call.
- **MCP-04:** Unknown arguments and invalid values return actionable validation errors.
- **MCP-05:** Configured toolsets expose only the documented tool set.
- **MCP-06:** Stdio sessions without a key receive an isolated agent identity; keyed sessions use the key's identity.
- **MCP-07:** MCP instructions describe safe workflows and do not claim unsupported capabilities.

## 5. Edge cases and quality
Handle host disconnects, invalid/revoked keys, long tool lists, large result sets, pagination and provider outages. Keep tool descriptions concise enough for model context budgets. Avoid blocking the event loop during synchronous or slow provider operations.

## 6. Alternatives and trade-offs
One large toolset is discoverable but consumes context. Toolset profiles and search-based discovery reduce token cost at the expense of an extra discovery step. stdio is convenient for local clients; HTTP is suitable for remote access but requires explicit authentication and secure deployment.

## 7. Assumptions and open questions
- Track MCP protocol version compatibility against supported clients.
- Decide whether tool schemas should be versioned independently from the REST API.
- Add explicit response schemas where current plain-dict routes are not described in OpenAPI.

## 8. Revision history
- 2026-11-26 — Initial specification.
