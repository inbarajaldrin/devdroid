# Frozen AST input, never imported or executed as an original module.
raise AssertionError('COMPANY_SOURCE_MUST_NOT_EXECUTE')
import re

def norm(s) -> str:
    """Lowercase, straight quotes, punctuation to spaces — for comparing labels and option text."""
    s = str(s or '').replace('\xa0', ' ').replace('’', "'").replace('“', '"').replace('”', '"').lower()
    s = re.sub('\\(required\\)|\\(optional\\)', ' ', s)
    s = re.sub('[^a-z0-9]+', ' ', s)
    return re.sub('\\s+', ' ', s).strip()
