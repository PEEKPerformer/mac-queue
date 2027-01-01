"""The other Claude sessions on this Mac by the names they go by, so that one can write to another.

Claude Code keeps a small file for each open session, with its name and folder. It is not documented, so whatever is missing or
different there only means that nobody is named. The key files beside them are never opened.
"""
import hashlib
import json
import os
from pathlib import Path

import forecast
import gates


def everyone():
    """[{session, name, folder}] of the sessions that a person has open."""
    fake = os.environ.get("MACQ_SESSIONS")
    folder = Path(fake) if fake else None if os.environ.get("HEAVYQ_DIR") else Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "sessions"
    found = []
    for path in sorted(folder.glob("*.json")) if folder else []:
        try:
            one = json.loads(path.read_text())
            os.kill(int(one["pid"]), 0)
            if one.get("kind") == "interactive" and one.get("name") and one.get("cwd") and one.get("sessionId"):
                found.append({"session": one["sessionId"], "name": " ".join(str(one["name"]).split())[:60], "folder": one["cwd"]})
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return found


def names():
    return {one["session"]: one["name"] for one in everyone()}


def here(cwd):
    """Those in the same project as this folder, other worktrees of it included."""
    def project(folder):
        mark = hashlib.sha256(str(folder).encode()).hexdigest()[:16]
        return gates._cached(f"project {mark}", 600, lambda: forecast.project(folder)[0])
    mine = project(cwd)
    return [{"session": one["session"], "name": one["name"]} for one in everyone() if project(one["folder"]) == mine] if mine != str(Path.home()) else []
