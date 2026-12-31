"""FunnelRead core package — v2 architecture. See ``funnelread/core/README.md``."""
from __future__ import annotations

from funnelread.core.ident import BlockId, ChapterId, SourceId, parse_ref
from funnelread.core.refs import (
    REF_KEYS,
    iter_refs,
    load_paragraphs,
    ref_exists,
    resolve_ref,
)
from funnelread.core.ident import format_paragraph_ref
from funnelread.core.contract import ReadingContract, validate_reading_contract
from funnelread.core.asset import AssetError, load_asset, validate_asset
from funnelread.core.store import Store
from funnelread.core.gates import GateReport, run_gates

__all__ = [
    "AssetError",
    "BlockId",
    "ChapterId",
    "GateReport",
    "ReadingContract",
    "REF_KEYS",
    "SourceId",
    "Store",
    "format_paragraph_ref",
    "iter_refs",
    "load_asset",
    "load_paragraphs",
    "parse_ref",
    "ref_exists",
    "resolve_ref",
    "run_gates",
    "validate_asset",
    "validate_reading_contract",
]
