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
from sessions import (anchors, artifact, available, current, deliver, location, open_store, refresh,
                      request_stop, restored_values, save_draw, start_round, status, word_pattern)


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
        "parts": ("near the beginning", "near the middle", "near the end"),
        "areas": {"file": "{part}", "screen": "near “{field}”", "body": "{part} of “{field}”"},
        "hint_none": "0 typos remain.", "hint_one": "1 typo remains {area}.",
        "hint_both": "2 typos remain {area}.",
        "hint_split": "2 typos remain. Look for one {first} and one {second}.",
        "uncertain": "I can’t verify which occurrence belongs to this round.",
        "place": "Line {line}, column {column}",
        "off": "No review is running.", "armed": "Ready for the current or next deliverable.",
        "running": "This review is already running.", "waiting": "The round is waiting for its first deliverable.",
        "done": "You have fixed all the planted typos.",
        "stopped": "Review stopped.",
        "readback": "Read the current artifact before giving a hint.",
        "missing": "I have no saved answer key for that item here.",
        "pending": "This round has not been confirmed in the deliverable yet.",
    },
    "ko": {
        "ready": "검토할 준비가 됐어요.", "zero": "이번에는 오타를 하나도 심지 않았어요.",
        "parts": ("앞부분", "중간 부분", "뒷부분"),
        "areas": {"file": "{part}", "screen": "‘{field}’ 주변", "body": "‘{field}’ {part}"},
        "hint_none": "남은 오타는 0개예요.", "hint_one": "{area}에 오타가 1개 남았어요.",
        "hint_both": "{area}에 오타가 2개 남았어요.",
        "hint_split": "오타가 2개 남았어요. {first}에 1개, {second}에 1개 있어요.",
        "uncertain": "지금 작업물에서 어느 것이 이 회차에 심은 오타인지 확인하기 어려워요.",
        "place": "{line}행 {column}열",
        "off": "진행 중인 오타 검수가 없어요.", "armed": "오타 검수를 시작했어요.",
        "running": "이미 오타 검수 중이에요.", "waiting": "아직 검수할 작업물을 기다리고 있어요.",
        "done": "심었던 오타를 모두 고쳤어요.",
        "stopped": "오타 검수를 종료했어요.",
        "readback": "힌트를 주기 전에 현재 작업물의 문구를 확인하세요.",
        "missing": "여기에는 이 작업물의 정답 기록이 없어요.",
        "pending": "이 회차는 아직 작업물에 반영됐는지 확인되지 않았어요.",
    },
    "ja": {
        "ready": "見直しの準備ができました。", "zero": "今回は誤字を一つも入れていません。",
        "parts": ("冒頭", "中ほど", "終わりごろ"),
        "areas": {"file": "本文の{part}", "screen": "「{field}」の近く", "body": "「{field}」の{part}"},
        "hint_none": "残りの誤字は0か所です。", "hint_one": "{area}に誤字が1か所残っています。",
        "hint_both": "{area}に誤字が2か所残っています。",
        "hint_split": "誤字は残り2か所です。{first}と{second}に1か所ずつあります。",
        "uncertain": "現在の成果物では、どれがこの回に入れた誤字か特定できません。",
        "place": "{line}行{column}文字目",
        "off": "進行中の誤字チェックはありません。", "armed": "誤字チェックを開始しました。",
        "running": "誤字チェックはすでに進行中です。", "waiting": "チェックする成果物を待っています。",
        "done": "入れておいた誤字はすべて直っています。",
        "stopped": "誤字チェックを終了しました。",
        "readback": "ヒントを出す前に、現在の成果物の文言を確認してください。",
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
        # Give each planted spelling an unambiguous identity during later review.
        if word_pattern(typo).search(searchable):
            continue
        for match in word_pattern(word).finditer(searchable):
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
    groups = {}
    for field, site in sites:
        groups.setdefault((field, site[2].casefold()), []).append((field, site))
    count = secrets.randbelow(min(2, len(groups)) + 1)
    rng = secrets.SystemRandom()
    return [rng.choice(group) for group in rng.sample(list(groups.values()), count)]


def apply_sites(text, selected):
    if not selected:
        return text, []
    edits = []
    shift = 0
    initial = visible_prose(text)
    for start, original, typo in sorted(selected):
        offset = start + shift
        text = text[:offset] + typo + text[offset + len(original):]
        unique = len(word_pattern(original).findall(initial)) == 1
        edits.append(dict(start=start, original=original, typo=typo, offset=offset, unique_original=unique))
        shift += len(typo) - len(original)
    for edit in edits:
        offset = edit.pop("offset")
        edit.update(location(text, offset))
        edit.update(anchors(text, offset, offset + len(edit["typo"])))
    return text, edits


def digest(data):
    return hashlib.sha256(data).hexdigest()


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
    # Commit the draw before editing. Retries must use the same still-active session.
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = refresh(db, current(db, args.project))
        if row is None or row["state"] not in ("armed", "active"):
            return False
        target = project_file(args.file, args.project)
        if not is_prose_file(target):
            return False
        if row["state"] == "armed":
            data = target.read_bytes()
            text = data.decode("utf-8")
            sites = candidates(text, args.span, args.all_prose, args.pair)
            selected = draw_sites((None, site) for site in sites)
            output, edits = apply_sites(text, [site for _, site in selected])
            save_draw(db, row, args.id, str(target), digest(data), digest(output.encode("utf-8")), edits)
        elif row["target"] != str(target) or row["alias"] != args.id or row["delivered"]:
            return False
        session_id = row["id"]

    with db:
        db.execute("BEGIN IMMEDIATE")
        row = current(db, args.project)
        if row["id"] != session_id or row["state"] != "active" or row["delivered"]:
            return False
        if not available(row):
            raise ValueError("The project manuscript moved before delivery.")
        data = target.read_bytes()
        checksum = digest(data)
        if checksum != row["after_hash"]:
            if checksum != row["before_hash"]:
                raise ValueError("The manuscript changed before delivery. Preserve the edits and stop this round.")
            text = data.decode("utf-8")
            for edit in reversed(json.loads(row["edits"])):
                start = edit["start"]
                text = text[:start] + edit["typo"] + text[start + len(edit["original"]):]
            replace_file(target, text.encode("utf-8"), checksum)
        deliver(db, row)
        return True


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


def prepare(db, round_id, kind, file, fields, pairs, project):
    """Draw once across the visible values. Keys and source files are never edited."""
    output = fields.copy()
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = refresh(db, current(db, project))
        if row is None or row["state"] not in ("armed", "active"):
            return output
        target = kind + ":" + str(project_file(file, project))
        before = fields_hash(fields)
        if row["state"] == "active":
            if row["alias"] != round_id:
                return output
            if row["target"] != target:
                raise ValueError("This round ID belongs to another deliverable.")
            if row["delivered"] or before == row["after_hash"]:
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
        save_draw(db, row, round_id, target, before, fields_hash(output), edits)
    return output


def confirm(db, round_id, fields, project):
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = current(db, project)
        if (row is None or row["state"] not in ("active", "done") or row["alias"] != round_id
                or artifact(row)[0] == "file"):
            raise ValueError("No prepared content for that round.")
        if row["delivered"]:
            return
        if not available(row):
            raise ValueError("The project artifact is no longer available.")
        if fields_hash(fields) != row["after_hash"]:
            raise ValueError("The delivered text differs from the prepared text.")
        deliver(db, row)


def stop_round(db, project):
    request_stop(db, project)
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = current(db, project)
        if row is not None and row["state"] == "restoring":
            kind, path = artifact(row)
            if kind == "file" and available(row):
                target = project_file(path, project)
                data = target.read_bytes()
                text = data.decode("utf-8")
                restored = restored_values(row, {None: text})[None]
                if text != restored:
                    replace_file(target, restored.encode("utf-8"), digest(data))
    return status(db, project)


def restore(db, project, round_id, fields):
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = current(db, project)
        if row is None or row["alias"] != round_id or row["state"] not in ("restoring", "stopped"):
            raise ValueError("No matching request to restore this round.")
        if row["state"] == "stopped":
            return fields
        if artifact(row)[0] == "file":
            raise ValueError("Run random-typo stop to restore the manuscript in place.")
        return restored_values(row, fields)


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


def legacy_hint_edits(row, edits, fields, msg):
    """Older rounds saved offsets but no surrounding text to identify a moved slip."""
    if not edits:
        return []
    kind, path = artifact(row)
    if not path.is_file():
        raise ValueError(msg["readback"])
    if kind == "file":
        data = path.read_bytes()
        fields = {None: data.decode("utf-8")}
        checksum = digest(data)
    else:
        if fields is None or any(edit["field"] not in fields for edit in edits):
            raise ValueError(msg["readback"])
        checksum = fields_hash(fields)
    if checksum == row["after_hash"]:
        return edits
    if checksum == row["before_hash"]:
        return []

    occurrences = {}
    shifts = {}
    remaining = []
    for edit in sorted(edits, key=lambda e: e["start"]):
        field = edit.get("field")
        text = fields[field]
        key = field, edit["typo"].casefold()
        if key not in occurrences:
            matches = word_pattern(edit["typo"]).finditer(visible_prose(text))
            occurrences[key] = {match.start() for match in matches}
        shift = shifts.get(field, 0)
        offset = edit["start"] + shift
        if offset in occurrences[key]:
            occurrences[key].remove(offset)
            remaining.append(dict(edit, **location(text, offset)))
            shifts[field] = shift + len(edit["typo"]) - len(edit["original"])
    if any(occurrences.values()):
        raise ValueError(msg["uncertain"])
    return remaining


def legacy_edits(db, item, path, project, msg, action, fields):
    row = db.execute("""SELECT * FROM rounds WHERE key NOT LIKE 'session:%'
        AND (key = ? OR target IN (?, ?, ?)) ORDER BY (key = ?) DESC, rowid DESC LIMIT 1""",
        ("id:" + item, path, "screen:" + path, "body:" + path, "id:" + item)).fetchone()
    if row is not None and artifact(row)[1].resolve().is_relative_to(Path(project).expanduser().resolve()):
        if not row["delivered"]:
            raise ValueError(msg["pending"])
        edits = json.loads(row["edits"])
        if action == "hint":
            edits = legacy_hint_edits(row, edits, fields, msg)
        return artifact(row)[0], edits
    edits = portable_edits(Path(path))
    if edits is None:
        raise ValueError(msg["missing"])
    return "file", edits


def remaining_hint(kind, edits, msg):
    """Describe the locations of the round's zero, one or two verified slips."""
    if not edits:
        return msg["hint_none"]
    if any(edit.get("ambiguous") for edit in edits):
        raise ValueError(msg["uncertain"])
    ordered = sorted(edits, key=lambda edit: (edit.get("field", ""), edit["part"]))
    areas = [msg["areas"][kind].format(field=edit.get("field"), part=msg["parts"][edit["part"]])
             for edit in ordered]
    if len(areas) == 1:
        return msg["hint_one"].format(area=areas[0])
    if areas[0] == areas[1]:
        return msg["hint_both"].format(area=areas[0])
    return msg["hint_split"].format(first=areas[0], second=areas[1])


def recall(db, item, action, msg, project=".", fields=None):
    path = str((Path(project).expanduser() / Path(item).expanduser()).resolve()) if item else None
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = current(db, project)
        matches = row is not None and (item is None or item == row["alias"] or
                                       (row["target"] and path == str(artifact(row)[1])))
        if not matches:
            if item is None:
                return msg["off"]
            kind, edits = legacy_edits(db, item, path, project, msg, action, fields)
        else:
            if row["state"] == "armed":
                return msg["waiting"]
            if row["state"] == "stopped":
                return msg["hint_none"] if action == "hint" else msg["stopped"]
            if row["state"] == "restoring":
                raise ValueError(msg["readback"])
            if not row["delivered"]:
                raise ValueError(msg["pending"])
            if row["state"] == "active" and not available(row):
                raise ValueError(msg["readback"])
            row = refresh(db, row, fields)
            if row["state"] == "done":
                reason = msg["done"] if json.loads(row["edits"]) else msg["zero"]
                return f"{msg['hint_none']} {reason}" if action == "hint" else reason
            edits = json.loads(row["remaining"])
            kind, _ = artifact(row)
            if kind != "file" and not all(e["field"] in (fields or {}) for e in edits):
                raise ValueError(msg["readback"])
    if action == "hint":
        return remaining_hint(kind, edits, msg)
    if not edits:
        return msg["zero"]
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
    review = commands.add_parser("random-typo", help="Run a review command from the user's project chat.")
    controls = review.add_subparsers(required=True)
    controls.add_parser("start", help="Start one round in this project.").set_defaults(command="start")
    controls.add_parser("stop", help="Restore remaining planted typos and end the round.").set_defaults(command="stop")
    hint = controls.add_parser("hint", help="Count the remaining planted typos and describe their approximate locations.")
    hint.set_defaults(command="hint")
    commands.add_parser("status", help="Read the project's current session and reconcile a plain manuscript.")
    commands.add_parser("check", help="Reconcile current visible values from stdin.").add_argument("id")
    commands.add_parser("restore", help="Restore planted slips in observed values from stdin.").add_argument("id")
    manuscript = commands.add_parser("plant", help="Use the active round to edit the actual text in place.")
    manuscript.add_argument("file")
    manuscript.add_argument("--id", help="A project-qualified deliverable ID.")
    scope = manuscript.add_mutually_exclusive_group()
    scope.add_argument("--span", action="append", default=[], help="Unique prose eligible for edits. Repeatable.")
    scope.add_argument("--all-prose", action="store_true", help="Consider visible prose throughout the file.")
    manuscript.add_argument("--pair", action="append", nargs=2, default=[], metavar=("WORD", "MISSPELLING"))
    content = commands.add_parser("prepare", help="Process only selected screen copy or manuscript paragraphs from stdin.")
    content.add_argument("--kind", choices=("screen", "body"), required=True)
    content.add_argument("--artifact", required=True, help="Existing component, document or exported file inside the project.")
    content.add_argument("--id", required=True)
    content.add_argument("--pair", action="append", nargs=2, default=[], metavar=("WORD", "MISSPELLING"))
    commands.add_parser("confirm", help="Verify the actual delivered values from stdin.").add_argument("id")
    for command in (hint, commands.add_parser("reveal")):
        command.add_argument("item", nargs="?", help="Defaults to the current project review.")
        command.add_argument("--fields", action="store_true", help="Read freshly observed values from stdin.")
    args = parser.parse_args()
    msg = MESSAGES[args.lang]
    db = open_store()
    try:
        if args.command == "start":
            print(msg["armed"] if start_round(db, args.project) else msg["running"])
        elif args.command == "stop":
            result = stop_round(db, args.project)
            print(json.dumps(result, ensure_ascii=False) if result["state"] == "restoring" else msg["stopped"])
        elif args.command == "status":
            print(json.dumps(status(db, args.project), ensure_ascii=False))
        elif args.command == "check":
            print(json.dumps(status(db, args.project, args.id, read_fields(sys.stdin)), ensure_ascii=False))
        elif args.command == "restore":
            print(json.dumps(restore(db, args.project, args.id, read_fields(sys.stdin)), ensure_ascii=False))
        elif args.command == "plant":
            if plant(db, args):
                print(msg["ready"])
        elif args.command == "prepare":
            values = prepare(db, args.id, args.kind, args.artifact, read_fields(sys.stdin), args.pair, args.project)
            print(json.dumps(values, ensure_ascii=False))
        elif args.command == "confirm":
            confirm(db, args.id, read_fields(sys.stdin), args.project)
            print(msg["ready"])
        else:
            fields = read_fields(sys.stdin) if args.fields else None
            print(recall(db, args.item, args.command, msg, args.project, fields))
    finally:
        db.close()


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, sqlite3.Error) as error:
        sys.exit(str(error))
