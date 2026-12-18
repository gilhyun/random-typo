"""Keep a single explicitly started proofreading round per project."""

import json
import os
from pathlib import Path
import re
import sqlite3

from prose import visible_prose


def open_store():
    base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    folder = base / "random-typo"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / "rounds.sqlite3"
    os.close(os.open(path, os.O_RDWR | os.O_CREAT, 0o600))
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    # Keep pre-session answer keys readable. An existing key never arms a project.
    db.execute("""CREATE TABLE IF NOT EXISTS rounds (
        key TEXT PRIMARY KEY, target TEXT NOT NULL, before_hash TEXT NOT NULL,
        after_hash TEXT NOT NULL, edits TEXT NOT NULL, delivered INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS sessions (
        id INTEGER PRIMARY KEY, project TEXT NOT NULL, state TEXT NOT NULL,
        alias TEXT, remaining TEXT NOT NULL DEFAULT '[]')""")
    db.execute("CREATE INDEX IF NOT EXISTS project_sessions ON sessions(project, id DESC)")
    return db


def current(db, project):
    root = Path(project).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Choose the project directory.")
    return db.execute("""SELECT s.*, r.target, r.before_hash, r.after_hash, r.edits, r.delivered
        FROM sessions AS s LEFT JOIN rounds AS r ON r.key = 'session:' || s.id
        WHERE s.project = ? ORDER BY s.id DESC LIMIT 1""", (str(root),)).fetchone()


def artifact(row):
    target = row["target"]
    for kind in ("screen", "body"):
        if target.startswith(kind + ":"):
            return kind, Path(target[len(kind) + 1:])
    return "file", Path(target)


def available(row):
    _, path = artifact(row)
    return path.is_file() and path.resolve() == path and path.is_relative_to(Path(row["project"]))


def word_pattern(word):
    pattern = re.escape(word)
    if word.isascii():
        pattern = r"(?<![a-z])" + pattern + r"(?![a-z])"
    return re.compile(pattern, re.IGNORECASE | re.ASCII)


