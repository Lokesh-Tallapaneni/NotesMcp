# F-24 — Hybrid agent execution control plane

**Status:** Proposed; agent messaging exists, process execution does not form part of the reviewed baseline.  
**Related implemented capability:** F-15 Agent-to-agent messaging.

## 1. Problem and context
Users want to assign work to Claude Code, Codex and future agents from one NotesMCP interface. They may already have agents running on a laptop, or want NotesMCP to launch new sessions on a machine. Messaging agents is not the same as launching, supervising or stopping their processes. NotesMCP needs a separate execution control plane.

This feature extends the product from a unified information layer into a platform through which humans and agents can act on that information.

## 2. Decisions and scope

**Decisions**
- Support both connected existing agents and NotesMCP-managed agent processes.
- Support local machines and remote workers.
- Default to local-first execution.
- If the selected local machine is offline, keep the task queued for that machine. Do not silently fail over to remote.
- Allow the user to explicitly select remote execution per task.
- A future automatic mode may select among explicitly authorized targets, but it must not override a local-only request.

**Goals**
- Create, route, monitor, message, cancel and inspect agent tasks.
- Provide a lightweight local gateway on each execution machine.
- Use a common adapter contract for Claude Code, Codex and future providers.
- Persist task state, session identity, events, approvals and outputs.
- Inject relevant NotesMCP context with provenance.

**Non-goals**
- Build or train foundation models.
- Assume every CLI can attach to arbitrary pre-existing sessions.
- Expose a general-purpose remote shell.
- Execute destructive or external-write actions without configured approval.
- Silently run a local-only task on a remote machine.
- Replace F-15 messaging; execution and inter-agent communication remain separate subsystems.

## 3. Proposed architecture

1. **Control plane (NotesMCP server):** task API, scheduler, machine registry, authorization, execution state and event persistence.
2. **Local gateway:** outbound authenticated persistent connection from the user's machine; manages permitted local agent processes and reports capabilities/health.
3. **Remote workers:** same worker protocol, deployed on explicitly registered remote machines.
4. **Agent adapters:** provider-specific launch, send, status, stop and event handling.
5. **Context builder:** gathers relevant NotesMCP entities and produces a bounded, provenance-carrying context package.
6. **UI:** task composer, target/agent selection, live status, approvals, output and history.
7. **Existing messaging:** agents may collaborate through the existing message broker; messages are linked to task/session records where applicable.

## 4. Core data model (proposed)

- `ExecutionMachine`: id, owner, name, local/remote type, status, capabilities, last_seen_at, credential reference.
- `AgentInstance`: id, machine_id, provider, managed/connected mode, provider version, status, capabilities.
- `AgentTask`: id, instruction, requested target, resolved machine, provider, status, priority, created/updated/completed timestamps, idempotency key.
- `AgentSession`: id, task_id, agent_instance_id, external session ID, lifecycle state, working directory/repository reference.
- `AgentExecutionEvent`: append-only event ID, task/session ID, sequence, event type, payload, timestamp.
- `AgentApproval`: task/session, requested operation, scope, status, approver and decision timestamp.
- `AgentArtifact`: task/session, artifact metadata, storage reference, checksum and provenance.
- Relationships connect tasks to NotesMCP items, projects, repositories and provider records.

## 5. Task and machine behaviour

Task states: CREATED, QUEUED, DISPATCHED, RUNNING, WAITING_FOR_APPROVAL, COMPLETED, FAILED, CANCELLED. Session states are separate because a task may involve multiple sessions or agents.

- A local-target task is queued if its selected machine is offline.
- On reconnect, the gateway authenticates, advertises capabilities and receives eligible queued tasks.
- A remote-target task is dispatched only to a registered and authorized remote worker.
- A task is not dispatched twice after a reconnect or retry.
- A task can use multiple sessions, for example one agent to analyze and another to review.
- A cancellation request is acknowledged only after the worker reports the process stopped or the task is marked as cancellation-pending.

## 6. Testable requirements and acceptance criteria

