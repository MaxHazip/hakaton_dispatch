"""Limited demonstration data-entry extraction, not a medical decision engine."""
import re
from collections import defaultdict

from backend.app.schemas.models import Fact, TranscriptSegment


def extract_explicit_age(segments: list[TranscriptSegment]) -> Fact:
    # Only explicit numeric self-report in a caller turn; never infer from symptoms.
    evidence = defaultdict(list)
    for segment in segments:
        if segment.speaker != "caller":
            continue
        for match in re.finditer(r"\bмне\s+(\d{1,3})\s+(?:год|года|лет)\b", segment.text, re.IGNORECASE):
            number = int(match.group(1))
            if segment.id not in evidence[number]:
                evidence[number].append(segment.id)
    if len(evidence) == 1:
        value, ids = next(iter(evidence.items()))
        return Fact(code="age", status="known", value=value, unit="years", source="ai", evidence_segment_ids=ids)
    return Fact(code="age", status="conflict" if evidence else "unknown", value=None, unit="years", source="ai",
                evidence_segment_ids=list(dict.fromkeys(i for ids in evidence.values() for i in ids)))
