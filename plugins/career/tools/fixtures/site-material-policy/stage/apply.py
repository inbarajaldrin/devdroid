import re
import shutil
from datetime import datetime
from pathlib import Path
HERE=Path(__file__).resolve().parent
HARNESS=HERE.parent
CAREER=HARNESS.parent
FLAVORS=CAREER/'base'/'cv'/'flavors'
APPLICATIONS=CAREER/'applications'
SUBMIT_PERSON='Fixture_Person'
SUBMIT_KINDS={'resume':'CV','portfolio':'Portfolio','cover_letter':'Cover_Letter'}
raise AssertionError('ORIGINAL_STAGE_SOURCE_MUST_NOT_EXECUTE')
def slug(s: str, n: int=40) -> str:
    s = re.sub('[^a-z0-9]+', '-', (s or '').lower()).strip('-')
    return s[:n].rstrip('-')

def app_dir(rec: dict) -> Path:
    """../applications/<company>/<YYYY-MM>_<role>/ (or materials.application_dir when set)."""
    m = (rec.get('materials') or {}).get('application_dir')
    if m:
        p = Path(m)
        return p if p.is_absolute() else CAREER / p
    company = rec['id'].split('--')[0]
    month = (rec.get('first_seen') or datetime.now().strftime('%Y-%m-%d'))[:7]
    return APPLICATIONS / company / f'{month}_{slug(rec.get('title', ''), 40)}'

def rel_career(p: Path) -> str:
    try:
        return str(Path(p).resolve().relative_to(CAREER.resolve()))
    except ValueError:
        return str(p)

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

def stage_for_submission(src: Path, rec: dict, kind: str='resume', adir: Path | None=None, generic: bool=False) -> Path:
    """Copy `src` to <application dir>/<submission name> (unchanged bytes) and return the copy. `generic`: the name
    without the company (Aldrin_Inbaraj_CV.pdf), for the job boards that keep every upload."""
    dest = (adir or app_dir(rec)) / submission_name(kind, None if generic else rec.get('company'))
    if Path(src).resolve() == dest.resolve():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.is_file() or dest.read_bytes() != Path(src).read_bytes():
        shutil.copy2(src, dest)
    return dest

def pick_submission_resume(arg: str | None, rec: dict, adir: Path | None=None, generic: bool=False) -> tuple[Path | None, str, str | None]:
    """pick_resume, then the submission copy: (copy to upload, how, original as a Career-relative path)."""
    src, how = pick_resume(arg, rec)
    if not src:
        return (None, how, None)
    orig = resolve_path((rec.get('materials') or {}).get('resume_source') or '') if not arg else None
    if orig and Path(src).name in (submission_name('resume', rec.get('company')), submission_name('resume', None)):
        src, how = (orig, f'{how}, refreshed from materials.resume_source')
    staged = stage_for_submission(src, rec, 'resume', adir, generic=generic)
    if Path(src).resolve() == staged.resolve():
        source = (rec.get('materials') or {}).get('resume_source') or rel_career(staged)
    else:
        source = rel_career(Path(src))
    return (staged, f'{how}; uploaded as {staged.name}', source)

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
