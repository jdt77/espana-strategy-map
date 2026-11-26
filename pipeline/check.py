#!/usr/bin/env python3
"""Sanity checks on data/*.json after a build:  python3 pipeline/check.py [--data data]"""
import argparse
import json
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=os.path.join(ROOT, "data"))
    a = ap.parse_args()
    load = lambda n: json.load(open(os.path.join(a.data, n + ".json"), encoding="utf-8"))
    world, cities, nation, lenses, res = load("world"), load("cities"), load("nation"), load("lenses"), load("resources")
    provinces, communities = load("provinces"), load("communities")
    n = world["grid"]["cols"] * world["grid"]["rows"]
    problems, notes = [], []

    for key in ("water", "country", "muni", "prov", "ccaa", "elev", "relief", "cover"):
        if len(world[key]) != n:
            problems.append(f"world.{key} has {len(world[key])} values, grid has {n}")
    spain = [i for i in range(n) if world["water"][i] == 0 and world["country"][i] == 0]
    notes.append(f"{len(spain)} Spanish land hexes of {n}; {len(cities)} cities; {len(res['items'])} resources")
    spain_set = set(spain)
    for c in cities:
        if c["cell"] not in spain_set:
            problems.append(f"city {c['name']} sits on a non-Spanish or water hex")
    for it in res["items"]:
        if it["cell"] not in spain_set:
            problems.append(f"resource {it['name']} sits on a non-Spanish or water hex")
    for p in provinces:
        if not p["cells"]:
            problems.append(f"province {p['name']} has no hex")
        if not p.get("capital"):
            problems.append(f"province {p['name']} has no capital city")
    nat = nation["nation"]
    psum = sum(p["population"] for p in provinces)
    if abs(psum - nat["population"]) > 1:
        problems.append(f"provinces add up to {psum}, nation says {nat['population']}")
    notes.append(f"population {nat['population']:,}; GDP {nat.get('gdp') or 0:,.0f} €; yields " +
                 ", ".join(f"{k} {v:,.0f}" if isinstance(v, (int, float)) else f"{k} -" for k, v in nat["yields"].items()))
    for k, v in nat["yields"].items():
        if not isinstance(v, (int, float)) or v <= 0:
            problems.append(f"national yield {k} is missing")
    for lens in lenses["lenses"]:
        vals = lens["values"]
        if len(vals) != n:
            problems.append(f"lens {lens['id']} has {len(vals)} values")
        got = [v for i, v in enumerate(vals) if v is not None]
        cover = sum(1 for i in spain if vals[i] is not None) / max(1, len(spain))
        if cover < 0.85:
            problems.append(f"lens {lens['id']} covers only {cover:.0%} of Spanish hexes")
        if any(isinstance(v, float) and math.isnan(v) for v in got):
            problems.append(f"lens {lens['id']} contains NaN")
        notes.append(f"lens {lens['id']:<13} {cover:5.0%} of hexes, domain {lens['domain'][0]:.4g} .. {lens['domain'][1]:.4g}")
    expected = {"density", "growth", "age", "over65", "foreign", "alone", "income", "gini", "unemployment", "degrees"}
    missing = expected - {l["id"] for l in lenses["lenses"]}
    if missing:
        problems.append("lenses missing: " + ", ".join(sorted(missing)))
    for t in ("wonder", "nuclear", "airport", "university"):
        if not any(i["type"] == t for i in res["items"]):
            problems.append(f"no resources of type {t}")
    print("\n".join(notes))
    if problems:
        print("\nPROBLEMS:\n- " + "\n- ".join(problems))
        return 1
    print("\nall checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