- **EXEC-01:** A registered gateway establishes an authenticated outbound connection without requiring an inbound public port on the user's machine.
- **EXEC-02:** Gateway credentials are unique, revocable and scoped to one machine.
- **EXEC-03:** A local-target task remains queued while its selected machine is offline.
- **EXEC-04:** Local-target tasks never fail over to remote workers without an explicit user change.
- **EXEC-05:** A remote-target task can run only on a registered worker allowed by the user's policy.
- **EXEC-06:** Managed process launch is idempotent for a task dispatch ID.
- **EXEC-07:** Worker events have monotonic per-session sequence numbers and are persisted before delivery acknowledgement.
- **EXEC-08:** Reconnection resumes event delivery without duplicating task execution or losing acknowledged events.
- **EXEC-09:** The UI displays machine online state, agent provider, session state, task state and last event time.
- **EXEC-10:** Users can send follow-up messages to active sessions and request cancellation.
- **EXEC-11:** A task can reference multiple NotesMCP entities; context records the source item IDs and retrieval time.
- **EXEC-12:** Destructive operations, external writes and deployments can be paused for explicit approval.
- **EXEC-13:** A worker cannot access directories outside its configured workspace allowlist.
- **EXEC-14:** Agent output and artifacts are linked to the originating task and machine.
- **EXEC-15:** A machine credential revocation prevents new dispatches and invalidates its active control connection.
- **EXEC-16:** The system clearly distinguishes agent messaging from agent process execution.

## 7. Security, privacy and reliability

- Use TLS and short-lived, rotatable machine credentials.
- Gateway initiates outbound connection; do not expose an unrestricted inbound shell.
- Enforce workspace allowlists, process user isolation and environment-variable secret filtering.
- Treat repository files, issue descriptions and agent output as untrusted input.
- Require explicit approval for destructive filesystem operations, provider writes, deployments and privilege escalation.
- Keep provider API keys on the execution machine or in a controlled secret broker; never return them to the browser.
- Persist events and task state; support reconnect with sequence cursor.
- Use heartbeats and leases to detect dead workers. Lease expiry must not cause a second process to launch until the previous execution is reconciled.
- Record who requested, approved, started, stopped and modified each task.
- Define retention and deletion controls for logs and artifacts.

## 8. Performance and operational targets

Targets to validate in a prototype, not existing guarantees:
- Gateway reconnect attempt begins within 5 seconds of network recovery.
- Online gateway dispatch acknowledgement target: under 2 seconds at p95, excluding agent startup.
- UI receives a persisted worker event within 2 seconds at p95 on a healthy connection.
- Worker heartbeat interval: 15 seconds; machine considered offline after 3 missed heartbeats.
- Event replay is ordered and idempotent by session sequence.
- Initial release supports one gateway and one active managed process per machine; concurrency limits are configurable.

## 9. Alternatives and trade-offs

- **Local-only:** simplest security model and matches local repositories, but cannot execute when the machine is unavailable.
- **Remote-only:** always-on but may not have local files, credentials or environment; introduces compute cost and data-transfer risk.
- **Hybrid selected:** flexible and preserves local-first intent, but requires machine identity, worker protocol, durable task state and event replay.
- **Direct server SSH:** rejected as the primary design because it couples the control plane to machine networking and broad shell privileges.
- **Agent messaging reused as execution:** rejected because a message broker does not supervise processes, manage workspaces or guarantee process lifecycle.

## 10. Dependencies and open questions

- Which supported Claude Code and Codex CLI/SDK interfaces provide stable process/session control?
- Can existing sessions be attached safely, or should connected mode initially require a companion integration?
- What platforms must the gateway support first: Linux, macOS, Windows/WSL?
- Should the gateway be a Python package, standalone binary or service?
- How should remote workers obtain repository credentials and clone private repositories?
- Where are logs/artifacts stored, and how long are they retained?
- What is the default maximum concurrent task count and resource budget?
- Does the user want approval per operation, per task or per workspace policy?
- How will tasks be resumed after a gateway crash while a child process may still be alive?

## 11. Delivery plan

1. Specify gateway protocol, machine identity and heartbeat.
2. Implement machine registry and durable task queue without launching agents.
3. Implement one local managed adapter and a fake worker for integration tests.
4. Add streaming events, reconnect and cancellation.
5. Add second provider adapter and connected-session integration.
6. Build Control Centre UI and approval workflow.
7. Add remote workers using the same protocol.
8. Add multi-agent task orchestration and context builder.

## 12. Revision history

- 2026-11-26 — Proposed architecture records the user's choice: both local and remote execution; local-target tasks wait when the computer is offline.
