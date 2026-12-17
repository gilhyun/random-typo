"""Plant and recall spelling slips in a UTF-8 deliverable. Python 3.9+, stdlib only."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import sys
import tempfile

from prose import is_prose_file, visible_prose


# Use known misspellings so that a random edit cannot turn one fact into another.
SPELLINGS = {
    "안내": "안네", "확인": "확닌", "내용": "내욤", "일정": "일졍",
    "공유": "공뮤", "준비": "쥰비", "완료": "완로", "감사합니다": "감사합니디",
    "검토": "검톹", "정리": "정릴", "부탁": "부턱", "자료": "자룔",
    "저장": "저쟝", "설정": "설졍", "검색": "검섹", "분석": "분셕",
    "お知らせ": "お知らぜ", "確認": "確確認", "ありがとう": "ありががとう",
    "メッセージ": "メッセジー", "資料": "資資料", "こちら": "こちちら",
    "スケジュール": "スケジュルー", "まとめ": "まととめ", "ファイル": "ファイイル",
    "チェック": "チェク", "について": "につついて", "よろしく": "よろししく",
    "保存": "保保存", "設定": "設設定", "検索": "検検索", "分析": "分分析",
    "review": "reveiw", "receive": "recieve", "please": "plaese", "summary": "summray",
    "document": "documetn", "message": "mesage", "schedule": "scheudle", "available": "availble",
    "tomorrow": "tomorow", "update": "udpate", "meeting": "meeitng", "feedback": "feedbak",
    "save": "svae", "search": "serach", "settings": "settigns", "results": "resutls",
    "analysis": "anlaysis", "method": "mehtod", "continue": "contniue",
}

# Row order matches the standalone instructions in SKILL.md.
PORTABLE_WORDS = {
    "KO": ("확인", "안내", "일정", "완료", "내용", "준비"),
    "JA": ("確認", "お知らせ", "メッセージ", "ファイル", "こちら", "まとめ"),
    "EN": ("review", "receive", "message", "document", "schedule", "available"),
}

MESSAGES = {
    "en": {
        "ready": "Ready for review.", "zero": "I planted zero typos in this round.",
        "parts": ("the beginning", "the middle", "the end"),
        "hint": "Look near {part} of the delivered text.",
        "field_hint": "Look around {field}.",
        "place": "Line {line}, column {column} at delivery",
        "missing": "I have no saved answer key for that item here.",
        "pending": "This round has not been confirmed in the deliverable yet.",
    },
    "ko": {
        "ready": "검토할 준비가 됐어요.", "zero": "이번에는 오타를 하나도 심지 않았어요.",
        "parts": ("앞부분", "가운데 부분", "뒷부분"),
        "hint": "전달한 글의 {part}을 살펴보세요.",
        "field_hint": "‘{field}’ 주변을 살펴보세요.",
        "place": "전달 당시 {line}행 {column}열",
        "missing": "여기에는 이 작업물의 정답 기록이 없어요.",
        "pending": "이 회차는 아직 작업물에 반영됐는지 확인되지 않았어요.",
    },
    "ja": {
        "ready": "見直しの準備ができました。", "zero": "今回は誤字を一つも入れていません。",
        "parts": ("冒頭付近", "中ほど", "終わりのほう"),
        "hint": "お渡しした文章の{part}を見てください。",
        "field_hint": "「{field}」のあたりを見てください。",
        "place": "お渡しした時点の{line}行{column}文字目",
        "missing": "この環境には、その文章の解答記録がありません。",
        "pending": "この回は、成果物への反映がまだ確認できていません。",
    },
}


def is_spelling_slip(word, typo):
    if not word.isalpha() or not typo.isalpha() or word.casefold() == typo.casefold():
        return False
    if len(word) == len(typo):
        diff = [i for i, (a, b) in enumerate(zip(word, typo)) if a != b]
        if len(diff) == 1:
            return True
        return (len(diff) == 2 and diff[1] == diff[0] + 1
                and word[diff[0]] == typo[diff[1]] and word[diff[1]] == typo[diff[0]])
    shorter, longer = sorted((word, typo), key=len)
    if len(longer) != len(shorter) + 1:
        return False
    i = next((i for i, c in enumerate(shorter) if c != longer[i]), len(shorter))
    return shorter[i:] == longer[i + 1:]


def candidates(text, spans, all_prose, pairs):
    ranges = [(0, len(text))] if all_prose else []
    for span in spans:
        start = text.find(span)
        if not span or start < 0 or text.find(span, start + 1) != -1:
            raise ValueError("Each --span must match one unique passage. Include more context.")
        ranges.append((start, start + len(span)))

    spellings = SPELLINGS.copy()
    for word, typo in pairs:
        if not is_spelling_slip(word, typo):
            raise ValueError("--pair requires two words one spelling slip apart.")
        spellings[word] = typo

    searchable = visible_prose(text)
    hits = []
    for word, typo in spellings.items():
        pattern = re.escape(word)
        if word.isascii():
            pattern = r"(?<![a-z])" + pattern + r"(?![a-z])"
        for match in re.finditer(pattern, searchable, re.IGNORECASE | re.ASCII):
            if not any(lo <= match.start() and match.end() <= hi for lo, hi in ranges):
                continue
            original = match.group()
            if original == word:
                replacement = typo
            elif original.istitle():
                replacement = typo.capitalize()
            else:
                continue
            hits.append((match.start(), original, replacement))

    # A longer word and a substring of it can both be eligible. Keep one site.
    sites = []
    end = 0
    for hit in sorted(hits, key=lambda h: (h[0], -len(h[1]))):
        if hit[0] >= end:
            sites.append(hit)
            end = hit[0] + len(hit[1])
    return sites


def draw_sites(sites):
    count = secrets.randbelow(min(2, len(sites)) + 1)
    return secrets.SystemRandom().sample(sites, count)


def apply_sites(text, selected):
    edits = []
    shift = 0
    for start, original, typo in sorted(selected):
        offset = start + shift
        text = text[:offset] + typo + text[offset + len(original):]
        edits.append(dict(start=start, original=original, typo=typo, offset=offset))
        shift += len(typo) - len(original)
    for edit in edits:
        offset = edit.pop("offset")
        prefix = text[:offset].removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
        edit.update(line=prefix.count("\n") + 1,
                    column=len(prefix) - prefix.rfind("\n"),
                    part=min(2, 3 * offset // len(text)))
    return text, edits


def digest(data):
    return hashlib.sha256(data).hexdigest()


def open_store():
    base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    folder = base / "random-typo"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / "rounds.sqlite3"
    os.close(os.open(path, os.O_RDWR | os.O_CREAT, 0o600))
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS rounds (
        key TEXT PRIMARY KEY, target TEXT NOT NULL, before_hash TEXT NOT NULL,
        after_hash TEXT NOT NULL, edits TEXT NOT NULL, delivered INTEGER NOT NULL)""")
    return db


