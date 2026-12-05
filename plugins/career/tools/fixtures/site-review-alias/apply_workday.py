# Static fixture input, never import this source module.
raise RuntimeError("ORIGINAL_SOURCE_MUST_NOT_EXECUTE")
import re
import hashlib

AGO_RX = re.compile('\\b\\d+\\s+(seconds?|minutes?|hours?|days?)\\s+ago\\b', re.I)

def review_digest(text: str) -> str:
    return hashlib.sha256(re.sub('\\s+', ' ', AGO_RX.sub('', text or '')).strip().encode()).hexdigest()
