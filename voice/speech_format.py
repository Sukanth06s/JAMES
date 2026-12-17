import re

_FENCED_CODE_RE = re.compile(r"```[\s\S]*?```", re.MULTILINE)
_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+", re.MULTILINE)
_BULLET_RE = re.compile(r"^\s*[-*+]\s+", re.MULTILINE)
_EMPHASIS_RE = re.compile(r"(\*\*|__|\*|_|~~)")
_MULTI_SPACE_RE = re.compile(r"\s{2,}")


def sanitize_for_speech(markdown_text: str) -> str:
    if not markdown_text:
        return ""

    text = markdown_text

    if _FENCED_CODE_RE.search(text):
        text = _FENCED_CODE_RE.sub(" I've included the code in the chat. ", text)

    text = _LINK_RE.sub(r"\1", text)
    text = _INLINE_CODE_RE.sub(r"\1", text)
    text = _HEADING_RE.sub("", text)
    text = _BULLET_RE.sub("", text)
    text = _EMPHASIS_RE.sub("", text)
    text = text.replace("\n", " ")
    return _MULTI_SPACE_RE.sub(" ", text).strip()
