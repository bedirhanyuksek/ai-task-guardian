"""Bounded local history of observed percentage-point drops, never token conversions."""
from contextlib import closing
import hashlib
import json
import math
from pathlib import Path
import sqlite3

MIN_SAMPLES = 3
MAX_SAMPLES = 20
MAX_SECONDS = 3600


def group_key(root, step):
    group = step.get("cost_group")
    if group is not None and (not isinstance(group, str) or not group.strip()):
        raise ValueError("cost_group must be a non-empty string")
    identity = [group] if group else [step["step_id"], step.get("title", "")]
    return hashlib.sha256(json.dumps([str(root.resolve()), identity]).encode()).hexdigest()


def sample(start, end):
    """Reject ambiguous boundaries, visible resets and incomplete windows."""
    if not start or not end or start.get("epoch") != end.get("epoch"):
        return None
    if not 0 < end["at"] - start["at"] <= MAX_SECONDS:
        return None
    before, after = start["values"], end["values"]
    if not before or before.keys() != after.keys():
        return None
    drops = {}
    for key, value in before.items():
        if not 0 < after[key] < value <= 100:
            return None
        drops[key] = math.ceil((round(value - after[key], 6)) * 100) / 100
        if not drops[key]:
            return None
    return drops


class History:
    def __init__(self, root, agent, directory=None):
        self.root = root
        self.agent = agent
        directory = directory or Path.home() / ".guardian" / "subscriptions"
        self.path = directory / "costs.sqlite3"

    def peer_seen(self, start, end):
        """Reject samples when another Guardian chat sampled this agent in the interval."""
        own = start.get("session_key")
        if not own:
            return False
        for path in self.path.parent.glob("*"):
            if len(path.name) != 64 or path.name == own:
                continue
            try:
                state = json.loads(path.read_text())
                if state.get("agent") == self.agent and start["at"] <= state["at"] <= end["at"]:
                    return True
            except (OSError, ValueError, KeyError, AttributeError, TypeError):
                continue
        return False

    def record(self, step, start, end):
        drops = sample(start, end)
        if not drops or self.peer_seen(start, end):
            return False
        group = group_key(self.root, step)
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path, timeout=1)) as db, db:
                db.execute("""CREATE TABLE IF NOT EXISTS observations (
                    agent TEXT, category TEXT, started REAL, ended REAL, costs TEXT,
                    PRIMARY KEY (agent, started, ended))""")
                db.execute("BEGIN IMMEDIATE")
                # Two known tasks charged to one agent over the same period
                # cannot both claim its entire drop. Exclude both observations.
                conflict = db.execute(
                    "UPDATE observations SET costs=NULL WHERE agent=? AND started<? AND ended>?",
                    (self.agent, end["at"], start["at"])).rowcount
                db.execute("INSERT OR IGNORE INTO observations VALUES (?,?,?,?,?)",
                           (self.agent, group, start["at"], end["at"],
                            None if conflict else json.dumps(drops)))
                db.execute("""DELETE FROM observations WHERE rowid IN (
                    SELECT rowid FROM observations WHERE agent=? AND category=?
                    ORDER BY ended DESC LIMIT -1 OFFSET ?)""", (self.agent, group, MAX_SAMPLES))
                return not conflict
        except (sqlite3.Error, OSError):
            return False

    def estimates(self, steps, windows):
        if not windows or not self.path.is_file():
            return {}
        estimates = {}
        try:
            with closing(sqlite3.connect(self.path, timeout=1)) as db:
                for step in steps:
                    if step.get("status") == "completed":
                        continue
                    rows = db.execute("""SELECT costs FROM observations
                        WHERE agent=? AND category=? AND costs IS NOT NULL""",
                                      (self.agent, group_key(self.root, step)))
                    observations = [json.loads(row[0]) for row in rows]
                    matches = [obs for obs in observations if obs.keys() == windows.keys()]
                    n = len(matches)
                    if n >= MIN_SAMPLES:
                        rank = math.ceil(n * .8) - 1
                        estimates[step["step_id"]] = {
                            "samples": n,
                            "points": {w: sorted(obs[w] for obs in matches)[rank] for w in windows},
                        }
        except (sqlite3.Error, ValueError, TypeError, AttributeError):
            return {}
        return estimates
