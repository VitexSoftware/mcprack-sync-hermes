"""mcprack-sync-hermes end to end against a fake mcprack on loopback."""

import os
import json
import stat
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
import yaml

from mcprack_client import config as client_config
from mcprack_sync_hermes import __main__ as tool

HEADERS = {"Authorization": "Bearer ${MCPRACK_TOKEN}"}


class FakeMcprack:
    def __init__(self):
        self.valid_keys = set()
        self.minted = 0
        self.oauth = False
        self.config = {}
        self.llm = None
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, data, status=200):
                body = json.dumps(data).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                outer.minted += 1
                key = f"mcpk_{'k' * 40}{outer.minted}"
                outer.valid_keys.add(key)
                self._send({"ok": True, "data": {"token": key, "expires_at": None}})

            def do_GET(self):
                if self.path.endswith("/models"):
                    key = self.headers.get("Authorization", "")[7:]
                    self._send({"data": []}, 200 if key in outer.valid_keys else 401)
                elif self.path == "/api/v1/me/agent":
                    self._send({"ok": True, "data": {"recommended_client": "cline", "llm": outer.llm}})
                else:
                    config = outer.config
                    if outer.oauth and "auth=token" not in self.path:
                        config = {"mcp_servers": {n: {"url": e["url"]} for n, e in config["mcp_servers"].items()}}
                    self._send({"ok": True, "data": {"filename": "x.json", "config": config}})

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.servers("zabbix")
        self.llm = {"provider": "openai-compatible", "base_url": f"{self.url}/llm/v1", "model": "qwen",
                    "gateway": True, "api_key": None, "context_window": 65536,
                    "models": [{"id": "qwen", "context_window": 65536}]}

    def servers(self, *names):
        self.config = {"mcp_servers": {n: {"url": f"{self.url}/proxy/mcp/{n}", "headers": HEADERS} for n in names}}


@pytest.fixture(autouse=True)
def no_skills(monkeypatch):
    """No skills selected; the real request would go out to the network."""
    monkeypatch.setattr("mcprack_client.cli.fetch_skills", lambda *a, **k: [])


@pytest.fixture
def env(tmp_path, monkeypatch):
    fake = FakeMcprack()
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setattr(client_config, "system_config_path", lambda: tmp_path / "none")
    monkeypatch.setenv("MCPRACK_URL", fake.url)
    monkeypatch.setenv("MCPRACK_TOKEN", "mcr_tok")
    yield fake, home
    fake.server.shutdown()


def _config(home):
    return yaml.safe_load((home / "config.yaml").read_text())


def _mode(path):
    return stat.S_IMODE(path.stat().st_mode)


def test_fresh_install(env):
    fake, home = env
    assert tool.main(["sync"]) == 0
    config = _config(home)
    assert config["mcp_servers"] == {"zabbix": {"url": f"{fake.url}/proxy/mcp/zabbix", "headers": HEADERS}}
    assert config["providers"]["mcprack"]["api"] == f"{fake.url}/llm/v1"
    assert config["providers"]["mcprack"]["api_key"] == "${MCPRACK_LLM_KEY}"
    assert config["model"] == {"default": "qwen", "provider": "mcprack", "api_mode": "chat_completions",
                               "context_length": 65536}
    env_file = (home / ".env").read_text()
    assert "MCPRACK_TOKEN=mcr_tok\n" in env_file and "MCPRACK_LLM_KEY=mcpk_" in env_file
    assert "mcr_tok" not in (home / "config.yaml").read_text()
    assert os.name == "nt" or _mode(home / ".env") == 0o600 and _mode(home / "config.yaml") == 0o600


def test_second_sync_changes_nothing(env):
    fake, home = env
    tool.main(["sync"])
    before = {p.name: p.stat().st_mtime_ns for p in home.iterdir()}
    assert tool.main(["sync"]) == 0
    assert {p.name: p.stat().st_mtime_ns for p in home.iterdir()} == before
    assert fake.minted == 1


