"""Record what every calculation of every FEMM 5 template returns, for the offline Output Data tests.

    set FEMM_DIR=<FEMM 5 bin folder>
    .venv\\Scripts\\python tests\\tools\\record_femm5_summaries.py <work dir> [--only spm,ipm]

Runs one job per femm_agent template through the real femm5 adapter (``femm_agent.studio.app.Studio``) with every
offered calculation at its cheapest allowed options (``CHEAP`` below), and writes
``tests/fixtures/femm5_calc_summaries.json``: per template the offered calculation ids and, per calculation,
the ``summary``, ``full_machine`` summary, ``columns`` and options of the job result. Nothing from the FEMM
installation is stored, only what the adapter returned. ``tests/test_studio_output_map.py`` maps every recorded
summary through the Output Data mapping and fails when a key would be dropped or lacks a unit decision.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "tests" / "fixtures" / "femm5_calc_summaries.json"
sys.path.insert(0, str(ROOT / "src"))

# cheapest options per calculation (the option validation of the adapter still applies)
CHEAP = {"cogging": {"steps": 13, "periods": 1.0}, "back_emf": {"steps": 12},
         "torque_vs_angle": {"steps": 3}, "animation": {"steps": 2}, "dq_map": {"grid": 4},
         "efficiency_map": {"grid": 4, "iron_loss": "none"}, "torque_vs_slip": {"points": 3},
         "force_vs_position": {"steps": 2}, "inductance_vs_current": {"points": 2}}


def scrub(v):
    """Local file paths (e.g. map_npz) are replaced: no machine paths in git (AGENTS.md, Repo hygiene)."""
    if isinstance(v, dict):
        return {k: scrub(x) for k, x in v.items()}
    if isinstance(v, list):
        return [scrub(x) for x in v]
    if isinstance(v, str) and (":\\" in v or ":/" in v or v.startswith("/")):
        return "<a path on the recording machine>"
    return v


def record(studio, template: str) -> dict:
    pv = studio.preview(template, {})
    offers = [o["id"] for o in pv["offers"]]
    exps = [{"id": o, "options": CHEAP.get(o, {})} for o in offers]
    jid = studio.submit(template, {}, exps)["job"]["id"]
    t0 = time.time()
    while not studio.get(jid).terminal:
        if time.time() - t0 > 3600:
            raise TimeoutError(template)
        time.sleep(1.0)
    job = studio.get(jid)
    res = job.result or {}
    calcs = {}
    for oid, x in (res.get("experiments") or {}).items():
        calcs[oid] = {"summary": x.get("summary"), "full_machine": (x.get("full_machine") or {}).get("summary"),
                      "columns": x.get("columns"), "options": x.get("options")}
    return {"offers": offers, "state": job.state, "errors": scrub(res.get("errors")), "calculations": scrub(calcs),
            "meta_keys": sorted((res.get("meta") or {}).keys()), "seconds": round(time.time() - t0, 1)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("work_dir")
    ap.add_argument("--only", default="")
    a = ap.parse_args(argv)
    from femm_agent import templates

    from femm_agent.studio.app import Studio

    names = [t["name"] for t in templates.list_templates()]
    if a.only:
        names = [n for n in names if n in a.only.split(",")]
    data = json.loads(OUT.read_text(encoding="utf-8")) if OUT.is_file() else {"templates": {}}
    st = Studio(Path(a.work_dir))
    try:
        for name in names:
            print("recording", name, flush=True)
            data["templates"][name] = record(st, name)
            print("  ", data["templates"][name]["state"], data["templates"][name]["seconds"], "s",
                  data["templates"][name]["errors"], flush=True)
            OUT.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    finally:
        st.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
