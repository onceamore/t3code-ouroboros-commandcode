#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

APP_ROOT="${OUROBOROS_APP_ROOT:-$HOME/Ouroboros}"
T3_SETTINGS_PATH="${T3_SETTINGS_PATH:-$HOME/.t3/userdata/settings.json}"
COMMAND_CODE_API_KEY="${COMMAND_CODE_API_KEY:-}"
DEFAULT_MODEL="deepseek/deepseek-v4.1-flash"
QUOTA_PORT="${COMMANDCODE_QUOTA_PORT:-8768}"
SKIP_SERVICE=0
SKIP_T3_PATCH=0
REPO_URL="${OUROBOROS_GIT_URL:-https://github.com/razzant/ouroboros.git}"

usage() {
  cat <<'EOF'
Install Ouroboros + Command Code integration for T3 Code.

Usage:
  ./install.sh [options]

Options:
  --app-root PATH       Install root directory (default: $HOME/Ouroboros)
  --t3-settings PATH    Path to T3 Code settings.json (default: $HOME/.t3/userdata/settings.json)
  --api-key KEY         Command Code API key (or set COMMAND_CODE_API_KEY env var)
  --model MODEL         Default Command Code model id (default: deepseek/deepseek-v4.1-flash)
  --quota-port PORT     Loopback port for commandcode-quota-server (default: 8768)
  --skip-service        Skip LaunchAgent / systemd user service installation
  --skip-t3-patch       Skip patching T3 Code settings.json
  -h, --help            Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --app-root)
      APP_ROOT="$2"
      shift 2
      ;;
    --t3-settings)
      T3_SETTINGS_PATH="$2"
      shift 2
      ;;
    --api-key)
      COMMAND_CODE_API_KEY="$2"
      shift 2
      ;;
    --model)
      DEFAULT_MODEL="$2"
      shift 2
      ;;
    --quota-port)
      QUOTA_PORT="$2"
      shift 2
      ;;
    --skip-service)
      SKIP_SERVICE=1
      shift
      ;;
    --skip-t3-patch)
      SKIP_T3_PATCH=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

for cmd in git python3; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "Error: required command '$cmd' not found in PATH." >&2
    exit 1
  fi
done

if ! [[ "$QUOTA_PORT" =~ ^[0-9]+$ ]] || (( QUOTA_PORT < 1 || QUOTA_PORT > 65535 )); then
  echo "Error: --quota-port must be an integer between 1 and 65535 (got '$QUOTA_PORT')." >&2
  exit 1
fi

ABS_APP_ROOT="$(python3 -c 'import os, sys; print(os.path.abspath(os.path.expanduser(sys.argv[1])))' "$APP_ROOT")"
ABS_T3_SETTINGS="$(python3 -c 'import os, sys; print(os.path.abspath(os.path.expanduser(sys.argv[1])))' "$T3_SETTINGS_PATH")"

REPO_DIR="$ABS_APP_ROOT/repo"
VENV_DIR="$ABS_APP_ROOT/.venv"
BIN_DIR="$ABS_APP_ROOT/bin"
DATA_DIR="$ABS_APP_ROOT/data"
SETTINGS_FILE="$DATA_DIR/settings.json"

mkdir -p "$ABS_APP_ROOT" "$BIN_DIR" "$DATA_DIR/logs" "$DATA_DIR/state"

echo "==> Step 1/6: Cloning or updating razzant/ouroboros in $REPO_DIR"
if [[ -d "$REPO_DIR/.git" ]]; then
  if git -C "$REPO_DIR" diff --quiet && git -C "$REPO_DIR" diff --cached --quiet; then
    git -C "$REPO_DIR" pull --ff-only || echo "Warning: git pull skipped; keeping existing checkout." >&2
  else
    echo "Info: $REPO_DIR has local changes; skipping git pull."
  fi
else
  git clone --depth 1 "$REPO_URL" "$REPO_DIR"
fi

echo "==> Step 2/6: Setting up Python 3.10-3.12 virtualenv in $VENV_DIR"
if [[ ! -x "$VENV_DIR/bin/python" ]]; then
  if command -v uv >/dev/null 2>&1; then
    uv venv --seed --python 3.12 "$VENV_DIR"
  else
    PY_CANDIDATE=""
    for candidate in python3.12 python3.11 python3.10; do
      if command -v "$candidate" >/dev/null 2>&1; then
        PY_CANDIDATE="$candidate"
        break
      fi
    done
    if [[ -z "$PY_CANDIDATE" ]]; then
      PY_VERSION="$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
      case "$PY_VERSION" in
        3.10|3.11|3.12) PY_CANDIDATE="python3" ;;
        *)
          echo "Error: razzant/ouroboros requires Python 3.10-3.12 or 'uv' (host python3 is $PY_VERSION)." >&2
          echo "Install uv (https://docs.astral.sh/uv/) or Python 3.12 and re-run." >&2
          exit 1
          ;;
      esac
    fi
    "$PY_CANDIDATE" -m venv "$VENV_DIR"
  fi
