import re
from voice.speech_format import sanitize_for_speech

_HALLUCINATION_PHRASES = {
    "thank you",
    "thanks for watching",
    "bye",
    "you",
}

_GREETING_WORDS = {"hey", "hay", "hi", "ok", "okay", "a"}
_FILLER_WORDS = {"uh", "um", "er", "ah", "well"}
_EXACT_NAMES = {"james"}
_PHONETIC_NAMES = {"james", "janes", "games", "jim"}

_WAKE_PREFIX_RE = re.compile(
    r"^\s*(?:(?:uh|um|er|ah|well)\s+[,.\-]?\s*)?(?:hey|hay|hi|ok(?:ay)?|a)\s*[,.\-]?\s*(?:james|janes|games|jim)\b[,.\-:!\s]*",
    re.IGNORECASE,
)

_WORD_RE = re.compile(r"[a-z0-9']+")


def is_hallucination(
    transcript: str,
    confidence: float = 1.0,
    in_followup: bool = False,
) -> bool:
    text = (transcript or "").strip()
    if not text:
        return True
    norm = text.lower().strip(".,!? ")
    if not norm:
        return True
    if norm in _HALLUCINATION_PHRASES:
        if not in_followup and confidence < 0.85:
            return True
        if confidence < 0.55:
            return True
    return False


def extract_wake_command(
    transcript: str,
    confidence: float = 1.0,
) -> tuple[bool, bool, str]:
    text = (transcript or "").strip()
    if not text:
        return False, False, ""

    words = _WORD_RE.findall(text.lower())[:3]
    if len(words) < 2:
        return False, False, text

    name_word = None
    if words[0] in _GREETING_WORDS and words[1] in _PHONETIC_NAMES:
        name_word = words[1]
    elif (
        len(words) >= 3
        and words[0] in _FILLER_WORDS
        and words[1] in _GREETING_WORDS
        and words[2] in _PHONETIC_NAMES
    ):
        name_word = words[2]

    if name_word is None:
        return False, False, text

    is_exact = name_word in _EXACT_NAMES
    min_conf = 0.35 if is_exact else 0.55
    if confidence < min_conf:
        return False, False, text

    m = _WAKE_PREFIX_RE.match(text)
    if m:
        remainder = text[m.end():].strip()
        return True, bool(remainder), remainder

    return False, False, text


def verify_and_strip_wake_phrase(
    transcript: str,
    require_wake_phrase: bool = True,
    min_chars: int = 2,
    confidence: float = 1.0,
    in_followup: bool = False,
) -> tuple[bool, str]:
    if is_hallucination(transcript, confidence=confidence, in_followup=in_followup):
        return False, ""

    if require_wake_phrase:
        matched, has_cmd, cmd = extract_wake_command(transcript, confidence=confidence)
        if not matched or not has_cmd:
            return False, ""
        cleaned = cmd
    else:
        cleaned = (transcript or "").strip()

    if len(cleaned) < min_chars or is_hallucination(cleaned, confidence=confidence, in_followup=in_followup):
        return False, ""

    return True, cleaned


_BARGE_IN_STOP_WORDS = {"stop", "wait", "cancel", "pause", "quiet", "no", "hold"}


def is_echo_bleed(transcript: str, currently_spoken_text: str) -> bool:
    spoken_clean = sanitize_for_speech(currently_spoken_text or "")
    transcript_words = _WORD_RE.findall((transcript or "").lower())
    if not transcript_words:
        return True
    # Allow crisp 1-word barge-in commands even during TTS playback
    if len(transcript_words) == 1 and transcript_words[0] in _BARGE_IN_STOP_WORDS:
        return False

    spoken_words = set(_WORD_RE.findall(spoken_clean.lower()))
    non_echo_words = [w for w in transcript_words if w not in spoken_words]
    return len(non_echo_words) < 2
