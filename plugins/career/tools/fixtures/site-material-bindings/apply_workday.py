raise AssertionError("MATERIAL_ORIGINAL_MUST_NOT_EXECUTE")

MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                      "september", "october", "november", "december"], 1)}

def latex_text(s: str) -> str:
    s = re.sub(r"(?<!\\)%.*$", "", s, flags=re.M)
    s = re.sub(r"\\href\{[^}]*\}\{([^}]*)\}", r"\1", s)
    for _ in range(3):
        s = re.sub(r"\\(?:textit|textbf|emph|underline|textsc)\{([^{}]*)\}", r"\1", s)
    s = s.replace("\\&", "&").replace("\\%", "%").replace("\\_", "_").replace("~", " ").replace("\\\\", " ")
    s = re.sub(r"\\[a-zA-Z]+\*?(\[[^\]]*\])?", "", s)
    return re.sub(r"\s+", " ", s.replace("{", "").replace("}", "")).strip()

def parse_month_year(s: str) -> str | None:
    m = re.match(r"\s*([A-Za-z]+)\s+(\d{4})", s or "")
    if not m or m.group(1).lower() not in MONTHS:
        return None
    return f"{m.group(2)}-{MONTHS[m.group(1).lower()]:02d}"

def parse_exp_tex(path: Path) -> dict:
    """One CV experience module → {title, company, start, end, current, description, source}. Text verbatim."""
    raw = Path(path).read_text()
    m = re.search(r"\\entry\{([^}]*)\}\{([^}]*)\}", raw)
    if not m:
        raise ValueError(f"no \\entry{{title}}{{dates}} in {path}")
    title, dates = latex_text(m.group(1)), latex_text(m.group(2))
    after = raw[m.end():]
    head = re.split(r"\\begin\{(?:expbullets|bullets|subentries)\}", after)[0]
    lines = [ln for ln in (latex_text(x) for x in re.split(r"\\\\|\n", head)) if ln]
    # Bullet blocks in order; a block's heading is the text between the previous block and it (a sub-project name
    # such as "Prompt to Assembly" in the sub-entry layout), so the description reads like the PDF.
    parts, pos = [], len(head)
    for bm in re.finditer(r"\\begin\{(expbullets|bullets)\}(.*?)\\end\{\1\}", after, flags=re.S):
        gap = after[pos:bm.start()]
        gap = re.sub(r"\\(?:begin|end)\{subentries\}", "", gap)
        gap = re.sub(r"\\entry\{([^}]*)\}\{[^}]*\}", r"\1", gap)
        heading = latex_text(re.sub(r"^\s*\\item\s+", "", gap.strip()))
        items = [latex_text(b) for b in re.findall(r"\\item\s+(.*?)(?=\\item|$)", bm.group(2), flags=re.S)]
        parts.append((heading, [b for b in items if b]))
        pos = bm.end()
    start_s, _, end_s = dates.partition(" - ")
    current = end_s.strip().lower() in ("present", "current", "now")
    project = " ".join(lines[1:])
    desc = [project] if project else []
    for heading, items in parts:
        if heading: desc.append(heading + ":")
        desc += [f"- {b}" for b in items]
    return {"title": title, "company": lines[0] if lines else "", "start": parse_month_year(start_s),
            "end": None if current else parse_month_year(end_s), "current": current, "dates": dates,
            "description": "\n".join(desc), "source": A.rel_career(Path(path))}

def work_history(paths: list[Path] | None = None, profile: dict | None = None) -> list[dict]:
    # The experience entries the sent CV (two-page.tex) actually includes, in its order (2026-11-01: the old
    # full snippets put wording on Workday that the uploaded PDF does not have).
    default = [p for p in cv_inputs() if p.name.startswith("exp-")]
    jobs = [prefer_profile_description(parse_exp_tex(p), profile)
            for p in (paths if paths is not None else default)]
    return sorted(jobs, key=lambda j: j["start"] or "", reverse=True)

def prefer_profile_description(job: dict, profile: dict | None) -> dict:
    """The role description written for forms (profile.yml `work_history`, matched by the CV file name) replaces the
    CV-derived dump of sub-headings and bullets (user, 2026-11-01: "is that how a role description is meant to be
    written?"). Title, company and dates stay from the CV entry."""
    name = Path(job.get("source") or "").name
    for w in (profile or {}).get("work_history") or []:
        if not isinstance(w, dict) or Path(str(w.get("cv_source") or "")).name != name:
            continue
        if w.get("leave_empty"):                     # optional field, left blank on purpose (RISE, user 2026-11-01)
            return dict(job, description="", description_source="profile: work_history (left empty)")
        if w.get("description"):
            return dict(job, description=str(w["description"]).strip(), description_source="profile: work_history")
    return job

def cv_inputs(driver: Path = CV_DRIVER) -> list[Path]:
    """The snippet files the CV driver \\input{}s (commented-out lines skipped), in order."""
    out = []
    for line in Path(driver).read_text().splitlines():
        code = re.sub(r"(?<!\\)%.*$", "", line)
        for name in re.findall(r"\\input\{([^}]+)\}", code):
            path = (Path(driver).parent / name).with_suffix(".tex")
            if path.exists(): out.append(path.resolve())
    return out

def skills_from_tex(path: Path | None = None) -> list[str]:
    """Skills from the CV's skills block. Two layouts: `\\item \\textbf{Area} a, b` (skills-core) and
    `\\item[\\textbf{Area}] **tools**, methods` (skills-1p): there only the bold tools are taken, or the whole line when
    it has no bold part (lines that are all tools)."""
    if path is None:
        path = next((p for p in cv_inputs() if "skills" in p.name), SKILLS_TEX)
    out, seen = [], set()
    text = Path(path).read_text()
    items = re.findall(r"\\item\s+\\textbf\{[^}]*\}\s*(.*)", text)
    for line in re.findall(r"\\item\[\\textbf\{[^}]*\}\]\s*(.*)", text):
        bold = re.findall(r"\\textbf\{([^}]*)\}", line)
        items.append(", ".join(bold) if bold else line)
    for item in items:
        for part in re.split(r",(?![^()]*\))", latex_text(item)):
            for s in re.split(r"\s+and\s+", part.strip()):
                s = s.strip().rstrip(".")
                if s and s.lower() not in seen:
                    seen.add(s.lower())
                    out.append(s)
    return out
