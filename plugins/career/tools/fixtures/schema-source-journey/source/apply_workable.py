raise AssertionError("SCHEMA_JOURNEY_SOURCE_MUST_NOT_EXECUTE")

def prepare(p, ctx: dict, st: dict) -> None:
    """The public form schema first (live runs fetch it; tests pass it in): its required flags win over the page's."""
    if ctx.get("api_fields") is None and ctx.get("live"):
        sc = WK.shortcode(st.get("url") or "")
        ctx["api_fields"] = WK.api_fields(sc) if sc else None
    ctx["api_required"] = {a["id"] for a in ctx.get("api_fields") or [] if a["required"]}

def extra(p, ctx: dict, st: dict, fields: list[dict], plan_only: bool) -> tuple[list[dict], list[dict]]:
    """The form API cross-check and the + Add blocks. Rows for what the page read did not cover."""
    rows, left = [], []
    api = ctx.get("api_fields")
    seen_ids = {f.get("aid") for f in fields} | {"resume"}
    seen_labels = {A.norm(f["label"]) for f in fields} | {"resume"}
    groups = {g["id"]: g for g in st.get("groups") or []}
    missing = []
    for a in api or []:
        if a["type"] == "group":
            g = groups.get(a["id"])
            if a["required"]:
                rows.append(F.need_row({"label": a["label"], "widget": "group", "required": True, "aid": a["id"],
                                        "fid": "group:" + a["id"], "options": []},
                                       f"{a['label']} is required: add it in the tab; the adapter does not fill Workable's + Add blocks yet"))
            else:
                left.append({"label": a["label"], "value": f"{(g or {}).get('entries', 0)} entries", "step": F.STEP,
                             "why": "optional + Add block, not added (the CV carries it)"})
            continue
        if a["id"] in seen_ids or A.norm(a["label"]) in seen_labels:
            continue
        missing.append(a["label"] or a["id"])
        if a["required"]:
            rows.append(F.need_row({"label": a["label"] or a["id"], "widget": "text", "required": True, "aid": a["id"],
                                    "fid": "api:" + a["id"], "options": [{"text": o} for o in a["options"]]},
                                   "the form API lists this required field, but the page read did not find it"))
    ctx["api_summary"] = None if api is None else {"fields": len(api), "required": sum(1 for a in api if a["required"]),
                                                    "not_on_page": missing}
    return rows, left
