"""Draw all figures of the write-up and write README.md, from reports/results.json alone. No node and no data needed.

Refresh reports/results.json with 07a_collect_results.py after the data has changed.
"""

import json
from pathlib import Path

from arb_attribution.figures import draw_all
from arb_attribution.writeup import render

if __name__ == "__main__":
    r = json.loads(Path("reports/results.json").read_text())
    names = draw_all(r, Path("reports/figures"))
    Path("README.md").write_text(render(r))
    print(f"wrote README.md and {len(names)} figures in reports/figures")
