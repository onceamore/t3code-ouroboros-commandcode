"""Offline unit and integration tests for t3code-ouroboros-commandcode."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import pathlib
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional
from unittest import mock
import urllib.error
import urllib.request

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
BIN_DIR = REPO_ROOT / "bin"
TEMPLATES_DIR = REPO_ROOT / "templates"


def _load_script_module(name: str, path: pathlib.Path) -> Any:
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    if spec is None:
        raise RuntimeError(f"Could not load module spec from {path}")
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class TemplatesAndScriptsTest(unittest.TestCase):
    def test_shell_scripts_syntax(self) -> None:
        for script in (REPO_ROOT / "install.sh", BIN_DIR / "ouroboros"):
            res = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True, check=False)
            self.assertEqual(res.returncode, 0, msg=f"bash -n failed for {script}: {res.stderr}")

    def test_json_templates_valid(self) -> None:
        t3_snippet = json.loads((TEMPLATES_DIR / "t3-settings.snippet.json").read_text(encoding="utf-8"))
        self.assertEqual(t3_snippet["providerInstances"]["ouroboros"]["driver"], "acpRegistry")
        self.assertEqual(t3_snippet["providerInstances"]["ouroboros"]["config"]["source"], "local")
        self.assertEqual(t3_snippet["usageLimitSources"]["commandcode"]["kind"], "http")

        ob_settings = json.loads((TEMPLATES_DIR / "ouroboros-settings.example.json").read_text(encoding="utf-8"))
        for key in (
            "OPENAI_COMPATIBLE_BASE_URL",
            "OPENAI_COMPATIBLE_API_KEY",
            "OUROBOROS_MODEL",
            "OUROBOROS_MODEL_LIGHT",
            "OUROBOROS_MODEL_SAFETY",
        ):
            self.assertIn(key, ob_settings)
            self.assertTrue(str(ob_settings[key]).startswith(("https://", "YOUR_", "openai-compatible::")))

        self.assertIn(ob_settings["OUROBOROS_SAFETY_MODE"], {"full", "light", "off"})
        self.assertIn(ob_settings["OUROBOROS_CONSCIOUSNESS_SAFETY_MODE"], {"full", "light", "off"})
        self.assertIsInstance(ob_settings["OUROBOROS_MODEL_FALLBACKS"], str)
        self.assertIsInstance(ob_settings["OUROBOROS_POST_TASK_EVOLUTION"], str)
        self.assertEqual(ob_settings["OUROBOROS_WEBSEARCH_BACKEND"], "ddgs")
        self.assertEqual(ob_settings["OUROBOROS_RUNTIME_MODE"], "advanced")
        for field in (
            "OUROBOROS_MODEL",
            "OUROBOROS_MODEL_LIGHT",
            "OUROBOROS_MODEL_SAFETY",
            "OUROBOROS_MODEL_HEAVY",
            "OUROBOROS_MODEL_VISION",
            "OUROBOROS_MODEL_CONSCIOUSNESS",
            "OUROBOROS_MODEL_FALLBACKS",
        ):
            val = str(ob_settings.get(field) or "")
            self.assertNotIn("openai/gpt-5.3-codex", val)
            self.assertNotIn("google/gemini-2.5-flash", val)

    def test_v1_settings_migration(self) -> None:
        install_txt = (REPO_ROOT / "install.sh").read_text(encoding="utf-8")
        start_marker = "# --- BEGIN OUROBOROS SETTINGS MIGRATION ---"
        end_marker = "# --- END OUROBOROS SETTINGS MIGRATION ---"
        start_idx = install_txt.index(start_marker)
        end_idx = install_txt.index(end_marker) + len(end_marker)
        migration_script = install_txt[start_idx:end_idx]

        with tempfile.TemporaryDirectory() as tmpdir:
            target_path = pathlib.Path(tmpdir) / "settings.json"
            target_path.write_text(
                json.dumps({
                    "OPENAI_COMPATIBLE_API_KEY": "placeholder-existing-key",
                    "OUROBOROS_MODEL": "openai-compatible::openai/gpt-5.3-codex",
                    "OUROBOROS_MODEL_LIGHT": "openai-compatible::google/gemini-2.5-flash",
                    "OUROBOROS_MODEL_SAFETY": "openai-compatible::openai/gpt-5.3-codex",
                    "OUROBOROS_MODEL_HEAVY": "openai-compatible::openai/gpt-5.4",
                    "OUROBOROS_MODEL_VISION": "openai-compatible::google/gemini-2.5-pro",
                    "OUROBOROS_MODEL_CONSCIOUSNESS": "openai-compatible::google/gemini-2.5-flash",
                    "OUROBOROS_MODEL_FALLBACKS": ["openai-compatible::openai/gpt-5.2-codex", "openai-compatible::deepseek/deepseek-chat"],
                    "OUROBOROS_WEBSEARCH_BACKEND": "ddg",
                    "OUROBOROS_SAFETY_MODE": "guarded",
                    "OUROBOROS_CONSCIOUSNESS_SAFETY_MODE": "guarded",
                    "OUROBOROS_POST_TASK_EVOLUTION": False,
                }),
                encoding="utf-8",
            )
            env = os.environ.copy()
            env["TMPL_OUROBOROS"] = str(TEMPLATES_DIR / "ouroboros-settings.example.json")
            env["TARGET_SETTINGS"] = str(target_path)
            env["API_KEY"] = ""
            env["DEFAULT_MODEL"] = "deepseek/deepseek-v4.1-flash"
            res = subprocess.run(["python3", "-c", migration_script], capture_output=True, text=True, env=env, check=False)
            self.assertEqual(res.returncode, 0, msg=res.stderr)
            self.assertIn("Repaired legacy/invalid v1 settings:", res.stdout)
            self.assertIn("pkill", res.stdout)

            migrated = json.loads(target_path.read_text(encoding="utf-8"))
            self.assertEqual(migrated["OPENAI_COMPATIBLE_API_KEY"], "placeholder-existing-key")
            self.assertEqual(migrated["OUROBOROS_MODEL"], "openai-compatible::deepseek/deepseek-v4.1-flash")
            self.assertEqual(migrated["OUROBOROS_MODEL_LIGHT"], "openai-compatible::deepseek/deepseek-v4.1-flash")
            self.assertEqual(migrated["OUROBOROS_MODEL_SAFETY"], "openai-compatible::deepseek/deepseek-v4.1-flash")
            self.assertEqual(migrated["OUROBOROS_MODEL_HEAVY"], "")
            self.assertEqual(migrated["OUROBOROS_MODEL_VISION"], "")
            self.assertEqual(migrated["OUROBOROS_MODEL_CONSCIOUSNESS"], "")
            self.assertEqual(migrated["OUROBOROS_MODEL_FALLBACKS"], "")
            self.assertEqual(migrated["OUROBOROS_SAFETY_MODE"], "light")
            self.assertEqual(migrated["OUROBOROS_CONSCIOUSNESS_SAFETY_MODE"], "light")
            self.assertEqual(migrated["OUROBOROS_WEBSEARCH_BACKEND"], "ddgs")
            self.assertEqual(migrated["OUROBOROS_POST_TASK_EVOLUTION"], "false")
            self.assertEqual(migrated["OUROBOROS_RUNTIME_MODE"], "advanced")


class _MockOuroborosState:
    def __init__(self) -> None:
        self.settings: Dict[str, Any] = {"OUROBOROS_MODEL": "openai-compatible::deepseek/deepseek-v4.1-flash"}
        self.tasks: List[Dict[str, Any]] = []
        self.settings_updates: List[Dict[str, Any]] = []
        self.main_chat_choice: Dict[str, Any] = {"kind": "main"}
        self.chat_model_calls: List[Dict[str, Any]] = []
        self.task_model_calls: List[tuple[str, Dict[str, Any]]] = []
        self.task_records: Dict[str, Dict[str, Any]] = {}
        self.forced_project_lead: Optional[Dict[str, Any]] = None


def _make_mock_ouroboros_handler(state: _MockOuroborosState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _read_json(self) -> Dict[str, Any]:
            length = int(self.headers.get("Content-Length") or "0")
            if length <= 0:
                return {}
            return json.loads(self.rfile.read(length).decode("utf-8"))

        def _send_json(self, code: int, payload: Dict[str, Any]) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            if self.path == "/api/health":
                self._send_json(200, {"boot": {"phase": "ready", "tasks_ready": True}})
                return
            if self.path == "/api/settings":
                self._send_json(200, state.settings)
                return
            if self.path.startswith("/api/tasks/"):
                task_id = self.path.split("/")[3]
                record = state.task_records.get(
                    task_id,
                    {
                        "task_id": task_id,
                        "status": "completed",
                        "result": f"Mock completed for task {len(state.tasks)}",
                    },
                )
                self._send_json(200, record)
                return
            self._send_json(404, {"error": "not found"})

        def do_POST(self) -> None:
            body = self._read_json()
            if self.path == "/api/settings":
                state.settings_updates.append(body)
                state.settings.update(body)
                self._send_json(200, state.settings)
                return
            if self.path == "/api/owner/chat-model":
                if body.get("scope") != "main_chat" or body.get("kind") not in {"main", "model"}:
                    self._send_json(400, {"error": "invalid chat-model request"})
                    return
                state.chat_model_calls.append(body)
                prev = dict(state.main_chat_choice)
                if body["kind"] == "main":
                    state.main_chat_choice = {"kind": "main"}
                else:
                    state.main_chat_choice = {
                        "kind": "model",
                        "model": str(body["model"]),
                        "use_local": bool(body.get("use_local", False)),
                    }
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "project_id": "",
                        "model_choice": dict(state.main_chat_choice),
                        "previous_model_choice": prev,
                    },
                )
                return
            if self.path == "/api/tasks":
                state.tasks.append(body)
                tid = f"task-{len(state.tasks)}"
                if state.forced_project_lead is not None:
                    lead = dict(state.forced_project_lead)
                elif state.main_chat_choice.get("kind") == "model":
                    lead = {
                        "source": "room",
                        "model": state.main_chat_choice["model"],
                        "use_local": bool(state.main_chat_choice.get("use_local", False)),
                    }
                else:
                    lead = {"source": "main"}
                state.task_records[tid] = {
                    "task_id": tid,
                    "status": "completed",
                    "result": f"Mock completed for task {len(state.tasks)}",
                    "metadata": {"lead": lead},
                }
                self._send_json(200, {"task_id": tid})
                return
            parts = self.path.strip("/").split("/")
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "tasks" and parts[3] == "model":
                tid = parts[2]
                state.task_model_calls.append((tid, body))
                if tid in state.task_records:
                    state.task_records[tid]["metadata"]["lead"] = {
                        "source": "owner",
                        "model": str(body["model"]),
                        "use_local": bool(body.get("use_local", False)),
                    }
                self._send_json(200, {"ok": True, "task_id": tid, "applied": "at_start"})
                return
            if self.path.endswith("/events"):
                events = [
                    {"event_id": "ev-1", "type": "progress", "data": {"content": "Planning mock step"}},
                    {
                        "event_id": "ev-2",
                        "type": "tool_call_started",
                        "data": {"invocation_id": "inv-1", "tool": "read_file", "args": {"path": "README.md"}},
                    },
                    {
                        "event_id": "ev-3",
                        "type": "tool_call",
                        "data": {
                            "invocation_id": "inv-1",
                            "tool": "read_file",
                            "args": {"path": "README.md"},
                            "is_error": False,
                            "status": "ok",
                            "result_preview": "ok-preview",
                        },
                    },
                    {"event_id": "ev-4", "type": "task_result", "data": {"status": "completed", "result": f"Mock completed for task {len(state.tasks)}"}},
                ]
                sse_bytes = "".join(f"data: {json.dumps(ev)}\n\n" for ev in events).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", str(len(sse_bytes)))
                self.end_headers()
                self.wfile.write(sse_bytes)
                return
            self._send_json(404, {"error": "not found"})

    return Handler


class AcpBridgeIntegrationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.app_root = pathlib.Path(self.tmpdir.name) / "Ouroboros"
        self.repo_dir = self.app_root / "repo"
        self.data_dir = self.app_root / "data"
        (self.repo_dir).mkdir(parents=True, exist_ok=True)
        (self.data_dir / "state").mkdir(parents=True, exist_ok=True)
        (self.data_dir / "logs").mkdir(parents=True, exist_ok=True)

        (self.repo_dir / "VERSION").write_text("7.13.3\n", encoding="utf-8")
        (self.data_dir / "settings.json").write_text(
            json.dumps({
                "OPENAI_COMPATIBLE_API_KEY": "placeholder-test-key",
                "OUROBOROS_MODEL": "openai-compatible::deepseek/deepseek-v4.1-flash",
            }),
            encoding="utf-8",
        )
        # Seed fresh model cache including anthropic models that MUST be filtered out.
        import time
        (self.data_dir / "state" / "commandcode_models_cache.json").write_text(
            json.dumps({
                "fetched_at": time.time(),
                "models": [
                    {"id": "anthropic/claude-opus-4-1", "name": "Claude Opus", "owned_by": "anthropic"},
                    {"id": "claude-sonnet-4", "name": "Claude Sonnet", "owned_by": "anthropic"},
                    {"id": "deepseek/deepseek-v4.1-flash", "name": "DeepSeek V4.1 Flash", "owned_by": "deepseek"},
                    {"id": "deepseek/deepseek-v4-pro", "name": "DeepSeek V4 Pro", "owned_by": "deepseek"},
                    {"id": "gpt-6.3-astra", "name": "GPT-6.3 Astra", "owned_by": "openai"},
                ],
            }),
            encoding="utf-8",
        )

        self.mock_state = _MockOuroborosState()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _make_mock_ouroboros_handler(self.mock_state))
        self.server_thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.server_thread.start()
        self.port = self.server.server_address[1]

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.tmpdir.cleanup()

    def _spawn_acp(self) -> subprocess.Popen[str]:
        env = os.environ.copy()
        env["OUROBOROS_APP_ROOT"] = str(self.app_root)
        env["OUROBOROS_REPO_DIR"] = str(self.repo_dir)
        env["OUROBOROS_DATA_DIR"] = str(self.data_dir)
        env["OUROBOROS_URL"] = f"http://127.0.0.1:{self.port}"
        return subprocess.Popen(
            [str(BIN_DIR / "ouroboros-acp")],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )

    def _rpc(self, proc: subprocess.Popen[str], req_id: int, method: str, params: Optional[Dict[str, Any]] = None) -> tuple[Dict[str, Any], List[Dict[str, Any]]]:
        assert proc.stdin is not None and proc.stdout is not None
        payload = {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}
        proc.stdin.write(json.dumps(payload) + "\n")
        proc.stdin.flush()
        notifications: List[Dict[str, Any]] = []
        while True:
            line = proc.stdout.readline()
            if not line:
                stderr = proc.stderr.read() if proc.stderr else ""
                raise AssertionError(f"ACP process closed EOF waiting for id={req_id}; stderr={stderr}")
            msg = json.loads(line)
            if msg.get("id") == req_id:
                return msg, notifications
            notifications.append(msg)

    def _stop_acp(self, proc: subprocess.Popen[str]) -> None:
        if proc.stdin:
            proc.stdin.close()
        if proc.stdout:
            proc.stdout.close()
        if proc.stderr:
            proc.stderr.close()
        proc.wait(timeout=5)

    def test_acp_lifecycle_filtering_and_prompt_streaming(self) -> None:
        proc = self._spawn_acp()
        try:
            init_resp, _ = self._rpc(proc, 1, "initialize", {"protocolVersion": 1})
            self.assertEqual(init_resp["result"]["protocolVersion"], 1)
            self.assertEqual(init_resp["result"]["agentInfo"]["name"], "ouroboros")
            self.assertEqual(init_resp["result"]["agentInfo"]["version"], "7.13.3")
            capabilities = init_resp["result"]["agentCapabilities"]
            self.assertIs(capabilities["loadSession"], True)
            self.assertEqual(capabilities["sessionCapabilities"], {"resume": {}})

            auth_resp, _ = self._rpc(proc, 2, "authenticate", {})
            self.assertEqual(auth_resp["result"], {})

            sess_resp, _ = self._rpc(proc, 3, "session/new", {"cwd": str(self.tmpdir.name)})
            result = sess_resp["result"]
            session_id = result["sessionId"]
            model_ids = [m["modelId"] for m in result["models"]["availableModels"]]
            self.assertEqual(result["models"]["currentModelId"], "deepseek/deepseek-v4.1-flash")
            self.assertIn("deepseek/deepseek-v4-pro", model_ids)
            self.assertIn("gpt-6.3-astra", model_ids)
            self.assertNotIn("anthropic/claude-opus-4-1", model_ids)
            self.assertNotIn("claude-sonnet-4", model_ids)

            # Reject anthropic model selection
            bad_model, _ = self._rpc(proc, 4, "session/set_model", {"sessionId": session_id, "modelId": "anthropic/claude-opus-4-1"})
            self.assertEqual(bad_model["error"]["code"], -32602)

            # Switch model & effort via session/set_config_option
            opt1, _ = self._rpc(
                proc,
                5,
                "session/set_config_option",
                {"sessionId": session_id, "configId": "model", "value": "deepseek/deepseek-v4-pro"},
            )
            self.assertEqual(opt1["result"]["configOptions"][0]["currentValue"], "deepseek/deepseek-v4-pro")

            opt2, _ = self._rpc(
                proc,
                6,
                "session/set_config_option",
                {"sessionId": session_id, "configId": "reasoning_effort", "value": "high"},
            )
            self.assertEqual(opt2["result"]["configOptions"][1]["currentValue"], "high")

            # Prompt 1: verify per-task pinned model (without mutating global OUROBOROS_MODEL) + SSE updates
            prompt_resp, notes = self._rpc(
                proc,
                7,
                "session/prompt",
                {"sessionId": session_id, "prompt": [{"type": "text", "text": "Inspect README"}]},
            )
            self.assertEqual(prompt_resp["result"]["stopReason"], "end_turn")
            self.assertEqual(self.mock_state.settings["OUROBOROS_MODEL"], "openai-compatible::deepseek/deepseek-v4.1-flash")
            self.assertEqual(self.mock_state.settings_updates, [])
            self.assertEqual(
                self.mock_state.task_records["task-1"]["metadata"]["lead"],
                {"source": "room", "model": "openai-compatible::deepseek/deepseek-v4-pro", "use_local": False},
            )
            self.assertEqual(self.mock_state.main_chat_choice, {"kind": "main"})
            self.assertEqual(self.mock_state.tasks[0]["reasoning_effort"], "high")
            updates = [n["params"]["update"] for n in notes]
            update_types = [u["sessionUpdate"] for u in updates]
            self.assertIn("agent_thought_chunk", update_types)
            self.assertIn("tool_call", update_types)
            self.assertIn("tool_call_update", update_types)
            tool_start_upd = next(u for u in updates if u["sessionUpdate"] == "tool_call")
            self.assertEqual(tool_start_upd["kind"], "read")
            self.assertEqual(tool_start_upd["rawInput"], {"path": "README.md"})
            tool_done_upd = next(u for u in updates if u["sessionUpdate"] == "tool_call_update")
            self.assertEqual(tool_done_upd["status"], "completed")
            self.assertEqual(tool_done_upd["rawOutput"], "ok-preview")
            self.assertEqual(update_types[-1], "agent_message_chunk")
            self.assertIn("Mock completed for task 1", notes[-1]["params"]["update"]["content"]["text"])

            # Prompt 2: verify session conversation history is forwarded
            prompt_resp2, _ = self._rpc(
                proc,
                8,
                "session/prompt",
                {"sessionId": session_id, "prompt": [{"type": "text", "text": "Follow up"}]},
            )
            self.assertEqual(prompt_resp2["result"]["stopReason"], "end_turn")
            self.assertIn("Inspect README", self.mock_state.tasks[1]["description"])
            self.assertIn("Follow up", self.mock_state.tasks[1]["description"])

            unknown_resp, _ = self._rpc(proc, 9, "nonexistent/method", {})
            self.assertEqual(unknown_resp["error"]["code"], -32601)
        finally:
            self._stop_acp(proc)

    def test_acp_session_load_and_resume_preserve_state_across_restarts(self) -> None:
        cwd = str(self.tmpdir.name)

        proc1 = self._spawn_acp()
        init_resp, _ = self._rpc(proc1, 1, "initialize", {"protocolVersion": 1})
        self.assertIs(init_resp["result"]["agentCapabilities"]["loadSession"], True)
        sess_resp, _ = self._rpc(proc1, 2, "session/new", {"cwd": cwd})
        session_id = sess_resp["result"]["sessionId"]
        opt_model, _ = self._rpc(
            proc1,
            3,
            "session/set_config_option",
            {"sessionId": session_id, "configId": "model", "value": "deepseek/deepseek-v4-pro"},
        )
        self.assertEqual(opt_model["result"]["configOptions"][0]["currentValue"], "deepseek/deepseek-v4-pro")
        opt_effort, _ = self._rpc(
            proc1,
            4,
            "session/set_config_option",
            {"sessionId": session_id, "configId": "reasoning_effort", "value": "high"},
        )
        self.assertEqual(opt_effort["result"]["configOptions"][1]["currentValue"], "high")
        prompt_resp, _ = self._rpc(
            proc1,
            5,
            "session/prompt",
            {"sessionId": session_id, "prompt": [{"type": "text", "text": "First question"}]},
        )
        self.assertEqual(prompt_resp["result"]["stopReason"], "end_turn")
        self._stop_acp(proc1)

        state_file = self.data_dir / "state" / "acp_sessions" / f"{session_id}.json"
        self.assertTrue(state_file.exists(), msg=f"missing persisted session record {state_file}")

        # A fresh bridge process (as after T3 Code restarts) must load the stored session.
        proc2 = self._spawn_acp()
        try:
            self._rpc(proc2, 1, "initialize", {"protocolVersion": 1})
            load_resp, _ = self._rpc(
                proc2,
                2,
                "session/load",
                {"sessionId": session_id, "cwd": cwd, "mcpServers": []},
            )
            self.assertNotIn("error", load_resp)
            options = load_resp["result"]["configOptions"]
            self.assertEqual(options[0]["currentValue"], "deepseek/deepseek-v4-pro")
            self.assertEqual(options[1]["currentValue"], "high")
            self.assertEqual(load_resp["result"]["models"]["currentModelId"], "deepseek/deepseek-v4-pro")

            prompt_resp2, _ = self._rpc(
                proc2,
                3,
                "session/prompt",
                {"sessionId": session_id, "prompt": [{"type": "text", "text": "Second question"}]},
            )
            self.assertEqual(prompt_resp2["result"]["stopReason"], "end_turn")
            task2 = self.mock_state.tasks[1]
            self.assertEqual(task2["reasoning_effort"], "high")
            self.assertIn("First question", task2["description"])
            self.assertIn("Mock completed for task 1", task2["description"])
            self.assertIn("Second question", task2["description"])
        finally:
            self._stop_acp(proc2)

        proc3 = self._spawn_acp()
        try:
            self._rpc(proc3, 1, "initialize", {"protocolVersion": 1})
            resume_resp, _ = self._rpc(
                proc3,
                2,
                "session/resume",
                {"sessionId": session_id, "cwd": cwd, "mcpServers": []},
            )
            self.assertNotIn("error", resume_resp)
            options = resume_resp["result"]["configOptions"]
            self.assertEqual(options[0]["currentValue"], "deepseek/deepseek-v4-pro")
            prompt_resp3, _ = self._rpc(
                proc3,
                3,
                "session/prompt",
                {"sessionId": session_id, "prompt": [{"type": "text", "text": "Third question"}]},
            )
            self.assertEqual(prompt_resp3["result"]["stopReason"], "end_turn")
            task3 = self.mock_state.tasks[2]
            self.assertIn("Second question", task3["description"])
            self.assertIn("Third question", task3["description"])
        finally:
            self._stop_acp(proc3)

    def test_acp_session_load_unknown_id_and_validation(self) -> None:
        cwd = str(self.tmpdir.name)
        proc = self._spawn_acp()
        try:
            self._rpc(proc, 1, "initialize", {"protocolVersion": 1})

            missing_load, _ = self._rpc(proc, 2, "session/load", {"cwd": cwd})
            self.assertEqual(missing_load["error"]["code"], -32602)
            missing_resume, _ = self._rpc(proc, 3, "session/resume", {})
            self.assertEqual(missing_resume["error"]["code"], -32602)

            # T3 Code resumes a session id minted by an earlier bridge process whose
            # state file is missing: the bridge must still accept it and be usable.
            legacy_id = "ee7fb14e-6137-4a3e-b441-f94acb162f5f"
            load_resp, _ = self._rpc(proc, 4, "session/load", {"sessionId": legacy_id, "cwd": cwd})
            self.assertNotIn("error", load_resp)
            self.assertEqual(load_resp["result"]["models"]["currentModelId"], "deepseek/deepseek-v4.1-flash")
            state_file = self.data_dir / "state" / "acp_sessions" / f"{legacy_id}.json"
            self.assertTrue(state_file.exists())

            prompt_resp, _ = self._rpc(
                proc,
                5,
                "session/prompt",
                {"sessionId": legacy_id, "prompt": [{"type": "text", "text": "Resumed prompt"}]},
            )
            self.assertEqual(prompt_resp["result"]["stopReason"], "end_turn")
            self.assertEqual(self.mock_state.tasks[0]["description"], "Resumed prompt")

            close_resp, _ = self._rpc(proc, 6, "session/close", {"sessionId": legacy_id})
            self.assertEqual(close_resp["result"], {})
            after_close, _ = self._rpc(
                proc,
                7,
                "session/prompt",
                {"sessionId": legacy_id, "prompt": [{"type": "text", "text": "After close"}]},
            )
            self.assertEqual(after_close["error"]["code"], -32602)
        finally:
            self._stop_acp(proc)

    def test_acp_per_session_model_isolation_across_sessions(self) -> None:
        self.mock_state.main_chat_choice = {
            "kind": "model",
            "model": "openai-compatible::gpt-6.3-astra",
            "use_local": False,
        }
        proc_a = self._spawn_acp()
        proc_b = self._spawn_acp()
        try:
            self._rpc(proc_a, 1, "initialize", {"protocolVersion": 1})
            self._rpc(proc_b, 1, "initialize", {"protocolVersion": 1})

            sess_a, _ = self._rpc(proc_a, 2, "session/new", {"cwd": str(self.tmpdir.name)})
            sid_a = sess_a["result"]["sessionId"]
            sess_b, _ = self._rpc(proc_b, 2, "session/new", {"cwd": str(self.tmpdir.name)})
            sid_b = sess_b["result"]["sessionId"]

            self._rpc(
                proc_b,
                3,
                "session/set_config_option",
                {"sessionId": sid_b, "configId": "model", "value": "deepseek/deepseek-v4-pro"},
            )

            resp1, _ = self._rpc(proc_a, 3, "session/prompt", {"sessionId": sid_a, "prompt": [{"type": "text", "text": "From A1"}]})
            self.assertEqual(resp1["result"]["stopReason"], "end_turn")
            resp2, _ = self._rpc(proc_b, 4, "session/prompt", {"sessionId": sid_b, "prompt": [{"type": "text", "text": "From B1"}]})
            self.assertEqual(resp2["result"]["stopReason"], "end_turn")
            resp3, _ = self._rpc(proc_a, 4, "session/prompt", {"sessionId": sid_a, "prompt": [{"type": "text", "text": "From A2"}]})
            self.assertEqual(resp3["result"]["stopReason"], "end_turn")

            self.assertEqual(self.mock_state.settings_updates, [])
            self.assertEqual(self.mock_state.settings["OUROBOROS_MODEL"], "openai-compatible::deepseek/deepseek-v4.1-flash")
            self.assertEqual(self.mock_state.task_records["task-1"]["metadata"]["lead"]["model"], "openai-compatible::deepseek/deepseek-v4.1-flash")
            self.assertEqual(self.mock_state.task_records["task-2"]["metadata"]["lead"]["model"], "openai-compatible::deepseek/deepseek-v4-pro")
            self.assertEqual(self.mock_state.task_records["task-3"]["metadata"]["lead"]["model"], "openai-compatible::deepseek/deepseek-v4.1-flash")
            self.assertEqual(
                self.mock_state.main_chat_choice,
                {"kind": "model", "model": "openai-compatible::gpt-6.3-astra", "use_local": False},
            )
            self.assertEqual(self.mock_state.task_model_calls, [])
        finally:
            self._stop_acp(proc_a)
            self._stop_acp(proc_b)

    def test_acp_task_model_fallback_when_project_overrides_lead(self) -> None:
        self.mock_state.forced_project_lead = {
            "source": "room",
            "model": "openai-compatible::gpt-6.3-astra",
            "use_local": False,
        }
        proc = self._spawn_acp()
        try:
            self._rpc(proc, 1, "initialize", {"protocolVersion": 1})
            sess_resp, _ = self._rpc(proc, 2, "session/new", {"cwd": str(self.tmpdir.name)})
            sid = sess_resp["result"]["sessionId"]
            self._rpc(
                proc,
                3,
                "session/set_config_option",
                {"sessionId": sid, "configId": "model", "value": "deepseek/deepseek-v4-pro"},
            )
            prompt_resp, _ = self._rpc(
                proc,
                4,
                "session/prompt",
                {"sessionId": sid, "prompt": [{"type": "text", "text": "Project override"}]})
            self.assertEqual(prompt_resp["result"]["stopReason"], "end_turn")
            self.assertEqual(self.mock_state.settings_updates, [])
            self.assertEqual(len(self.mock_state.task_model_calls), 1)
            tid, body = self.mock_state.task_model_calls[0]
            self.assertEqual(tid, "task-1")
            self.assertEqual(body["action"], "set")
            self.assertEqual(body["model"], "openai-compatible::deepseek/deepseek-v4-pro")
            self.assertEqual(
                self.mock_state.task_records["task-1"]["metadata"]["lead"]["model"],
                "openai-compatible::deepseek/deepseek-v4-pro",
            )
        finally:
            self._stop_acp(proc)


class QuotaServerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.data_dir = pathlib.Path(self.tmpdir.name) / "data"
        (self.data_dir / "logs").mkdir(parents=True, exist_ok=True)
        (self.data_dir / "settings.json").write_text(
            json.dumps({"OPENAI_COMPATIBLE_API_KEY": "placeholder-quota-key"}),
            encoding="utf-8",
        )
        self._env_patch = mock.patch.dict(os.environ, {"OUROBOROS_DATA_DIR": str(self.data_dir)})
        self._env_patch.start()
        self.quota_mod = _load_script_module("commandcode_quota_server_test", BIN_DIR / "commandcode-quota-server")
        self.quota_mod._reset_caches()

    def tearDown(self) -> None:
        self._env_patch.stop()
        self.tmpdir.cleanup()

    def test_helpers_clamp_and_iso(self) -> None:
        self.assertEqual(self.quota_mod._clamp_percent(-5.0), 0.0)
        self.assertEqual(self.quota_mod._clamp_percent(142.8), 100.0)
        self.assertEqual(self.quota_mod._clamp_percent(float("nan")), 0.0)
        self.assertEqual(self.quota_mod._clamp_percent(33.336), 33.34)
        self.assertIsNone(self.quota_mod._epoch_ms_to_iso(None))
        self.assertIsNone(self.quota_mod._epoch_ms_to_iso(True))
        self.assertEqual(self.quota_mod._epoch_ms_to_iso(1700000000000), "2023-11-14T22:13:20Z")
        self.assertIsNone(self.quota_mod._valid_iso_string("not-a-date"))
        self.assertEqual(self.quota_mod._valid_iso_string("2026-12-31T23:59:59+00:00"), "2026-12-31T23:59:59Z")

    def test_http_endpoints_and_stale_fallback(self) -> None:
        def fake_fetch(url: str, api_key: str) -> Dict[str, Any]:
            assert api_key == "placeholder-quota-key"
            if url.endswith("/credits"):
                return {
                    "windowLimits": {
                        "fiveHour": {"used": 12.5, "cap": 10.0, "resetAt": 1797300000000},
                        "weekly": {"used": 40.0, "cap": 100.0, "resetAt": None},
                    },
                    "credits": {"monthlyCredits": 120.0},
                }
            return {"data": {"planId": "pro-individual", "currentPeriodEnd": "2026-12-31T23:59:59Z"}}

        server = self.quota_mod.ReusableHTTPServer(("127.0.0.1", 0), self.quota_mod.QuotaHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(json.loads(resp.read().decode()), {"ok": True})

            with mock.patch.object(self.quota_mod, "_fetch_json", side_effect=fake_fetch):
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/quota", timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    body = json.loads(resp.read().decode())

            self.assertEqual(body["version"], 1)
            acct = body["accounts"][0]
            self.assertEqual(acct["label"], "Command Code (Pro)")
            self.assertEqual(acct["providerInstanceId"], "ouroboros")
            by_id = {w["id"]: w for w in acct["windows"]}
            # Clamped to 100% even when used > cap
            self.assertEqual(by_id["5h"]["usedPercent"], 100.0)
            self.assertEqual(by_id["5h"]["resetsAt"], "2026-12-15T02:00:00Z")
            # Missing resetAt must be omitted rather than null
            self.assertNotIn("resetsAt", by_id["weekly"])
            self.assertEqual(by_id["weekly"]["usedPercent"], 40.0)
            self.assertEqual(by_id["monthly"]["usedPercent"], 40.0)
            self.assertEqual(by_id["monthly"]["resetsAt"], "2026-12-31T23:59:59Z")

            # Expire credits cache TTL while keeping _LAST_GOOD_RESPONSE valid, verify stale fallback
            with self.quota_mod._STATE_LOCK:
                self.quota_mod._CREDITS_TS = 0.0
            with mock.patch.object(self.quota_mod, "_fetch_json", side_effect=RuntimeError("upstream down")):
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/quota", timeout=5) as resp:
                    stale = json.loads(resp.read().decode())
                    self.assertEqual(stale["version"], 1)

            # Reset caches completely and confirm upstream failure yields 502
            self.quota_mod._reset_caches()
            with mock.patch.object(self.quota_mod, "_fetch_json", side_effect=RuntimeError("upstream down")):
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(f"http://127.0.0.1:{port}/quota", timeout=5)
                self.assertEqual(ctx.exception.code, 502)
                ctx.exception.close()

            with self.assertRaises(urllib.error.HTTPError) as ctx404:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/missing", timeout=5)
            self.assertEqual(ctx404.exception.code, 404)
            ctx404.exception.close()
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
