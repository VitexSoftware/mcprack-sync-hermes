"""mcprack-sync-hermes: Hermes Agent's MCP servers and LLM from mcprack."""

from __future__ import annotations

import argparse
import socket
import sys
from typing import Any

from mcprack_client.api import McprackApiError, create_llm_key, fetch_agent, llm_key_works
from mcprack_client.cli import run_cli
from mcprack_client.validate import origin_of
from mcprack_client.write import ConcurrentModification, file_signature

from . import yamlio
from .envfile import read_env, set_env
from .paths import config_path, env_path, skills_dir
from .provider import KEY_VARIABLE, EndpointChange, current_address, merge_llm, needs_key

TOKEN_VARIABLE = "MCPRACK_TOKEN"
TOKEN_REFERENCE = "${" + TOKEN_VARIABLE + "}"
# Per-server settings the user makes in Hermes: a sync never overrides them.
KEEP_LOCAL = frozenset({
    "enabled", "timeout", "connect_timeout", "tools", "ssl_verify", "client_cert",
    "supports_parallel_tool_calls", "auth", "oauth",
})


def _servers(remote: dict[str, Any]) -> dict[str, Any]:
    servers = remote.get("mcp_servers")
    return servers if isinstance(servers, dict) else {}


class Sync:
    """One run: what the server list needs, remembered for after the merge."""

    def __init__(self) -> None:
        self.needs_token = False

    def prepare(self, remote: dict[str, Any], settings: Any) -> dict[str, Any]:
        """Hermes entries carry no `type`; the shared validation requires one."""
        servers = remote.get("mcp_servers")
        if not isinstance(servers, dict):
            # Never let an unexpected answer look like "no servers selected",
            # which would remove every managed one.
            raise SystemExit(f"mcprack: the answer from {settings.url} has no mcp_servers - nothing was written")
        prepared = {}
        for name, entry in servers.items():
            if isinstance(entry, dict):
                # A non-boolean `enabled` is left for the validation to refuse.
                if "enabled" in entry and not isinstance(entry["enabled"], bool):
                    entry = {**entry, "enabled-is-not-a-boolean": True}
                entry = {"type": "http", **entry}
            prepared[name] = entry
        return {**remote, "mcp_servers": prepared}

    def transform(self, remote: dict[str, Any], settings: Any) -> dict[str, Any]:
        servers = {
            name: {key: value for key, value in entry.items() if key != "type"}
            for name, entry in _servers(remote).items()
        }
        self.needs_token = any(
            TOKEN_REFERENCE in str((entry.get("headers") or {}).values()) for entry in servers.values()
        )
        return {**remote, "mcp_servers": servers}

    def after(self, args: argparse.Namespace, settings: Any) -> int:
        try:
            if self.needs_token:
                _store(args, {TOKEN_VARIABLE: settings.token})
            code = 0 if args.no_llm else sync_llm(args, settings)
        except (ValueError, RuntimeError, OSError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
        if not args.dry_run:
            print("note:      a running Hermes picks MCP changes up with /reload mcp")
        return code


def _store(args: argparse.Namespace, values: dict[str, str]) -> None:
    path = env_path()
    for name in set_env(path, values, dry_run=args.dry_run):
        print(f"{'would set' if args.dry_run else 'set'}:       {name} in {path}")


def gateway_key(args: argparse.Namespace, settings: Any, llm: dict[str, Any], config: dict[str, Any]) -> str | None:
    """This installation's key for the mcprack LLM gateway: the one in .env
    while the gateway accepts it, otherwise a new one minted with the sync token
    (the previous key of this host is revoked). None on --dry-run when a new one
    would be needed. The key only ever goes to mcprack's own origin."""
    own = {origin_of(u) for u in (settings.url, *settings.trusted_origins)} - {None}
    if origin_of(llm["base_url"]) not in own:
        raise ValueError(
            f"mcprack advertises its LLM gateway at {llm['base_url']}, outside {settings.url} - no key is sent there"
        )
    key = read_env(env_path()).get(KEY_VARIABLE, "")
    same_url = current_address(config).rstrip("/") == llm["base_url"].rstrip("/")
    if same_url and key.startswith("mcpk_"):
        if llm_key_works(llm["base_url"], key, allow_insecure=settings.allow_insecure):
            return key
        print("llm:       the gateway no longer accepts Hermes' key (expired or revoked) - getting a new one")
    if args.dry_run:
        print("llm:       would get a personal key for the LLM gateway (POST /api/v1/me/llm-key)")
        return None
    try:
        created = create_llm_key(
            settings.url, settings.token, client="hermes", host=socket.gethostname(),
            allow_insecure=settings.allow_insecure,
        )
    except McprackApiError as exc:
        if exc.status == 403:
            raise ValueError(
                "the sync token may not create LLM keys - create a token with scopes config:read, llm:access "
                f"and proxy:access at {settings.url}/account/tokens, then run configure again"
            ) from exc
        if exc.status == 404:
            raise ValueError(f"the LLM gateway is not enabled on {settings.url}") from exc
        raise
    print("llm:       got a personal key for the LLM gateway" +
          (f" (valid until {created['expires_at']})" if created.get("expires_at") else ""))
    return created["token"]


def sync_llm(args: argparse.Namespace, settings: Any) -> int:
    try:
        agent = fetch_agent(settings.url, settings.token, allow_insecure=settings.allow_insecure)
    except McprackApiError as exc:
        if exc.status == 404:
            print("llm:       this mcprack does not advertise an agent setup (older version) - skipped")
            return 0
        raise
    llm = agent["llm"]
    if llm is None:
        print("llm:       mcprack advertises no LLM - model settings left alone")
        return 0

    path = config_path()
    config = yamlio.load(path)
    try:
        _content, changes = merge_llm(config, llm, set_default=args.set_default)
    except EndpointChange as exc:
        # Not an error of the sync (the servers are done): report and leave it.
        print(
            f"llm:       mcprack now advertises {exc.new}, Hermes uses {exc.old} - NOT changed; "
            "run `mcprack-sync-hermes sync --set-default` if you trust the new address",
            file=sys.stderr,
        )
        return 0

    if llm.get("gateway") and not llm.get("api_key"):
        key = gateway_key(args, settings, llm, config)
    else:
        key = llm.get("api_key") if needs_key(llm) else None
    if key:
        _store(args, {KEY_VARIABLE: key})

    for change in changes:
        print(f"llm:       {change}")
    if not changes:
        print(f"llm:       {llm['base_url']} already configured")
    model = _content.get("model")
    if not (isinstance(model, dict) and str(model.get("provider", "")).endswith("mcprack")):
        print("llm:       Hermes keeps its current default model; --set-default switches to mcprack")
    if args.dry_run or not changes:
        return 0
    for _attempt in range(3):
        signature = file_signature(path)
        data, again = merge_llm(yamlio.load(path), llm, set_default=args.set_default)
        if not again:
            return 0
        try:
            yamlio.write(path, data, signature)
            print(f"wrote:     {path}")
            return 0
        except ConcurrentModification:
            continue
    raise RuntimeError(f"{path} keeps changing while it is being updated - nothing was written, try again")


def _extend_sync(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--no-llm", action="store_true",
        help="Only sync the MCP servers; leave Hermes' model settings alone",
    )
    parser.add_argument(
        "--set-default", action="store_true",
        help="Make the LLM mcprack advertises Hermes' default model (done automatically when Hermes "
        "has none yet); also accepts a changed LLM address, which a plain sync refuses",
    )


def main(argv: list[str] | None = None) -> int:
    sync = Sync()
    return run_cli(
        prog="mcprack-sync-hermes",
        description=(
            "Keep Hermes Agent in sync with mcprack: the MCP servers you selected and the LLM "
            "mcprack recommends (config.yaml), their secrets in .env. Honours HERMES_HOME."
        ),
        tool="hermes",
        api_client="hermes",
        # The sync has a token: ask for the header on OAuth instances too,
        # or the entries arrive without credentials.
        auth="token",
        servers_key="mcp_servers",
        resolve_config_path=config_path,
        argv=sys.argv[1:] if argv is None else argv,
        extra_keys=frozenset({"enabled"}),
        keep_local_keys=KEEP_LOCAL,
        extend_sync_parser=_extend_sync,
        load_config=yamlio.load,
        write_config=yamlio.write,
        prepare_remote=sync.prepare,
        transform_remote=sync.transform,
        after_sync=sync.after,
        resolve_skills_dir=skills_dir,
    )


if __name__ == "__main__":
    raise SystemExit(main())
