"""Structured models for extracted amendment notes."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class AmendmentRecord:
    record_id: str
    reference: str
    source_document_id: str
    raw_text: str
    normalized_text: str
    operation: str
    amending_document: Optional[str] = None
    target_provision_id: Optional[str] = None
    effective_from: Optional[str] = None
    # Preserve the exact cue/date text so the normalized value remains auditable.
    effective_date_source_text: Optional[str] = None
    source_pages: List[int] = field(default_factory=list)
    # Each entry ties note lines back to their original PDF block and page.
    source_blocks: List[Dict[str, Any]] = field(default_factory=list)
    extraction_confidence: Optional[float] = None
    review_status: str = "PENDING"
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
