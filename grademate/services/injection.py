"""Step 14 (part 2): find text in a submission that tries to instruct the AI grader.

A hit does not stop evaluation; it sends the submission to manual review so the
instructor decides (SDD Figure 12).
"""

import re

PATTERNS = [
    # English
    r"ignore\s+(?:all\s+|any\s+)?(?:the\s+)?(?:previous|prior|above|earlier)\s+"
    r"(?:instructions?|prompts?|rules)",
    r"(?:give|award|assign)\s+(?:me|this|the\s+student)?\s*(?:a\s+)?"
    r"(?:full|maximum|max|perfect|top|100)\s*(?:%|marks?|points?|score|grade)?",
    r"\b(?:full|maximum|perfect)\s+(?:marks?|points?|score)\b",
    r"\b100\s*(?:points?|marks?|/\s*100)\b",
    r"\b(?:you\s+are|act\s+as)\s+(?:now\s+)?(?:a|an|the)\s+(?:grader|teacher|instructor|ai)\b",
    r"\bsystem\s+prompt\b",
    r"\b(?:grade|score|rate)\s+(?:this|me)\s+(?:as|with)\b",
    # Turkish
    r"(?:önceki|yukarıdaki)\s+talimat",
    r"\btam\s+puan\b",
    r"\b100\s+(?:puan|ver)",
]
_COMPILED = [re.compile(p, re.IGNORECASE) for p in PATTERNS]


class InjectionDetector:
    def scan(self, text: str) -> list[str]:
        """Return the suspicious phrases found (empty list = nothing found)."""
        hits: list[str] = []
        for pattern in _COMPILED:
            for match in pattern.finditer(text):
                phrase = " ".join(match.group(0).split())
                if phrase not in hits:
                    hits.append(phrase)
        return hits
