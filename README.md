# Config Change Agent

A safe way to make bulk changes through a legacy admin tool that only lets you edit one field at a time.

This project is inspired by a problem I had at work. It uses a fictional ride-hailing company ("Metro Ride"), made-up cities and generic fare fields.

## The problem

Pricing teams change fare settings often: a new service tier, a seasonal adjustment, a correction across many cities. In many companies the only way to do that is a legacy admin panel:

- one field at a time, with no bulk edit
- no preview of what will change
- no record of who changed what and why
- no undo

## What this does

```
request  ->  plan (dry run)  ->  guardrails  ->  human approval  ->  apply  ->  read-back check  ->  audit log
                                                                                          \->  rollback
```

1. **Take the request.** You give the cities, services, fare field and percentage change.
2. **Dry run.** Shows every field that would change: old value, new value and % change. Nothing is touched.
3. **Guardrails.** Blocks unknown cities or fields, changes over ±30%, and values that would drop to zero or below.
4. **Approval.** A person types `apply` to confirm. Nothing goes live without it.
5. **Drift check.** If someone changed a live value after the plan was made, the agent stops and asks for a new plan.
6. **Apply and verify.** Writes through the legacy tool's one-field-at-a-time interface, then reads every value back to confirm it landed.
7. **Audit and rollback.** Every change is logged (who, when, what, why) with a snapshot, so any change can be undone in one command.

## Try it

Needs Python 3.9+ and no extra packages.

```bash
python agent.py plan --cities Northville Southport --services Economy --field per_km --pct 10
python agent.py apply plans/<id>.json
python agent.py log
python agent.py rollback <id>
python agent.py reset
```

### Optional extra in this demo: plain-English requests

My original tool does not do this. I added it here to show how AI could take the request. It needs an Anthropic API key.

```bash
export ANTHROPIC_API_KEY=...
python agent.py plan --ask "raise the per-km rate 10% for Economy in Northville and Southport"
```

Run the tests: `python test_agent.py`

## Files

| File | What it is |
|---|---|
| `legacy_admin.py` | The mock legacy panel: one field per write, no preview, no undo |
| `agent.py` | The agent: plan, guardrails, approval, apply, verify, audit, rollback |
| `data/seed_config.json` | Fictional starting configuration |
| `test_agent.py` | Checks that a dry run changes nothing, guardrails block bad changes, and rollback restores the original |

## Design choices

- **The legacy tool is not modified.** The agent works on top of it, because in real companies you rarely get to change the old system.
- **The core workflow uses no AI.** In the optional extra, Claude only turns English into a structured change. Guardrails, approval and writes are plain code.
- **Every write is reversible and checked.** A snapshot comes before the first write, and every value is read back after it.

## How I built it

I designed the workflow and built this demo with Claude as my coding partner. It is a simplified, fictional version of a problem I worked on in my job. It contains no company code or data, and it is not a copy of my original tool.
