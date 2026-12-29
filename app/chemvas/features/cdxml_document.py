"""Bounded CDXML document import and integrity-bound editable snapshots.

Native objects are the interchange representation. A snapshot comment preserves
Chemvas-only editing state only while the native XML remains byte-identical.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from chemvas.domain.document import (
    CANVAS_FILE_VERSION,
    MAX_DOCUMENT_BYTES,
    build_document_payload,
    extract_document_state,
    normalize_json_numbers,
)
from chemvas.domain.document.cdxml_source import (
    UnsafeCdxmlDeclarationsError,
    reject_unsafe_cdxml_declarations,
)
from chemvas.domain.json_io import strict_json_loads

_MARKER = re.compile(
    rb"\n<!-- ChemvasDocument:([0-9a-f]{64}):([A-Za-z0-9+/=]+) -->[ \t\r\n]*\Z"
)


@dataclass(frozen=True)
class CdxmlDocument:
    state: dict[str, Any]
    source_sha256: str
    omitted_decorations: int = 0
    has_snapshot: bool = False


def embed_document(raw: bytes, state: dict[str, Any]) -> bytes:
    payload = build_document_payload(state, CANVAS_FILE_VERSION)
    encoded = base64.b64encode(json.dumps(payload, ensure_ascii=True).encode())
    result = (
        raw
        + b"\n<!-- ChemvasDocument:"
        + hashlib.sha256(raw).hexdigest().encode()
        + b":"
        + encoded
        + b" -->\n"
    )
    if len(result) > MAX_DOCUMENT_BYTES:
        raise ValueError("CDXML document exceeds the document byte limit")
    return result


def bound_snapshot_state(raw: bytes) -> dict[str, Any] | None:
    """Read a validated snapshot from bounded, already checked single-page XML."""
    return _decode_bound_snapshot(raw, _MARKER.search(raw))


def _decode_bound_snapshot(
    raw: bytes, match: re.Match[bytes] | None
) -> dict[str, Any] | None:
    if (
        not match
        or hashlib.sha256(raw[: match.start()]).hexdigest().encode() != match[1]
    ):
        return None
    payload = strict_json_loads(
        base64.b64decode(match[2], validate=True).decode("utf-8")
    )
    state = normalize_json_numbers(extract_document_state(payload))
    assert isinstance(state, dict)
    return state


def read_cdxml_document(path: str | Path) -> CdxmlDocument:
    with Path(path).open("rb") as stream:
        raw = stream.read(MAX_DOCUMENT_BYTES + 1)
    return parse_cdxml_document(raw)


def parse_cdxml_document(
    raw: bytes,
    *,
    allow_decorative_omissions: bool = False,
    preprocess_for_render: bool = False,
) -> CdxmlDocument:
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise ValueError("CDXML document exceeds the document byte limit")
    digest = hashlib.sha256(raw).hexdigest()
    try:
        text = raw.decode("utf-8-sig")
        try:
            reject_unsafe_cdxml_declarations(text)
        except UnsafeCdxmlDeclarationsError as exc:
            raise ValueError(
                "CDXML entity declarations and internal DTDs are not supported"
            ) from exc
        root = ET.fromstring(text)
    except (UnicodeError, ET.ParseError) as exc:
        raise ValueError("Not a valid UTF-8 CDXML document") from exc

    if root.tag != "CDXML" or len(root.findall("page")) != 1:
        raise ValueError("CDXML editing requires exactly one page")
    marker = _MARKER.search(raw)
    state = _decode_bound_snapshot(raw, marker)
    if state is not None:
        from chemvas.features.cdxml_editable_arrows import promote_snapshot_arrows

        promote_snapshot_arrows(state)
        build_document_payload(state, CANVAS_FILE_VERSION)
        return CdxmlDocument(state, digest, has_snapshot=True)
    from chemvas.features.cdxml_preservation import PreservingImporter

    # Standard graph-only files are editable once a 2D layout exists.
    # Never regenerate a partial drawing or replace supplied 3D coordinates.
    # Even a stale snapshot marker suppresses automatic depiction.
    if marker is None and (
        preprocess_for_render
        or all(
            not any(key in node.attrib for key in ("p", "xyz", "Position3D"))
            for node in root.iter("n")
        )
    ):
        from chemvas.features.cdxml_render_preprocessing import (
            maybe_preprocess_external_cdxml,
        )

        text = maybe_preprocess_external_cdxml(text, root)
    importer = PreservingImporter(text)
    omitted = 0
    if allow_decorative_omissions:
        from chemvas.features.cdxml_decorative_omissions import omit_decorative_arcs

        omitted = omit_decorative_arcs(importer)
    return CdxmlDocument(importer.state(), digest, omitted)
