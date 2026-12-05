# Static fixture input, never import this source module.
raise RuntimeError("ORIGINAL_SOURCE_MUST_NOT_EXECUTE")
import re
import custom_apply as C

DATE_RX = re.compile('\\b\\d{1,2}/\\d{1,2}/\\d{4}\\b|\\b\\d{4}-\\d{2}-\\d{2}\\b')

VOLATILE_LINE = re.compile('^(<date>|follow .{1,120} to stay up to date with their page)$', re.I)

def review_key(text: str) -> str:
    """The review text's digest with what is not an answer taken out: full dates masked, and the volatile lines
    (VOLATILE_LINE) and blank lines dropped. Every answer must still be the same text."""
    lines = [ln.strip() for ln in DATE_RX.sub('<date>', text or '').splitlines()]
    return C.review_digest('\n'.join((ln for ln in lines if ln and (not VOLATILE_LINE.match(ln)))))
