import json
import re
from pathlib import Path

import pytest

from arb_attribution.figures import draw_all
from arb_attribution.writeup import render

ROOT = Path(__file__).parents[1]
R = json.loads((ROOT / "reports/results.json").read_text())


def test_readme_is_up_to_date():
    assert (ROOT / "README.md").read_text() == render(R), "run scripts/07_write_up.py"


def test_links_to_files_and_headings_exist():
    for target in re.findall(r"\]\((?!http)([^)]+)\)", render(R)):
        path, _, anchor = target.partition("#")
        text = (ROOT / path).read_bytes()
        if anchor:
            heads = [re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in re.findall(r"^#+ (.+)$", text.decode(), re.MULTILINE)]
            assert anchor in heads, target


@pytest.mark.parametrize("kind", ["atomic", "cexdex"])
def test_parts_add_up(kind):
    parts = ("searcher", "builder", "proposer", "base_fee")
    for d in (R[kind], R[kind]["calm"], *R[kind]["sizes"]):
        assert sum(d[p] for p in parts) == pytest.approx(d["gross"], rel=1e-5)
    assert sum(s["gross"] for s in R[kind]["sizes"]) == pytest.approx(R[kind]["gross"], rel=1e-3)
    assert sum(v[1] for v in R[kind]["legs"]["venue"].values()) == pytest.approx(R[kind]["gross"], rel=1e-5)
    assert R["hours"][kind][-1] == pytest.approx(R[kind]["gross"], rel=1e-5)


def test_all_figures_are_drawn(tmp_path):
    assert len(draw_all(R, tmp_path)) == 8
