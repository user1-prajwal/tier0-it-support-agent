"""Best-effort redaction of secrets the USER pasted into their question.

Applies only to text the user typed (Message.user_authored). Never applied to retrieved
chunks or system prompts: the corpus is curated, and a secret in a document is a corpus bug
to fix at the source, not something to hide at send time.

Deterministic and idempotent. Emails and usernames are kept: they are needed to answer.
Identifiers (hex digests, UUIDs, serials, record ids) are deliberately left alone.

Known misses: a bare random string with no keyword or known prefix, secrets described in
prose, secrets split across messages.
Known false positives: any value after token=/secret=/password=, and sk-/pk-/rk- followed
by 16+ characters.
"""

import re

PLACEHOLDER = "[REDACTED]"

_KEYWORDS = (
    r"(?:password|passwd|pwd|secret|token|api[_-]?key|apikey|access[_-]?key|private[_-]?key)"
)
_TOKEN_CHARS = r"[A-Za-z0-9._~+/=-]"

_PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----(?:.*?-----END [A-Z ]*PRIVATE KEY-----|.*\Z)",
    re.DOTALL,
)
_AUTH_HEADER = re.compile(
    r"(?i)\b(authorization\s*[:=]\s*)(?:(?:bearer|basic|token)\s+)?[^\s,;'\"]+"
)
_BEARER = re.compile(rf"(?i)\b(bearer\s+)(?={_TOKEN_CHARS}*[0-9._]){_TOKEN_CHARS}{{16,}}")
_KEY_SHAPES = re.compile(
    r"\b(?:"
    r"(?:sk|pk|rk)[-_][A-Za-z0-9_-]{16,}"
    r"|gsk_[A-Za-z0-9]{20,}"
    r"|gh[pousr]_[A-Za-z0-9]{30,}"
    r"|github_pat_[A-Za-z0-9_]{30,}"
    r"|AKIA[0-9A-Z]{16}"
    r"|xox[abprs]-[A-Za-z0-9-]{10,}"
    r"|AIza[0-9A-Za-z_-]{30,}"
    r"|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"
    r")"
)
_ASSIGN = re.compile(
    rf"(?i)(?<![\w.-])([\w.-]*{_KEYWORDS}[\w-]*)(\s*=\s*)(\"[^\"]*\"|'[^']*'|[^\s,;&\"']+)"
)
_QUOTED_PAIR = re.compile(
    rf"(?i)(?<![\w.-])([\"']?[\w.-]*{_KEYWORDS}[\w-]*[\"']?\s*:\s*)(\"[^\"]*\"|'[^']*')"
)


def redact(text: str) -> str:
    text = _PRIVATE_KEY.sub(PLACEHOLDER, text)
    text = _AUTH_HEADER.sub(rf"\g<1>{PLACEHOLDER}", text)
    text = _BEARER.sub(rf"\g<1>{PLACEHOLDER}", text)
    text = _KEY_SHAPES.sub(PLACEHOLDER, text)
    text = _ASSIGN.sub(rf"\g<1>\g<2>{PLACEHOLDER}", text)
    return _QUOTED_PAIR.sub(rf"\g<1>{PLACEHOLDER}", text)