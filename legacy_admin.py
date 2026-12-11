"""A stand-in for a legacy admin panel.

Real legacy tools often let you change one field at a time, with no bulk edit,
no preview and no undo. This mock copies that: the only write operation is
set_field(), one value per call. The agent has to work within that limit,
just as it would with a real system it is not allowed to change.
"""
import json
import shutil
from pathlib import Path

DATA = Path(__file__).parent / "data"
LIVE = DATA / "live_config.json"
SEED = DATA / "seed_config.json"


def _load():
    if not LIVE.exists():
        shutil.copy(SEED, LIVE)
    return json.loads(LIVE.read_text())


def read_all():
    """Return the whole current configuration (read-only view)."""
    return _load()


def get_field(city, service, field):
    return _load()[city][service][field]


def set_field(city, service, field, value):
    """The only write the 'legacy panel' allows: one field, one value."""
    cfg = _load()
    if field not in cfg[city][service]:
        raise KeyError(f"Unknown field {field}")
    cfg[city][service][field] = value
    LIVE.write_text(json.dumps(cfg, indent=2))


def reset():
    """Put the demo back to its starting state."""
    shutil.copy(SEED, LIVE)
