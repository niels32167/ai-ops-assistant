# Tool catalogue

> Used in [Chapter 5](../05-tools-and-actions.md). Status: **Draft**. All tools act on a **simulated** environment.

## Conventions
- **Risk levels** (set by humans, never by the model): `read` · `low` · `medium` · `high`. The only risk the action gate uses.
- **Every** tool call, reads included, passes the [action gate](policy-spec.md#action-gate).
- Every write tool supports **dry-run**, returning what *would* change. It runs before the action gate.
- Arguments are validated against a schema **and** allow-lists (known hosts, services, groups).
- No tool accepts free-form commands.

## Tools

| Tool | Risk | Arguments | Dry-run output | Rollback |
|---|---|---|---|---|
| `search_runbooks` | read | `query`, `filters?` | – | – |
| `get_ticket` | read | `ticket_id` (current ticket only) | – | – |
| `get_service_status` | read | `host`, `service` | – | – |
| `check_disk_usage` | read | `host` | – | – |
| `post_ticket_comment` | low | `ticket_id`, `text`, `visibility` (`internal` · `public`) | Comment preview | Delete comment. `public` always needs an approval request |
| `clear_temp_files` | medium | `host`, `path` (allow-listed) | Files and size to be removed | Not reversible → medium |
| `restart_service` | medium | `host`, `service` | "Would restart X on Y (env: test)" | Service restarts are idempotent |
| `add_user_to_group` | high | `user_id`, `group` | Group diff | `remove_user_from_group` |
| `reset_mfa` | high | `user_id` | "Would reset MFA for user …" | Not reversible |

## Simulated environment
A small, fake estate that makes the demo realistic:

| Kind | Examples |
|---|---|
| Hosts | `app-test-01`, `app-prod-01`, `db-prod-01`, `fs-01` (each with an `env` tag) |
| Services | `nginx`, `print-spooler`, `backup-agent` |
| Users | 10 pseudonymous users |
| Groups | `vpn-users`, `finance-share`, `admins` (admins: never assignable by the assistant) |

Tool protocol: our own registry, exposed through each provider's function calling; MCP is a later adapter ([ADR-0009](../adr/0009-own-tool-registry-mcp-later.md)).