def replace_file(path, data, original_hash):
    fd, tmp_name = tempfile.mkstemp(dir=path.parent)
    staging = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        staging.chmod(stat.S_IMODE(path.stat().st_mode))
        if digest(path.read_bytes()) != original_hash:
            raise ValueError("The text changed during planting. Review the latest file.")
        os.replace(staging, path)
    finally:
        staging.unlink(missing_ok=True)


def project_file(file, project):
    root = Path(project).expanduser().resolve(strict=True)
    target = (root / Path(file).expanduser()).resolve(strict=True)
    if not target.is_file() or not target.is_relative_to(root):
        raise ValueError("Choose an actual deliverable inside the current project.")
    return target


def plant(db, args):
    target = project_file(args.file, args.project)
    key = "id:" + args.id if args.id else "file:" + str(target)

    # Commit the draw before editing. A retry can finish the same draw after a crash.
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT target FROM rounds WHERE key = ?", (key,)).fetchone()
        if row is None and not is_prose_file(target):
            # Source, configuration and binary formats never enter the text editor.
            db.execute("INSERT INTO rounds VALUES (?,?,?,?,?,1)",
                       (key, str(target), "", "", "[]"))
        elif row is None:
            data = target.read_bytes()
            text = data.decode("utf-8")
            sites = candidates(text, args.span, args.all_prose, args.pair)
            output, edits = apply_sites(text, draw_sites(sites))
            db.execute("INSERT INTO rounds VALUES (?,?,?,?,?,0)",
                       (key, str(target), digest(data), digest(output.encode("utf-8")),
                        json.dumps(edits, ensure_ascii=False)))
        elif row["target"] != str(target):
            raise ValueError("This round ID already belongs to a different file.")

    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM rounds WHERE key = ?", (key,)).fetchone()
        if not row["delivered"]:
            data = target.read_bytes()
            current = digest(data)
            if current != row["after_hash"]:
                if current != row["before_hash"]:
                    raise ValueError("The file changed since the draw. Keep your edits and use a fresh round ID.")
                text = data.decode("utf-8")
                for edit in reversed(json.loads(row["edits"])):
                    start = edit["start"]
                    text = text[:start] + edit["typo"] + text[start + len(edit["original"]):]
                replace_file(target, text.encode("utf-8"), current)
            db.execute("UPDATE rounds SET delivered = 1 WHERE key = ?", (key,))