fi

if command -v uv >/dev/null 2>&1; then
  if [[ -f "$REPO_DIR/requirements.txt" ]]; then
    uv pip install --python "$VENV_DIR/bin/python" -r "$REPO_DIR/requirements.txt"
  fi
  if [[ -f "$REPO_DIR/pyproject.toml" || -f "$REPO_DIR/setup.py" ]]; then
    uv pip install --python "$VENV_DIR/bin/python" -e "$REPO_DIR"
  fi
else
  "$VENV_DIR/bin/python" -m pip install --upgrade pip
  if [[ -f "$REPO_DIR/requirements.txt" ]]; then
    "$VENV_DIR/bin/python" -m pip install -r "$REPO_DIR/requirements.txt"
  fi
  if [[ -f "$REPO_DIR/pyproject.toml" || -f "$REPO_DIR/setup.py" ]]; then
    "$VENV_DIR/bin/python" -m pip install -e "$REPO_DIR"
  fi
fi

echo "==> Step 3/6: Installing portable scripts into $BIN_DIR"
install -m 0755 "$SCRIPT_DIR/bin/ouroboros" "$BIN_DIR/ouroboros"
install -m 0755 "$SCRIPT_DIR/bin/ouroboros-acp" "$BIN_DIR/ouroboros-acp"
install -m 0755 "$SCRIPT_DIR/bin/commandcode-quota-server" "$BIN_DIR/commandcode-quota-server"

echo "==> Step 4/6: Configuring Ouroboros settings at $SETTINGS_FILE"
if [[ -z "$COMMAND_CODE_API_KEY" && -t 0 && ! -f "$SETTINGS_FILE" ]]; then
  read -r -s -p "Enter your Command Code API key (leave empty to set later in settings.json): " COMMAND_CODE_API_KEY
  echo ""
fi

TMPL_OUROBOROS="$SCRIPT_DIR/templates/ouroboros-settings.example.json" \
TARGET_SETTINGS="$SETTINGS_FILE" \
API_KEY="$COMMAND_CODE_API_KEY" \
DEFAULT_MODEL="$DEFAULT_MODEL" \
python3 - <<'PY'
# --- BEGIN OUROBOROS SETTINGS MIGRATION ---
import json
import os
import pathlib

BROKEN_MODELS = {
    "openai-compatible::openai/gpt-5.3-codex",
    "openai-compatible::google/gemini-2.5-flash",
    "openai-compatible::openai/gpt-5.4",
    "openai-compatible::google/gemini-2.5-pro",
    "openai-compatible::openai/gpt-5.2-codex",
    "openai-compatible::deepseek/deepseek-chat",
}
SAFE_DEFAULT_MODEL = "openai-compatible::deepseek/deepseek-v4.1-flash"

tmpl_path = pathlib.Path(os.environ["TMPL_OUROBOROS"])
target_path = pathlib.Path(os.environ["TARGET_SETTINGS"])
api_key = os.environ.get("API_KEY", "").strip()
default_model = os.environ.get("DEFAULT_MODEL", "deepseek/deepseek-v4.1-flash").strip()

