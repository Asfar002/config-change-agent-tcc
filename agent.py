"""Config change agent: plan -> dry run -> approve -> apply -> verify -> audit -> rollback.

Usage
  python agent.py plan --cities Northville Southport --services Economy --field per_km --pct 10
  python agent.py plan --ask "raise per km 10% for Economy in Northville and Southport"   (needs ANTHROPIC_API_KEY)
  python agent.py apply plans/<id>.json
  python agent.py rollback <id>
  python agent.py log
  python agent.py reset
"""
import argparse
import csv
import json
import os
import sys
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

import legacy_admin as admin

ROOT = Path(__file__).parent
PLANS = ROOT / "plans"
AUDIT = ROOT / "audit"
SNAPSHOTS = AUDIT / "snapshots"
LOG = AUDIT / "change_log.csv"

FIELDS = ["base_fare", "per_km", "per_min", "minimum_fare"]
MAX_ABS_PCT = 30          # guardrail: no single change bigger than +/-30%
DECIMALS = 3


# ---------- 1. Understand the request ----------

def parse_with_claude(text):
    """Turn a plain-English request into a structured change using a Claude tool call."""
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        sys.exit("Set ANTHROPIC_API_KEY to use --ask, or use --cities/--services/--field/--pct.")
    cfg = admin.read_all()
    tool = {
        "name": "propose_change",
        "description": "Structured fare change request.",
        "input_schema": {
            "type": "object",
            "properties": {
                "cities": {"type": "array", "items": {"type": "string", "enum": list(cfg)}},
                "services": {"type": "array", "items": {"type": "string", "enum": ["Economy", "Comfort"]}},
                "field": {"type": "string", "enum": FIELDS},
                "pct": {"type": "number", "description": "Percent change, e.g. 10 for +10%"},
            },
            "required": ["cities", "services", "field", "pct"],
        },
    }
    body = {
        "model": "claude-sonnet-5-5",
        "max_tokens": 500,
        "tools": [tool],
        "tool_choice": {"type": "tool", "name": "propose_change"},
        "messages": [{"role": "user", "content": f"Convert this fare change request: {text}"}],
    }
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=json.dumps(body).encode(),
        headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
    )
    with urllib.request.urlopen(req) as r:
        out = json.loads(r.read())
    for block in out["content"]:
        if block["type"] == "tool_use":
            return block["input"]
    sys.exit("Claude did not return a structured change.")


# ---------- 2. Plan and validate (dry run) ----------

def build_plan(cities, services, field, pct, note=""):
    cfg = admin.read_all()
    errors, rows = [], []
    if field not in FIELDS:
        errors.append(f"Unknown field '{field}'. Allowed: {FIELDS}")
    if abs(pct) > MAX_ABS_PCT:
        errors.append(f"{pct}% is outside the +/-{MAX_ABS_PCT}% guardrail")
    for c in cities:
        if c not in cfg:
            errors.append(f"Unknown city '{c}'")
            continue
        for s in services:
            if s not in cfg[c]:
                errors.append(f"Unknown service '{s}' in {c}")
                continue
            if field not in cfg[c][s]:
                continue
            old = cfg[c][s][field]
            new = round(old * (1 + pct / 100), DECIMALS)
            if new <= 0:
                errors.append(f"{c}/{s}/{field} would drop to {new}")
            rows.append({"city": c, "service": s, "field": field, "old": old, "new": new})
    return {
        "id": datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4],
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "request": {"cities": cities, "services": services, "field": field, "pct": pct, "note": note},
        "changes": rows,
        "errors": errors,
    }


def show(plan):
    print(f"\nPlan {plan['id']}  ({len(plan['changes'])} changes)")
    print(f"{'City':<12}{'Service':<10}{'Field':<14}{'Old':>8}{'New':>9}{'Change':>9}")
    for r in plan["changes"]:
        pct = (r["new"] / r["old"] - 1) * 100 if r["old"] else 0
        print(f"{r['city']:<12}{r['service']:<10}{r['field']:<14}{r['old']:>8}{r['new']:>9}{pct:>8.1f}%")
    for e in plan["errors"]:
        print(f"  BLOCKED: {e}")


# ---------- 3. Apply with approval, verify, audit ----------

