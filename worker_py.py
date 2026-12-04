"""Pyodide worker 的 Python 入口：复用生产版 solve_gear.py。"""

import importlib.util
import json
import sys
import time

import numpy
import pandas
import scipy

_spec = importlib.util.spec_from_file_location("solve_gear", "/solve_gear.py")
_solve_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_solve_mod)


def solve_request(payload_json):
    payload = json.loads(payload_json or "{}")

    raw_constraints = payload.get("constraints") or []
    if isinstance(raw_constraints, list):
        constraints = {
            c["stat"]: c["min"]
            for c in raw_constraints
            if c.get("stat") and float(c.get("min") or 0) > 0
        }
    else:
        constraints = raw_constraints

    started = time.perf_counter()
    result = _solve_mod.solve_gear_data(
        items_path="/solver_items.csv",
        sets_path="/solver_sets.csv",
        constraints=constraints,
        target_stat=payload.get("target_stat") or "spell_power",
        allow_dual_wield=bool(payload.get("allow_dual_wield")),
        force_shield=bool(payload.get("force_shield")),
        excluded_ids=payload.get("excluded_ids") or [],
        conversions=payload.get("conversions") or [],
    )
    result["solve_seconds"] = time.perf_counter() - started
    result["versions"] = {
        "python": sys.version.split()[0],
        "numpy": numpy.__version__,
        "pandas": pandas.__version__,
        "scipy": scipy.__version__,
    }
    return json.dumps(result, ensure_ascii=False, default=float)
