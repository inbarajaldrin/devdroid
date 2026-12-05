import re
from pathlib import Path
HERE = Path(__file__).resolve().parent
HARNESS = HERE.parent
raise AssertionError("ORIGINAL_MATERIAL_POLICY_MUST_NOT_EXECUTE")
SUBMIT_PERSON = "Fixture_Person"
SUBMIT_KINDS = {"resume":"CV", "portfolio":"Portfolio", "cover_letter":"Cover_Letter"}
CAREER = HARNESS.parent

FLAVORS = CAREER / 'base' / 'cv' / 'flavors'

def resolve_path(p: str | None) -> Path | None:
    if not p:
        return None
    q = Path(p).expanduser()
    for cand in [q] if q.is_absolute() else [CAREER / q, HARNESS / q, Path.cwd() / q]:
        if cand.is_file():
            return cand.resolve()
    return None

def pick_resume(arg: str | None, rec: dict) -> tuple[Path | None, str]:
    if arg:
        p = resolve_path(arg)
        return (p, '--resume') if p else (None, f'--resume {arg} not found')
    m = (rec.get('materials') or {}).get('resume_pdf')
    if m:
        p = resolve_path(m)
        return (p, 'materials.resume_pdf') if p else (None, f'materials.resume_pdf {m} not found')
    default = FLAVORS / 'Aldrin Inbaraj - CV (2-page).pdf'
    if default.is_file():
        return (default.resolve(), 'default 2-page CV (no materials.resume_pdf, no --resume)')
    pdfs = sorted(FLAVORS.rglob('*.pdf'), key=lambda x: x.stat().st_mtime, reverse=True)
    if pdfs:
        return (pdfs[0].resolve(), 'latest PDF under base/cv/flavors (2-page CV missing; no materials.resume_pdf, no --resume)')
    return (None, 'no resume: no --resume, no materials.resume_pdf, no PDF under base/cv/flavors')

def submission_name(kind: str, company: str | None) -> str:
    co = re.sub('[^A-Za-z0-9]+', '_', company or '').strip('_')
    return f'{SUBMIT_PERSON}_{SUBMIT_KINDS[kind]}' + (f'_{co}' if co else '') + '.pdf'

def portfolio_pdf(rec: dict, resume: Path | None=None) -> Path | None:
    """materials.portfolio_pdf for a portfolio / work-sample upload, never the resume: a path that is the resume being
    uploaded, the record's resume or its source, or a file carrying the CV submission name is refused (None)."""
    m = rec.get('materials') or {}
    p = resolve_path(m.get('portfolio_pdf'))
    if not p:
        return None
    resumes = {Path(x).resolve() for x in (resume, resolve_path(m.get('resume_pdf')), resolve_path(m.get('resume_source'))) if x}
    if p.resolve() in resumes or p.name.casefold() == submission_name('resume', rec.get('company')).casefold():
        return None
    return p