def apply(plan_path, yes=False):
    plan = json.loads(Path(plan_path).read_text())
    show(plan)
    if plan["errors"]:
        sys.exit("\nPlan has errors. Nothing applied.")
    current = admin.read_all()
    drift = [r for r in plan["changes"] if current[r["city"]][r["service"]][r["field"]] != r["old"]]
    if drift:
        sys.exit("\nLive values changed since this plan was made. Re-plan first. Nothing applied.")
    if not yes and input("\nType 'apply' to make these changes: ").strip() != "apply":
        sys.exit("Cancelled. Nothing applied.")

    SNAPSHOTS.mkdir(parents=True, exist_ok=True)
    (SNAPSHOTS / f"{plan['id']}.json").write_text(json.dumps(current, indent=2))   # for rollback

    for r in plan["changes"]:
        admin.set_field(r["city"], r["service"], r["field"], r["new"])            # one field at a time

    failed = [r for r in plan["changes"] if admin.get_field(r["city"], r["service"], r["field"]) != r["new"]]
    status = "verified" if not failed else f"FAILED verification on {len(failed)} fields"
    _log(plan, "apply", status)
    print(f"\nApplied {len(plan['changes'])} changes. Read-back check: {status}.")


def rollback(change_id):
    snap = SNAPSHOTS / f"{change_id}.json"
    if not snap.exists():
        sys.exit(f"No snapshot for {change_id}")
    before = json.loads(snap.read_text())
    plan = json.loads((PLANS / f"{change_id}.json").read_text())
    for r in plan["changes"]:
        admin.set_field(r["city"], r["service"], r["field"], before[r["city"]][r["service"]][r["field"]])
    ok = all(admin.get_field(r["city"], r["service"], r["field"]) == r["old"] for r in plan["changes"])
    _log(plan, "rollback", "verified" if ok else "FAILED verification")
    print(f"Rolled back {change_id}: {'verified' if ok else 'check failed'}.")


def _log(plan, action, status):
    AUDIT.mkdir(exist_ok=True)
    new = not LOG.exists()
    with LOG.open("a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["time_utc", "change_id", "action", "user", "fields_changed", "request", "status"])
        w.writerow([datetime.now(timezone.utc).isoformat(timespec="seconds"), plan["id"], action,
                    os.environ.get("USER") or os.environ.get("USERNAME", "unknown"),
                    len(plan["changes"]), json.dumps(plan["request"]), status])


# ---------- CLI ----------

def main(argv=None):
    p = argparse.ArgumentParser(description="Plan, preview, apply and roll back config changes safely.")
    sub = p.add_subparsers(dest="cmd", required=True)
    pl = sub.add_parser("plan")
    pl.add_argument("--ask", help="plain-English request (uses Claude)")
    pl.add_argument("--cities", nargs="+")
    pl.add_argument("--services", nargs="+")
    pl.add_argument("--field")
    pl.add_argument("--pct", type=float)
    ap = sub.add_parser("apply")
    ap.add_argument("plan")
    ap.add_argument("--yes", action="store_true", help="skip the typed confirmation")
    rb = sub.add_parser("rollback")
    rb.add_argument("change_id")
    sub.add_parser("log")
    sub.add_parser("reset")
    a = p.parse_args(argv)

    if a.cmd == "plan":
        if a.ask:
            req = parse_with_claude(a.ask)
            plan = build_plan(req["cities"], req["services"], req["field"], req["pct"], note=a.ask)
        else:
            if not all([a.cities, a.services, a.field, a.pct is not None]):
                sys.exit("Give --ask, or all of --cities --services --field --pct")
            plan = build_plan(a.cities, a.services, a.field, a.pct)
        PLANS.mkdir(exist_ok=True)
        path = PLANS / f"{plan['id']}.json"
        path.write_text(json.dumps(plan, indent=2))
        show(plan)
        print(f"\nDry run only. Nothing changed. To apply: python agent.py apply {path.relative_to(ROOT)}")
    elif a.cmd == "apply":
        apply(a.plan, a.yes)
    elif a.cmd == "rollback":
        rollback(a.change_id)
    elif a.cmd == "log":
        print(LOG.read_text() if LOG.exists() else "No changes yet.")
    elif a.cmd == "reset":
        admin.reset()
        print("Demo config reset to seed values.")


if __name__ == "__main__":
    main()
