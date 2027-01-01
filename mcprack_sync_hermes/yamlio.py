"""Read and write Hermes' config.yaml without losing the user's comments.

`load` returns plain data; `write` reads the file again as a round-trip
document and applies only the differences to it, so comments, key order and
quoting of everything that did not change stay as the user wrote them."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

from mcprack_client.write import atomic_write_text
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError


def _yaml() -> YAML:
    yaml = YAML()  # round-trip, safe: no arbitrary object construction
    yaml.preserve_quotes = True
    yaml.width = 4096  # never re-fold long lines
    return yaml


def _plain(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_plain(item) for item in value]
    return value


def _document(path: Path) -> Any:
    if not path.is_file():
        return None
    try:
        document = _yaml().load(path.read_text(encoding="utf-8-sig"))
    except YAMLError as exc:
        # The parser's message quotes the offending line, which may hold a key.
        mark = getattr(exc, "problem_mark", None)
        where = f" (line {mark.line + 1})" if mark else ""
        raise ValueError(f"invalid YAML in {path}{where}") from None
    if document is not None and not isinstance(document, dict):
        raise ValueError(f"expected a YAML mapping in {path}")
    return document


def load(path: Path) -> dict[str, Any]:
    document = _document(path)
    return {} if document is None else _plain(document)


def _patch(target: Any, data: dict[str, Any]) -> None:
    for key in [key for key in target if key not in data]:
        del target[key]
    for key, value in data.items():
        current = target.get(key)
        if isinstance(current, dict) and isinstance(value, dict):
            _patch(current, value)
        elif key not in target or current != value:
            target[key] = value


def write(path: Path, data: dict[str, Any], signature: Any) -> None:
    document = _document(path)
    if document is None:
        document = data
    else:
        _patch(document, data)
    buffer = io.StringIO()
    _yaml().dump(document, buffer)
    text = buffer.getvalue()
    # YAML anchors make several keys share one object: patching one would then
    # change the others. Never write anything that does not read back as meant.
    if _plain(_yaml().load(text)) != data:
        raise ValueError(f"cannot update {path} safely (YAML anchors or merge keys?) - nothing was written")
    atomic_write_text(path, text, backup=True, expect_signature=signature)