if target_path.exists():
    data = json.loads(target_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"Expected JSON object in {target_path}")
    repaired = []

    for slot in ("OUROBOROS_MODEL", "OUROBOROS_MODEL_LIGHT", "OUROBOROS_MODEL_SAFETY"):
        if str(data.get(slot) or "").strip() in BROKEN_MODELS:
            data[slot] = SAFE_DEFAULT_MODEL
            repaired.append(slot)

    for slot in ("OUROBOROS_MODEL_HEAVY", "OUROBOROS_MODEL_VISION", "OUROBOROS_MODEL_CONSCIOUSNESS"):
        if str(data.get(slot) or "").strip() in BROKEN_MODELS:
            data[slot] = ""
            repaired.append(slot)

    fallbacks = data.get("OUROBOROS_MODEL_FALLBACKS")
    if isinstance(fallbacks, list) or any(m in str(fallbacks or "") for m in BROKEN_MODELS):
        data["OUROBOROS_MODEL_FALLBACKS"] = ""
        repaired.append("OUROBOROS_MODEL_FALLBACKS")

    for safety_key in ("OUROBOROS_SAFETY_MODE", "OUROBOROS_CONSCIOUSNESS_SAFETY_MODE"):
        if str(data.get(safety_key) or "").strip().lower() == "guarded":
            data[safety_key] = "light"
            repaired.append(safety_key)

    if str(data.get("OUROBOROS_WEBSEARCH_BACKEND") or "").strip().lower() == "ddg":
        data["OUROBOROS_WEBSEARCH_BACKEND"] = "ddgs"
        repaired.append("OUROBOROS_WEBSEARCH_BACKEND")

    if isinstance(data.get("OUROBOROS_POST_TASK_EVOLUTION"), bool):
        data["OUROBOROS_POST_TASK_EVOLUTION"] = "true" if data["OUROBOROS_POST_TASK_EVOLUTION"] else "false"
        repaired.append("OUROBOROS_POST_TASK_EVOLUTION")

    if not str(data.get("OUROBOROS_RUNTIME_MODE") or "").strip():
        data["OUROBOROS_RUNTIME_MODE"] = "advanced"
        repaired.append("OUROBOROS_RUNTIME_MODE")

    if api_key:
        data["OPENAI_COMPATIBLE_API_KEY"] = api_key
    print(f"Updated existing settings at {target_path}")
    if repaired:
        print("Repaired legacy/invalid v1 settings:", ", ".join(repaired))
        print("Notice: Restart any running Ouroboros server so updated disk-authored safety/model settings take effect:")
        print('  pkill -f "ouroboros\\.cli server" || true')
else:
    data = json.loads(tmpl_path.read_text(encoding="utf-8"))
    if default_model:
        data["OUROBOROS_MODEL"] = (
            default_model if "::" in default_model else f"openai-compatible::{default_model}"
        )
    if api_key:
        data["OPENAI_COMPATIBLE_API_KEY"] = api_key
    print(f"Created settings at {target_path}")

target_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
os.chmod(target_path, 0o600)
if data.get("OPENAI_COMPATIBLE_API_KEY") in ("", "YOUR_COMMAND_CODE_API_KEY"):
    print("Reminder: set OPENAI_COMPATIBLE_API_KEY in", target_path)
# --- END OUROBOROS SETTINGS MIGRATION ---
PY

if [[ "$SKIP_SERVICE" -eq 0 ]]; then
  echo "==> Step 5/6: Installing background quota service"
  OS_NAME="$(uname -s)"
  if [[ "$OS_NAME" == "Darwin" ]]; then
    LAUNCH_DIR="$HOME/Library/LaunchAgents"
    PLIST_PATH="$LAUNCH_DIR/com.ouroboros.commandcode-quota.plist"
    mkdir -p "$LAUNCH_DIR"
    TMPL_FILE="$SCRIPT_DIR/templates/com.ouroboros.commandcode-quota.plist.tmpl" \
    OUT_FILE="$PLIST_PATH" \
    BIN_DIR="$BIN_DIR" \
    DATA_DIR="$DATA_DIR" \
    QUOTA_PORT="$QUOTA_PORT" \
    python3 - <<'PY'
import os, pathlib
txt = pathlib.Path(os.environ["TMPL_FILE"]).read_text(encoding="utf-8")
txt = (
    txt.replace("__BIN_DIR__", os.environ["BIN_DIR"])
       .replace("__DATA_DIR__", os.environ["DATA_DIR"])
       .replace("__QUOTA_PORT__", os.environ["QUOTA_PORT"])
)
pathlib.Path(os.environ["OUT_FILE"]).write_text(txt, encoding="utf-8")
PY
    UID_NUM="$(id -u)"
    launchctl bootout "gui/$UID_NUM/com.ouroboros.commandcode-quota" >/dev/null 2>&1 || true
    if launchctl bootstrap "gui/$UID_NUM" "$PLIST_PATH" >/dev/null 2>&1; then
      launchctl kickstart -k "gui/$UID_NUM/com.ouroboros.commandcode-quota" >/dev/null 2>&1 || true
    else
      launchctl unload "$PLIST_PATH" >/dev/null 2>&1 || true
      launchctl load -w "$PLIST_PATH"
    fi
    echo "Loaded macOS LaunchAgent: $PLIST_PATH"
  elif [[ "$OS_NAME" == "Linux" ]]; then
    SYSTEMD_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
    UNIT_PATH="$SYSTEMD_DIR/commandcode-quota.service"
    mkdir -p "$SYSTEMD_DIR"
    TMPL_FILE="$SCRIPT_DIR/templates/commandcode-quota.service.tmpl" \
    OUT_FILE="$UNIT_PATH" \
    BIN_DIR="$BIN_DIR" \
    DATA_DIR="$DATA_DIR" \
    QUOTA_PORT="$QUOTA_PORT" \
    python3 - <<'PY'
