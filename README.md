# Ouroboros + Command Code Integration for T3 Code

Connect [`razzant/ouroboros`](https://github.com/razzant/ouroboros) backed by the [Command Code](https://commandcode.ai) Provider API to [T3 Code](https://github.com/pingdotgg/t3code) as a Local ACP agent, with live 5-hour / weekly / monthly Command Code quota tracking in T3 Code's usage limits UI.

## Architecture

```
T3 Code
  ├── Local ACP stdio (JSON-RPC) ──▶ bin/ouroboros-acp
  │                                    ├── fetches models from Command Code /provider/v1/models
  │                                    ├── filters out /v1/messages-only Claude models
  │                                    ├── auto-starts & monitors Ouroboros server (tasks_ready)
  │                                    └── streams tool_call / agent_message_chunk updates via SSE
  │
  └── HTTP UsageLimitSource (GET /quota) ──▶ bin/commandcode-quota-server (127.0.0.1:8768)
                                               ├── polls /alpha/billing/credits (30s cache)
                                               ├── polls /alpha/billing/subscriptions (5m cache)
                                               └── emits T3 Code HttpQuotaResponse v1 (5h, weekly, monthly)
```

### Why these adapters exist

1. **Ouroboros ↔ T3 Code (`bin/ouroboros-acp`)**
   - Ouroboros exposes an HTTP + SSE task API (`/api/tasks`, `/api/tasks/{id}/events`), whereas T3 Code orchestrates external coding agents over **ACP v1 stdio**.
   - `ouroboros-acp` translates ACP methods (`initialize`, `authenticate`, `session/new`, `session/load`, `session/resume`, `session/close`, `session/set_model`, `session/set_config_option`, `session/prompt`, `session/cancel`) directly into Ouroboros tasks and streams tool/progress events back over stdio.
   - Session state (cwd, selected model/effort, recent conversation history) is persisted per ACP session under `$OUROBOROS_DATA_DIR/state/acp_sessions/<sessionId>.json`, so reopening a T3 Code thread after a bridge/T3 restart resumes the same session through `session/load` (or `session/resume`) instead of failing with `ACP agent does not advertise session/load or session/resume support`.
   - It waits for `boot.tasks_ready` (not just `dialogue_ready`), retries transient `HTTP 503` boot windows, and pins each task's model individually via `/api/owner/chat-model` (restored immediately under `fcntl.flock`) plus `/api/tasks/{id}/model` fallback instead of mutating global `OUROBOROS_MODEL`, so concurrent T3 Code chats never hijack each other's models.
   - It automatically excludes `anthropic/*` and `claude-*` model IDs returned by `/provider/v1/models`, because Command Code's `/provider/v1/chat/completions` endpoint rejects Anthropic Messages-only models while Ouroboros's `anthropic` driver targets `api.anthropic.com` directly.
2. **Command Code Limits ↔ T3 Code (`bin/commandcode-quota-server`)**
   - Reads your Command Code key from `$OUROBOROS_DATA_DIR/settings.json` (or `COMMAND_CODE_API_KEY`) and exposes `GET http://127.0.0.1:8768/quota` in T3 Code's `HttpQuotaResponse` (`version: 1`) format.
   - Reports 5-hour session, weekly, and monthly windows with percentages strictly clamped to `[0, 100]`, valid UTC ISO-8601 `resetsAt` timestamps (omitted when unavailable), and a 15-minute stale fallback cache on transient upstream hiccups.

## Prerequisites

- **macOS** or **Linux**
- **Python 3.10–3.12** or [`uv`](https://docs.astral.sh/uv/) (required by `razzant/ouroboros` runtime; the ACP bridge and quota server themselves use pure Python 3 stdlib and work on Python 3.10+)
- `git`
- A **Command Code API key** (configured in `$OUROBOROS_DATA_DIR/settings.json` under `OPENAI_COMPATIBLE_API_KEY`)
- **T3 Code** installed

## Quick Install

```bash
git clone https://github.com/onceamore/t3code-ouroboros-commandcode.git
cd t3code-ouroboros-commandcode
chmod +x install.sh
./install.sh --api-key "YOUR_COMMAND_CODE_API_KEY"
```

Useful installer flags:

| Flag | Default | Description |
| --- | --- | --- |
| `--app-root PATH` | `$HOME/Ouroboros` | Installation root (`repo/`, `.venv/`, `bin/`, `data/`) |
| `--t3-settings PATH` | `$HOME/.t3/userdata/settings.json` | T3 Code settings file to patch (backed up before editing) |
| `--api-key KEY` | `$COMMAND_CODE_API_KEY` or prompt | Command Code API key stored with `0600` permissions |
| `--model MODEL` | `deepseek/deepseek-v4.1-flash` | Default model written to Ouroboros `settings.json` |
| `--quota-port PORT` | `8768` | Loopback port for `commandcode-quota-server` |
| `--skip-service` | off | Skip LaunchAgent (macOS) / systemd user unit (Linux) |
| `--skip-t3-patch` | off | Leave T3 Code `settings.json` untouched |

## Manual Configuration Reference

Reference templates live in [`templates/`](templates/):

- [`templates/ouroboros-settings.example.json`](templates/ouroboros-settings.example.json) — Ouroboros runtime settings. Note that `OUROBOROS_MODEL_LIGHT` and `OUROBOROS_MODEL_SAFETY` are explicitly pinned to `openai-compatible::...` models so supervisor safety checks never hit an unconfigured provider regardless of the model selected in T3 Code.
- [`templates/t3-settings.snippet.json`](templates/t3-settings.snippet.json) — Snippet for `$HOME/.t3/userdata/settings.json` (`providerInstances.ouroboros` + `usageLimitSources.commandcode`). Update `commandPath` to an absolute path.
- [`templates/com.ouroboros.commandcode-quota.plist.tmpl`](templates/com.ouroboros.commandcode-quota.plist.tmpl) — macOS `launchd` LaunchAgent template (`$HOME/Library/LaunchAgents/`).
- [`templates/commandcode-quota.service.tmpl`](templates/commandcode-quota.service.tmpl) — Linux `systemd --user` service template (`~/.config/systemd/user/`).

## Environment Variables

All scripts honor environment overrides without requiring code edits:

- `OUROBOROS_APP_ROOT` (default: `$HOME/Ouroboros`)
- `OUROBOROS_REPO_DIR` (default: `$OUROBOROS_APP_ROOT/repo`)
- `OUROBOROS_DATA_DIR` (default: `$OUROBOROS_APP_ROOT/data`)
- `OUROBOROS_URL` / `OUROBOROS_PORT_FILE` / `OUROBOROS_HOST` / `OUROBOROS_PORT` (default `http://127.0.0.1:8765`)
- `COMMAND_CODE_API_KEY` (optional fallback if not set in `$OUROBOROS_DATA_DIR/settings.json`)
- `COMMANDCODE_QUOTA_HOST` (default `127.0.0.1`)
- `COMMANDCODE_QUOTA_PORT` (default `8768`)
- `T3_PROVIDER_INSTANCE_ID` (default `ouroboros`)

## Troubleshooting & Logs

- **ACP bridge log:** `$OUROBOROS_DATA_DIR/logs/acp_bridge.log`
- **Ouroboros daemon log:** `$OUROBOROS_DATA_DIR/logs/server_daemon.log`
- **Quota server log:** `$OUROBOROS_DATA_DIR/logs/quota_server.log`
- **Verify quota endpoint:**
  ```bash
  curl -s http://127.0.0.1:8768/health
  curl -s http://127.0.0.1:8768/quota | python3 -m json.tool
  ```
- **Verify ACP handshake manually:**
  ```bash
  printf '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":1}}\n' \
    | ~/Ouroboros/bin/ouroboros-acp
  ```
- **Model switching errors (`SupervisorOwnerRefusal`):** Ensure `OUROBOROS_MODEL_LIGHT` and `OUROBOROS_MODEL_SAFETY` in `$OUROBOROS_DATA_DIR/settings.json` use valid `openai-compatible::...` Command Code models rather than unconfigured providers.
- **Safety Supervisor `400: Model ... is not supported on this endpoint` (or shell commands blocked):**
  - Check `$OUROBOROS_DATA_DIR/settings.json`: `OUROBOROS_SAFETY_MODE` must be one of `"full"`, `"light"`, or `"off"` (recommended: `"light"` — an invalid value like `"guarded"` silently falls back to `"full"`, invoking an LLM safety check on every shell command).
  - Verify model IDs exist in Command Code's `/provider/v1/models` catalog (e.g. `openai-compatible::deepseek/deepseek-v4.1-flash`, or unprefixed GPT IDs like `openai-compatible::gpt-6.3-astra` / `openai-compatible::gpt-5.3-codex`, **not** `openai/gpt-5.3-codex`).
  - After updating `settings.json` (or re-running `./install.sh --skip-service --skip-t3-patch`), restart the Ouroboros daemon so disk-authored safety settings reload:
    ```bash
    pkill -f "ouroboros\.cli server" || true
    ```
    (`ouroboros-acp` automatically spawns a fresh daemon on the next prompt.)
- **`Failed to open acpRegistry provider session ...` / `ACP agent does not advertise session/load or session/resume support`:**
  - The installed `ouroboros-acp` is older than the bridge that implements session resume. Update the repo (`git pull`), re-run `./install.sh --skip-service --skip-t3-patch`, and reopen the thread. Persisted session files live in `$OUROBOROS_DATA_DIR/state/acp_sessions/`.

## Running Offline Tests

The repository includes stdlib-only unit and subprocess integration tests (no network access or Command Code API key required):

```bash
python3 -m unittest discover -s tests -v
bash -n install.sh bin/ouroboros
```

## License

[MIT](LICENSE)
