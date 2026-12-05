raise AssertionError("SOURCE_SCHEMA_FIXTURE_MUST_NOT_EXECUTE")

class _Node:
    def __init__(self, tag, attrs, parent=None):
        self.tag, self.attrs, self.parent, self.kids, self.text = tag, dict(attrs), parent, [], []

    def walk(self):
        for k in self.kids:
            yield k
            yield from k.walk()

    def find_all(self, pred):
        return [n for n in self.walk() if pred(n)]

    def classes(self):
        return (self.attrs.get("class") or "").split()

    def inner_text(self, skip=None) -> str:
        parts = list(self.text)
        for k in self.kids:
            if not (skip and skip(k)):
                parts.append(k.inner_text(skip))
        return re.sub(r"\s+", " ", " ".join(parts)).strip()

class _Tree(HTMLParser):
    VOID = {"input", "br", "img", "meta", "link", "hr", "source", "area", "col", "embed", "wbr", "base", "param", "track"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = self.cur = _Node("#root", {})

    def handle_starttag(self, tag, attrs):
        n = _Node(tag, attrs, self.cur)
        self.cur.kids.append(n)
        if tag not in self.VOID:
            self.cur = n

    def handle_endtag(self, tag):
        c = self.cur
        while c is not self.root and c.tag != tag:
            c = c.parent
        if c is not self.root:
            self.cur = c.parent

    def handle_data(self, data):
        if self.cur.tag not in ("script", "style"):
            self.cur.text.append(data)

def public_fields(page_html: str) -> list[dict]:
    """The form's fields from the server-rendered /apply HTML, in lever_page's field shape (enough for the planner):
    standard questions by their li label, card questions from each card's baseTemplate JSON."""
    t = _Tree()
    t.feed(page_html)
    tmpl = {}
    for n in t.root.find_all(lambda n: n.tag == "input" and (n.attrs.get("name") or "").endswith("[baseTemplate]")):
        try:
            tmpl[n.attrs["name"][:-len("[baseTemplate]")]] = json.loads(n.attrs.get("value") or "")
        except ValueError:
            pass
    out, seen = [], set()
    for li in t.root.find_all(lambda n: n.tag == "li" and "application-question" in n.classes()):
        ins = li.find_all(lambda n: n.tag in ("input", "select", "textarea") and n.attrs.get("name")
                          and (n.attrs.get("type") or "").lower() not in ("hidden", "submit", "button"))
        if not ins or ins[0].attrs["name"] in seen:
            continue
        el = ins[0]
        name, typ = el.attrs["name"], (el.attrs.get("type") or el.tag).lower()
        seen.add(name)
        lab = next(iter(li.find_all(lambda n: "application-label" in n.classes())), None)
        label = lab.inner_text(skip=lambda k: "required" in k.classes()) if lab else ""
        req = bool(li.find_all(lambda n: "required" in n.classes() and n.tag == "span")) or any("required" in i.attrs for i in ins)
        mc = re.match(r"^(cards\[[^\]]+\])\[field(\d+)\]$", name)
        card = tmpl.get(mc.group(1)) if mc else None
        tf = ((card or {}).get("fields") or [])[int(mc.group(2))] if card else None
        boxes = [i for i in ins if i.attrs.get("name") == name]
        texts = [((i.parent.inner_text() if i.parent and i.parent.tag == "label" else "") or i.attrs.get("value") or "")
                 for i in boxes]
        if tf:
            label, req = (tf.get("text") or label).strip(), bool(tf.get("required"))
            texts = [o.get("text", "") for o in tf.get("options") or []] or texts
        widget = ("file" if typ == "file" else "radio" if typ == "radio" else
                  ("checkbox" if len(boxes) <= 1 else "checkbox_group") if typ == "checkbox" else
                  "select" if el.tag == "select" else "textarea" if el.tag == "textarea" else
                  "typeahead" if "location-input" in el.classes() else "text")
        if el.tag == "select":
            texts = [o.inner_text() for o in el.find_all(lambda n: n.tag == "option")]
        if widget == "checkbox" and not label:
            label = texts[0] if texts else ""
        f = {"fid": "name:" + name, "aid": name, "label": label, "widget": widget, "required": req, "value": "", "refs": {},
             "options": [{"text": x, "checked": False} for x in texts] if widget in ("radio", "checkbox", "checkbox_group", "select") else [],
             "section": (card or {}).get("text", "").strip()}
        if widget == "checkbox" and texts:
            f["box_text"] = texts[0]
        out.append(f)
    return out

def fetch_form(target: str) -> str | None:
    """The server-rendered /apply page over plain HTTP, or None."""
    url = LV.application_url(target)
    if not url:
        return None
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 career-harness/apply_lever.py"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.read().decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, OSError):
        return None