import os, pathlib
txt = pathlib.Path(os.environ["TMPL_FILE"]).read_text(encoding="utf-8")
txt = (
    txt.replace("__BIN_DIR__", os.environ["BIN_DIR"])
       .replace("__DATA_DIR__", os.environ["DATA_DIR"])
       .replace("__QUOTA_PORT__", os.environ["QUOTA_PORT"])
)
pathlib.Path(os.environ["OUT_FILE"]).write_text(txt, encoding="utf-8")
PY
    if command -v systemctl >/dev/null 2>&1; then
      systemctl --user daemon-reload
      systemctl --user enable --now commandcode-quota.service || echo "Warning: systemctl --user failed; start manually." >&2
    fi
    echo "Installed systemd user unit: $UNIT_PATH"
  else
    echo "Info: no built-in service manager for OS '$OS_NAME'. Run $BIN_DIR/commandcode-quota-server manually."
  fi
else
  echo "==> Step 5/6: Skipping background quota service (--skip-service)"
fi

if [[ "$SKIP_T3_PATCH" -eq 0 ]]; then
  echo "==> Step 6/6: Registering provider & quota source in $ABS_T3_SETTINGS"
  T3_PATH="$ABS_T3_SETTINGS" \
  ACP_PATH="$BIN_DIR/ouroboros-acp" \
  QUOTA_PORT="$QUOTA_PORT" \
  python3 - <<'PY'
import json
import os
import pathlib
import shutil
import time

t3_path = pathlib.Path(os.environ["T3_PATH"])
acp_path = os.environ["ACP_PATH"]
quota_port = os.environ["QUOTA_PORT"]

t3_path.parent.mkdir(parents=True, exist_ok=True)
if t3_path.exists():
    backup = t3_path.with_name(f"{t3_path.name}.bak.{int(time.time())}")
    shutil.copy2(t3_path, backup)
    print(f"Backed up existing T3 settings to {backup}")
    data = json.loads(t3_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"Expected JSON object in {t3_path}")
else:
    data = {}

providers = data.setdefault("providerInstances", {})
if not isinstance(providers, dict):
    providers = {}
    data["providerInstances"] = providers
providers["ouroboros"] = {
    "driver": "acpRegistry",
    "displayName": "Ouroboros (Command Code)",
    "enabled": True,
    "config": {
        "source": "local",
        "commandPath": acp_path,
        "commandArgs": [],
    },
}

limits = data.setdefault("usageLimitSources", {})
if not isinstance(limits, dict):
    limits = {}
    data["usageLimitSources"] = limits
limits["commandcode"] = {
    "kind": "http",
    "label": "Command Code",
    "url": f"http://127.0.0.1:{quota_port}/quota",
    "managementKey": "",
    "enabled": True,
}

t3_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print(f"Updated {t3_path}")
PY
else
  echo "==> Step 6/6: Skipping T3 Code settings patch (--skip-t3-patch)"
fi

echo "==> Running quick smoke check"
printf '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":1}}\n' \
  | OUROBOROS_APP_ROOT="$ABS_APP_ROOT" \
    OUROBOROS_REPO_DIR="$REPO_DIR" \
    OUROBOROS_DATA_DIR="$DATA_DIR" \
    "$BIN_DIR/ouroboros-acp" >/dev/null
echo "ACP bridge initialize handshake: OK"

if [[ "$SKIP_SERVICE" -eq 0 ]] && command -v curl >/dev/null 2>&1; then
  sleep 1
  if curl -fsS "http://127.0.0.1:$QUOTA_PORT/health" >/dev/null 2>&1; then
    echo "Quota server health check: OK (http://127.0.0.1:$QUOTA_PORT/quota)"
  else
    echo "Note: quota server did not respond yet on port $QUOTA_PORT; check $DATA_DIR/logs/quota_server.log"
  fi
fi

echo "Installation complete."