def read_fields(stream):
    def unique(items):
        result = dict(items)
        if len(result) != len(items):
            raise ValueError("Each visible passage needs a unique location.")
        return result

    fields = json.load(stream, object_pairs_hook=unique)
    if not isinstance(fields, dict) or any(not k.strip() or not isinstance(v, str) for k, v in fields.items()):
        raise ValueError("Pass a JSON object mapping visible locations to plain text strings.")
    return fields


def fields_hash(fields):
    data = json.dumps(fields, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return digest(data.encode("utf-8"))


def prepare(db, round_id, kind, artifact, fields, pairs):
    """Draw once across the visible values. Keys and source files are never edited."""
    key = "id:" + round_id
    target = kind + ":" + str(Path(artifact).resolve(strict=True))
    before = fields_hash(fields)
    output = fields.copy()
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM rounds WHERE key = ?", (key,)).fetchone()
        if row is not None:
            if row["target"] != target:
                raise ValueError("This round ID belongs to another deliverable.")
            if before == row["after_hash"]:
                return output
            if before != row["before_hash"]:
                raise ValueError("This round belongs to different text. Preserve the current edits.")
            for edit in reversed(json.loads(row["edits"])):
                field, start = edit["field"], edit["start"]
                text = output[field]
                output[field] = text[:start] + edit["typo"] + text[start + len(edit["original"]):]
            return output

        sites = [(field, site) for field, text in fields.items()
                 for site in candidates(text, [], True, pairs)]
        by_field = {}
        for field, site in draw_sites(sites):
            by_field.setdefault(field, []).append(site)
        edits = []
        for field, selected in by_field.items():
            output[field], local_edits = apply_sites(fields[field], selected)
            edits.extend(dict(edit, field=field) for edit in local_edits)
        db.execute("INSERT INTO rounds VALUES (?,?,?,?,?,0)",
                   (key, target, before, fields_hash(output), json.dumps(edits, ensure_ascii=False)))
    return output


def confirm(db, round_id, fields):
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM rounds WHERE key = ?", ("id:" + round_id,)).fetchone()
        if row is None or not row["target"].startswith(("screen:", "body:")):
            raise ValueError("No prepared content for that round.")
        if not Path(row["target"].split(":", 1)[1]).is_file():
            raise ValueError("The project artifact is no longer available.")
        if fields_hash(fields) != row["after_hash"]:
            raise ValueError("The delivered text differs from the prepared text.")
        db.execute("UPDATE rounds SET delivered = 1 WHERE key = ?", (row["key"],))


def portable_edits(path):
    if not path.is_file() or not is_prose_file(path):
        return None
    text = path.read_text(encoding="utf-8")
    receipt = re.search(r"(?:^|\n)<!-- random-typo RT-(KO|JA|EN)-([A-FX]{2}) -->\s*\Z", text)
    if not receipt:
        return None
    body = visible_prose(text[:receipt.start()])
    edits = []
    for letter in set(receipt[2]) - {"X"}:
        original = PORTABLE_WORDS[receipt[1]][ord(letter) - ord("A")]
        typo = SPELLINGS[original]
        pattern = re.escape(typo)
        if receipt[1] == "EN":
            pattern = r"(?<![a-z])" + pattern + r"(?![a-z])"
        matches = list(re.finditer(pattern, body, re.IGNORECASE | re.ASCII))
        if len(matches) > 1:
            return None
        if matches:
            match = matches[0]
            start = match.start()
            edits.append(dict(start=start, original=original.capitalize() if match[0].istitle() else original,
                              typo=match[0], line=body.count("\n", 0, start) + 1,
                              column=start - body.rfind("\n", 0, start), part=min(2, 3 * start // len(body))))
    return sorted(edits, key=lambda edit: edit["start"])


def recall(db, item, action, msg, project="."):
    path = str((Path(project).expanduser() / Path(item).expanduser()).resolve())
    row = db.execute("SELECT * FROM rounds WHERE key = ?", ("id:" + item,)).fetchone()
    if row is None:
        row = db.execute("SELECT * FROM rounds WHERE target IN (?, ?, ?) ORDER BY rowid DESC LIMIT 1",
                         (path, "screen:" + path, "body:" + path)).fetchone()
    if row is None:
        edits = portable_edits(Path(path))
        if edits is None:
            raise ValueError(msg["missing"])
    else:
        if not row["delivered"]:
            raise ValueError(msg["pending"])
        edits = json.loads(row["edits"])
    if not edits:
        return msg["zero"]
    if action == "hint":
        if "field" in edits[0]:
            return msg["field_hint"].format(field=edits[0]["field"])
        return msg["hint"].format(part=msg["parts"][edits[0]["part"]])
    lines = []
    for edit in edits:
        place = msg["place"].format(**edit)
        if "field" in edit:
            place = f"{edit['field']} · {place}"
        lines.append(f"{place} · {edit['typo']} → {edit['original']}")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lang", choices=MESSAGES, default="en")
    parser.add_argument("--project", default=".", help="Root of the project containing the actual deliverable.")
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("plant", help="Draw once and edit the actual text in place.")
    start.add_argument("file")
    start.add_argument("--id", help="A project-qualified deliverable ID.")
    scope = start.add_mutually_exclusive_group()
    scope.add_argument("--span", action="append", default=[], help="Unique prose eligible for edits. Repeatable.")
    scope.add_argument("--all-prose", action="store_true", help="Consider visible prose throughout the file.")
    start.add_argument("--pair", action="append", nargs=2, default=[], metavar=("WORD", "MISSPELLING"))
    content = commands.add_parser("prepare", help="Process only selected screen copy or manuscript paragraphs from stdin.")
    content.add_argument("--kind", choices=("screen", "body"), required=True)
    content.add_argument("--artifact", required=True, help="Existing component, document or exported file inside the project.")
    content.add_argument("--id", required=True)
    content.add_argument("--pair", action="append", nargs=2, default=[], metavar=("WORD", "MISSPELLING"))
    commands.add_parser("confirm", help="Verify the actual delivered values from stdin.").add_argument("id")
    for action in ("hint", "reveal"):
        commands.add_parser(action).add_argument("item", help="Original file path or exact round ID.")
    args = parser.parse_args()
    msg = MESSAGES[args.lang]
    db = open_store()
    try:
        if args.command == "plant":
            plant(db, args)
            print(msg["ready"])
        elif args.command == "prepare":
            artifact = project_file(args.artifact, args.project)
            values = prepare(db, args.id, args.kind, artifact, read_fields(sys.stdin), args.pair)
            print(json.dumps(values, ensure_ascii=False))
        elif args.command == "confirm":
            confirm(db, args.id, read_fields(sys.stdin))
            print(msg["ready"])
        else:
            print(recall(db, args.item, args.command, msg, args.project))
    finally:
        db.close()


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, sqlite3.Error) as error:
        sys.exit(str(error))
