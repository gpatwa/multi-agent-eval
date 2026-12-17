"""Refresh docs/data/evidence.json from Epoch AI's benchmark data and OpenRouter's price list, then re-render the
Intelligence page.

    python scripts/refresh_evidence.py            # fetch, rewrite evidence.json if the content changed, rebuild docs/intel.html
    python scripts/refresh_evidence.py --check    # fetch only; exit 1 if evidence.json is out of date (no writes)

Exit codes: 0 up to date or refreshed, 1 out of date (--check), 3 a source could not be read or looked wrong (nothing
written). The fetch date alone never counts as a change, so an unchanged day produces no commit.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from eval_agents.evidence import JOBS, collect, dump  # noqa: E402

PATH = ROOT / "docs" / "data" / "evidence.json"


def same_content(a: dict, b: dict) -> bool:
    strip = lambda e: {k: v for k, v in e.items() if k != "fetched"}  # noqa: E731
    return strip(a) == strip(b)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    try:
        new = collect()
    except Exception as e:  # network, bad zip, bad JSON: report it, leave the old file alone
        print(f"[refresh-evidence] could not read a source: {type(e).__name__}: {e}")
        return 3
    wanted = sum(len(j["benchmarks"]) for j in JOBS.values())
    if new["missing_benchmarks"] or len(new["models"]) < 10 or len(new["scores"]) < wanted:
        print(f"[refresh-evidence] source looks different from what was expected: missing {new['missing_benchmarks']}, "
              f"{len(new['models'])} models, {len(new['scores'])} of {wanted} benchmarks. Nothing written.")
        return 3
    current = json.loads(PATH.read_text()) if PATH.exists() else {}
    stale = not same_content(new, current)
    print(f"[refresh-evidence] {len(new['models'])} models, {len(new['scores'])} benchmarks; {'changed' if stale else 'unchanged'}")
    if args.check:
        return 1 if stale else 0
    if stale:
        PATH.write_text(dump(new))
        subprocess.run([sys.executable, str(ROOT / "scripts" / "build_site.py")], check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
