import re

MAX_REPORT_CHARS = 12000
RUNAWAY_PATTERNS = [
    r"\n\s*问题补充",
    r"\n\s*补充问题",
    r"\n\s*response\s*:",
    r"\n\s*###\s*input",
    r"\n\s*###\s*response",
]


def _dedupe_repeated_paragraphs(text: str) -> str:
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    if not paragraphs:
        return text.strip()

    seen = set()
    cleaned = []
    for paragraph in paragraphs:
        key = re.sub(r"\s+", " ", paragraph).strip().lower()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(paragraph)
    return "\n\n".join(cleaned).strip()


def _dedupe_repeated_lines(text: str) -> str:
    lines = text.splitlines()
    if not lines:
        return text.strip()

    seen = set()
    cleaned = []
    for line in lines:
        raw = line.rstrip()
        if not raw:
            cleaned.append("")
            continue
        key = re.sub(r"\s+", " ", raw).strip().lower()
        if key in {"-", "*", "1.", "2.", "3."}:
            cleaned.append(raw)
            continue
        if len(key) >= 2 and key in seen:
            continue
        seen.add(key)
        cleaned.append(raw)
    text = "\n".join(cleaned)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def sanitize_report(text: str, max_chars: int = MAX_REPORT_CHARS) -> str:
    content = str(text or "").strip()
    if not content:
        return ""

    earliest = None
    for pattern in RUNAWAY_PATTERNS:
        m = re.search(pattern, content, flags=re.IGNORECASE)
        if not m:
            continue
        if m.start() <= 0:
            continue
        if earliest is None or m.start() < earliest:
            earliest = m.start()
    if earliest is not None:
        content = content[:earliest].rstrip()

    content = re.sub(r"\n{3,}", "\n\n", content)
    content = _dedupe_repeated_paragraphs(content)
    content = _dedupe_repeated_lines(content)

    if len(content) > max_chars:
        content = content[:max_chars] + "\n\n...[报告过长，已截断]"
    return content.strip()
