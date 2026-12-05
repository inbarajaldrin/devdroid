raise AssertionError("SCHEMA_JOURNEY_SOURCE_MUST_NOT_EXECUTE")

def fill_form(site: Site, p, ctx: dict, rec: dict, st: dict, plan_only: bool, live: bool) -> tuple[list[dict], list[dict]]:
    rows, left = [resume_row(site, p, ctx, st, plan_only, live)], []
    fields = p.fields() if plan_only else FP.wait_stable(p, timeout=15, settle=1.5, need_value=0)
    for f0 in fields:
        f = f0 if plan_only else (p.read(f0) or f0)          # fresh refs: earlier writes can re-render the form
        if f.get("aid") in (ctx.get("api_required") or ()) and not f["required"]:
            f = dict(f, required=True)                       # the site's form schema says required
        if f["widget"] == "file":
            if re.search(r"cover", f["label"], re.I):
                rows.append(cover_letter_row(p, f, ctx, rec, plan_only))
            elif re.search(r"\bportfolio\b|work samples?", f["label"], re.I):   # apply.py's @portfolio rule
                rows.append(material_row(p, f, ctx, rec, plan_only, "portfolio"))
            continue                                         # the resume input is handled above
        if f["widget"] == "checkbox" and not f["required"] and site.leave.search(f["label"]):
            left.append({"label": f["label"], "value": f.get("value") or "", "step": STEP,
                         "why": "a consent the user gives or not; the harness never ticks it"})
            continue
        rows.append(field_row(site, p, f, ctx, plan_only))
        if not plan_only:
            pace(live, 0.3, 0.8)
    if site.extra:
        more, more_left = site.extra(p, ctx, st, fields, plan_only)
        rows += more
        left += more_left
    if not plan_only:
        C.reread(p, rows, pause=1.0 if live else 0.2)
    return rows, left