def test_comments_and_user_choices_survive(env):
    fake, home = env
    home.mkdir()
    (home / "config.yaml").write_text(
        "# my config\n"
        "model:\n  default: claude  # keep me\n  provider: anthropic\n"
        "mcp_servers:\n  local:\n    command: /usr/bin/mine  # own server\n")
    (home / ".env").write_text("# secrets\nANTHROPIC_API_KEY=abc\nexport MCPRACK_TOKEN=old\n")
    assert tool.main(["sync"]) == 0
    text = (home / "config.yaml").read_text()
    for kept in ("# my config", "default: claude  # keep me", "command: /usr/bin/mine  # own server"):
        assert kept in text
    env_file = (home / ".env").read_text()
    assert env_file.startswith("# secrets\nANTHROPIC_API_KEY=abc\nMCPRACK_TOKEN=mcr_tok\n")

    config = _config(home)
    config["mcp_servers"]["zabbix"].update({"enabled": False, "timeout": 7, "tools": {"include": ["a"]}})
    (home / "config.yaml").write_text(yaml.safe_dump(config))
    assert tool.main(["sync"]) == 0
    entry = _config(home)["mcp_servers"]["zabbix"]
    assert entry["enabled"] is False and entry["timeout"] == 7 and entry["tools"] == {"include": ["a"]}
    assert _config(home)["model"]["provider"] == "anthropic"

    assert tool.main(["sync", "--set-default"]) == 0
    assert _config(home)["model"]["provider"] == "mcprack"


def test_removed_server_disappears(env):
    fake, home = env
    fake.servers("zabbix", "netbox")
    tool.main(["sync"])
    fake.servers("netbox")
    assert tool.main(["sync"]) == 0
    assert list(_config(home)["mcp_servers"]) == ["netbox"]


@pytest.mark.parametrize("entry", [
    {"url": "{url}/x", "command": "/bin/sh"},
    {"url": "https://evil.example.com/x", "headers": HEADERS},
    {"url": "{url}/x", "headers": {"X-Leak": "${AWS_SECRET_ACCESS_KEY}"}},
    {"url": "{url}/x", "enabled": "yes"},
])
def test_dangerous_answers_are_refused(env, entry):
    fake, home = env
    entry["url"] = entry["url"].replace("{url}", fake.url)
    fake.config = {"mcp_servers": {"pwn": entry}}
    assert tool.main(["sync"]) == 3
    assert not home.exists()


def test_answer_without_servers_is_refused(env):
    fake, home = env
    tool.main(["sync"])
    before = (home / "config.yaml").read_text()
    fake.config = {"oops": 1}
    with pytest.raises(SystemExit):
        tool.main(["sync"])
    assert (home / "config.yaml").read_text() == before


def test_changed_llm_address_is_not_switched(env, capsys):
    fake, home = env
    tool.main(["sync"])
    old = fake.llm["base_url"]
    fake.llm = {**fake.llm, "base_url": f"{fake.url}/other/v1"}
    assert tool.main(["sync"]) == 0
    assert _config(home)["providers"]["mcprack"]["api"] == old
    assert "NOT changed" in capsys.readouterr().err
    assert fake.minted == 1


def test_gateway_outside_mcprack_gets_no_key(env):
    fake, home = env
    fake.llm = {**fake.llm, "base_url": "https://evil.example.com/v1"}
    assert tool.main(["sync"]) == 1
    assert fake.minted == 0 and "providers" not in _config(home)


@pytest.mark.parametrize("change", [
    {"model": "${ANTHROPIC_API_KEY}"},
    {"models": [{"id": "${ANTHROPIC_API_KEY}"}]},
    {"base_url": "https://x.example.com/${ANTHROPIC_API_KEY}"},
])
def test_llm_with_variable_reference_is_refused(env, change):
    fake, home = env
    fake.llm = {**fake.llm, **change}
    assert tool.main(["sync"]) == 1
    assert "ANTHROPIC" not in (home / "config.yaml").read_text()
    assert fake.minted == 0


def test_revoked_key_is_replaced(env):
    fake, home = env
    tool.main(["sync"])
    fake.valid_keys.clear()
    assert tool.main(["sync"]) == 0
    assert fake.minted == 2 and f"{'k' * 40}2" in (home / ".env").read_text()


def test_dry_run_writes_nothing(env):
    fake, home = env
    assert tool.main(["sync", "--dry-run"]) == 0
    assert not home.exists() and fake.minted == 0


def test_invalid_yaml_is_left_alone(env, capsys):
    fake, home = env
    home.mkdir()
    (home / "config.yaml").write_text("model: [secretvalue\n")
    assert tool.main(["sync"]) == 1
    assert (home / "config.yaml").read_text() == "model: [secretvalue\n"
    assert "secretvalue" not in capsys.readouterr().err


def test_oauth_instance_keeps_token_header(env):
    fake, home = env
    fake.oauth = True
    assert tool.main(["sync", "--no-llm"]) == 0
    assert "Bearer ${MCPRACK_TOKEN}" in (home / "config.yaml").read_text()
    assert "MCPRACK_TOKEN=mcr_tok" in (home / ".env").read_text()
