"""Merge the LLM mcprack advertises into Hermes' config.yaml: a
`providers.mcprack` entry and the `model` block. The same shape as mcprack's
own "Hermes Agent" setup; the key is only referenced, it lives in .env."""

from __future__ import annotations

from typing import Any

PROVIDER = "mcprack"
KEY_VARIABLE = "MCPRACK_LLM_KEY"
KEY_REFERENCE = "${" + KEY_VARIABLE + "}"
# Where Hermes looks for a provider's address, in its order of precedence.
ADDRESS_KEYS = ("base_url", "url", "api", "baseUrl")
# Keys of the `model` block that would override the selected provider.
_ROUTE_KEYS = ("base_url", "api", "api_key", "key_env", "api_key_env")


class EndpointChange(Exception):
    """mcprack advertises a different LLM address than the one Hermes already
    uses. Every prompt would go to the new address, so a scheduled sync does not
    switch it on its own."""

    def __init__(self, old: str, new: str):
        super().__init__(f"{old} -> {new}")
        self.old, self.new = old, new


def _mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def current_address(config: dict[str, Any]) -> str:
    """The address Hermes would use for the mcprack provider, or ""."""
    entry = _mapping(_mapping(config.get("providers")).get(PROVIDER))
    for key in ADDRESS_KEYS:
        value = entry.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def needs_key(llm: dict[str, Any]) -> bool:
    return bool(llm.get("gateway")) or llm.get("api_key") not in (None, "", "none")


def merge_llm(config: dict[str, Any], llm: dict[str, Any], *, set_default: bool) -> tuple[dict[str, Any], list[str]]:
    """Return (new config, list of human-readable changes).

    The provider becomes Hermes' default when `set_default`, or when Hermes has
    neither a default model nor a provider. Trust on first use: a configured
    address is only replaced with `set_default`, otherwise EndpointChange."""
    data = dict(config or {})
    base_url = llm["base_url"]
    old = current_address(data)
    if old and old.rstrip("/") != base_url.rstrip("/") and not set_default:
        raise EndpointChange(old, base_url)
    changes: list[str] = []

    providers = _mapping(data.get("providers"))
    before = _mapping(providers.get(PROVIDER))
    entry = dict(before)
    address_key = next((key for key in ADDRESS_KEYS if entry.get(key)), "api")
    for key in ADDRESS_KEYS:
        if key != address_key:
            entry.pop(key, None)
    entry[address_key] = base_url
    entry["api_key"] = KEY_REFERENCE if needs_key(llm) else "none"
    entry.setdefault("discover_models", bool(llm.get("gateway")))
    entry["extra_headers"] = {**_mapping(entry.get("extra_headers")), "X-MCPRack-Client": "hermes-agent"}
    if entry != before:
        providers[PROVIDER] = entry
        data["providers"] = providers
        changes.append(f"provider {PROVIDER}: {base_url}")

    raw = data.get("model")
    model = {"default": raw} if isinstance(raw, str) else _mapping(raw)
    ours = model.get("provider") in (PROVIDER, f"custom:{PROVIDER}")
    fresh = not model.get("default") and not model.get("provider")
    if not (set_default or fresh or ours):
        return data, changes

    wanted = dict(model)
    offered = {entry_["id"] for entry_ in llm.get("models") or []} | {llm["model"]}
    if set_default or fresh or wanted.get("default") not in offered:
        wanted["default"] = llm["model"]
    if not ours:
        for key in _ROUTE_KEYS:
            wanted.pop(key, None)
        wanted.pop("context_length", None)
        wanted["provider"] = PROVIDER
    wanted["api_mode"] = "chat_completions"
    # Hermes cannot ask a llama.cpp server for its context size; tell it.
    window = next(
        (m.get("context_window") for m in llm.get("models") or [] if m["id"] == wanted["default"]), None
    ) or (llm.get("context_window") if wanted["default"] == llm["model"] else None)
    if window:
        wanted["context_length"] = window
    else:
        wanted.pop("context_length", None)
    if wanted != model:
        data["model"] = wanted
        changes.append(f"default model: {wanted['default']} ({PROVIDER})")
    return data, changes