def location(text, offset):
    prefix = text[:offset].removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    return dict(line=prefix.count("\n") + 1, column=len(prefix) - prefix.rfind("\n"),
                part=min(2, 3 * offset // len(text)))


def anchors(text, start, end):
    return dict(left=("\x02" + text[max(0, start - 32):start])[-32:],
                right=(text[end:end + 32] + "\x03")[:32])


def locate(text, visible, edit):
    """Match a seeded spelling to its passage, even when other edits shift its offset."""
    def score(match):
        now = anchors(text, match.start(), match.end())
        left = os.path.commonprefix([edit["left"][::-1], now["left"][::-1]])
        right = os.path.commonprefix([edit["right"], now["right"]])
        return len(left) + len(right)

    matches = list(word_pattern(edit["typo"]).finditer(visible))
    if not matches:
        return None, False
    ranked = sorted(((score(m), m) for m in matches), key=lambda pair: pair[0], reverse=True)
    best, match = ranked[0]
    if len(ranked) == 1 and best == len(edit["left"]) + len(edit["right"]):
        return match, False
    # A reader may fix the original passage and later type the same slip elsewhere.
    if edit["unique_original"]:
        for fixed in word_pattern(edit["original"]).finditer(visible):
            if any(m.start() <= fixed.start() and fixed.end() <= m.end() for m in matches):
                continue
            fixed_score = score(fixed)
            if fixed_score > best:
                full = len(edit["left"]) + len(edit["right"])
                # When both spellings moved, keep an uncertain match open for review.
                return None, fixed_score < full - 2
    if len(ranked) > 1 and ranked[1][0] == best:
        return None, True
    return match, False


def refresh(db, row, fields=None):
    """Retire only slips verified absent from the current manuscript or observed field."""
    if row is None or row["state"] not in ("active", "restoring"):
        return row
    if row["state"] == "active" and not row["delivered"]:
        return row
    kind, path = artifact(row)
    if not available(row):
        return row
    if kind == "file":
        fields = {None: path.read_bytes().decode("utf-8")}
    elif fields is None:
        return row
    remaining = []
    searchable = {}
    for edit in json.loads(row["remaining"]):
        field = edit.get("field")
        if field not in fields:
            remaining.append(edit)
            continue
        if field not in searchable:
            searchable[field] = visible_prose(fields[field])
        match, ambiguous = locate(fields[field], searchable[field], edit)
        if match:
            edit.pop("ambiguous", None)
            edit.update(start=match.start(), **location(fields[field], match.start()))
            remaining.append(edit)
        elif ambiguous:
            edit["ambiguous"] = True
            remaining.append(edit)
    updated = json.dumps(remaining, ensure_ascii=False)
    if updated != row["remaining"]:
        finished = "stopped" if row["state"] == "restoring" else "done"
        db.execute("UPDATE sessions SET state = ?, remaining = ? WHERE id = ?",
                   (row["state"] if remaining else finished, updated, row["id"]))
        return current(db, row["project"])
    return row


def start_round(db, project):
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = refresh(db, current(db, project))
        if row is not None and row["state"] in ("armed", "active", "restoring"):
            return False
        root = str(Path(project).expanduser().resolve(strict=True))
        db.execute("INSERT INTO sessions(project, state) VALUES (?, 'armed')", (root,))
        return True


def request_stop(db, project):
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = current(db, project)
        if row is not None and row["state"] in ("armed", "active"):
            # A crash can leave prepared typos in the artifact before confirmation.
            remaining = row["remaining"] if row["delivered"] else (row["edits"] or "[]")
            state = "restoring" if json.loads(remaining) else "stopped"
            db.execute("UPDATE sessions SET state = ?, remaining = ? WHERE id = ?", (state, remaining, row["id"]))


def restored_values(row, fields):
    output = fields.copy()
    by_field = {}
    for edit in json.loads(row["remaining"]):
        by_field.setdefault(edit.get("field"), []).append(edit)
    for field, edits in by_field.items():
        if field not in fields:
            continue
        text = fields[field]
        visible = visible_prose(text)
        changes = []
        for edit in edits:
            match, _ = locate(text, visible, edit)
            if match:
                original = edit["original"]
                if original.isascii() and match[0].isupper():
                    original = original.upper()
                elif original.isascii() and match[0].istitle():
                    original = original.capitalize()
                elif original.isascii() and match[0].islower():
                    original = original.lower()
                changes.append((match.start(), match.end(), original))
        for start, end, original in sorted(changes, reverse=True):
            text = text[:start] + original + text[end:]
        output[field] = text
    return output


def save_draw(db, row, alias, target, before, after, edits):
    key = "session:" + str(row["id"])
    db.execute("INSERT INTO rounds VALUES (?,?,?,?,?,0)",
               (key, target, before, after, json.dumps(edits, ensure_ascii=False)))
    db.execute("UPDATE sessions SET alias = ?, state = 'active' WHERE id = ?", (alias, row["id"]))


def deliver(db, row):
    db.execute("UPDATE rounds SET delivered = 1 WHERE key = ?", ("session:" + str(row["id"]),))
    state = "done" if not json.loads(row["edits"]) else "active"
    db.execute("UPDATE sessions SET state = ?, remaining = ? WHERE id = ?", (state, row["edits"], row["id"]))


def status(db, project, item=None, fields=None):
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = current(db, project)
        if fields is not None and (row is None or row["alias"] != item):
            raise ValueError("These passages belong to a different round.")
        row = refresh(db, row, fields)
        if row is None or row["state"] not in ("active", "restoring"):
            return {"state": row["state"] if row is not None else "off"}
        kind, path = artifact(row)
        state = "pending" if row["state"] == "active" and not row["delivered"] else row["state"]
        info = dict(state=state,
                    kind=kind, artifact=str(path), id=row["alias"])
        if kind != "file":
            edits = row["edits"] if state == "pending" else row["remaining"]
            info["fields"] = list(dict.fromkeys(e["field"] for e in json.loads(edits)))
        return info
