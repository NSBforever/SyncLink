"""Every element a page script looks up must exist in its page (a renamed class once broke sending)."""
import re
from pathlib import Path

import pytest

FRONT = Path(__file__).resolve().parent.parent / "frontend"
CREATED_BY_SCRIPT = {"#clip-chip", "#exp", "#exp-bar", ".toast"}


@pytest.mark.parametrize("script, page", [("phone.js", "phone.html"), ("desktop.js", "desktop.html")])
def test_script_selectors_exist_in_page(script, page):
    js = (FRONT / script).read_text("utf-8") + (FRONT / "common.js").read_text("utf-8")
    html = (FRONT / page).read_text("utf-8")
    ids = set(re.findall(r'\bid="([\w-]+)"', html))
    classes = {c for attr in re.findall(r'\bclass="([^"]+)"', html) for c in attr.split()}
    missing = []
    for sel in set(re.findall(r'\$\("([#.][\w-]+)', js)) - CREATED_BY_SCRIPT:
        known = ids if sel[0] == "#" else classes
        if sel[1:] not in known:
            missing.append(sel)
    assert not missing, f"{script} looks up {missing}, which {page} doesn't contain"
