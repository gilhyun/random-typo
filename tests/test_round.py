import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


RUNNER = Path(__file__).resolve().parents[1] / "skills" / "random-typo" / "scripts" / "round.py"
sys.path.insert(0, str(RUNNER.parent))
spec = importlib.util.spec_from_file_location("typo_round", RUNNER)
game = importlib.util.module_from_spec(spec)
spec.loader.exec_module(game)


class RoundTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.output = self.root / "work" / "notice.md"
        self.output.parent.mkdir()
        env = patch.dict(os.environ, XDG_STATE_HOME=str(self.root / "state"))
        env.start()
        self.addCleanup(env.stop)
        self.db = game.open_store()
        self.addCleanup(self.db.close)

    def args(self, *, spans=(), pairs=(), round_id=None):
        return argparse.Namespace(file=str(self.output), project=str(self.root), id=round_id, all_prose=not spans,
                                  span=spans, pair=pairs)

    def start(self):
        return game.start_round(self.db, self.root)

    def answer(self, action, lang="en", item=None, fields=None):
        return game.recall(self.db, item, action, game.MESSAGES[lang], self.root, fields)

    def prepare(self, round_id, kind, path, fields):
        return game.prepare(self.db, round_id, kind, path, fields, [], self.root)

    def confirm(self, round_id, fields):
        game.confirm(self.db, round_id, fields, self.root)

    def test_zero_is_recorded_and_never_rerolled(self):
        self.start()
        original = b"Please review the document.\r\n"
        self.output.write_bytes(original)
        before = self.output.stat().st_mtime_ns
        with patch.object(game.secrets, "randbelow", return_value=0) as draw:
            game.plant(self.db, self.args())
            game.plant(self.db, self.args())
        draw.assert_called_once_with(3)
        self.assertEqual(self.output.stat().st_mtime_ns, before)
        self.assertEqual(self.output.read_bytes(), original)
        for lang, messages in game.MESSAGES.items():
            self.assertEqual(self.answer("hint", lang), f"{messages['hint_none']} {messages['zero']}")
            self.assertEqual(self.answer("reveal", lang), messages["zero"])
            with self.assertRaises(ValueError) as error:
                self.answer("reveal", lang, "absent-round")
            self.assertEqual(str(error.exception), messages["missing"])

    def test_two_in_real_text_protected_ranges_and_locations(self):
        self.start()
        original = "\ufeff자료를 확인해요.\r\n\r\n`review` 12:30 https://example.org/review\r\n"
        self.output.write_bytes(original.encode())
        self.output.chmod(0o640)
        with patch.object(game.secrets, "randbelow", return_value=2):
            game.plant(self.db, self.args(spans=["자료를 확인해요."]))
        self.assertEqual(self.output.read_bytes(), original.replace("자료를 확인", "자룔를 확닌").encode())
        if os.name == "posix":
            self.assertEqual(self.output.stat().st_mode & 0o777, 0o640)
        self.assertEqual(self.answer("reveal", "ko").splitlines(),
                         ["1행 1열 · 자룔 → 자료", "1행 5열 · 확닌 → 확인"])
        self.assertEqual(self.answer("hint", "ko"), "앞부분에 오타가 2개 남았어요.")
        self.assertEqual(list(self.output.parent.iterdir()), [self.output])
        self.output.write_text("The reader made a different edit.", encoding="utf-8")
        game.plant(self.db, self.args())
        self.assertEqual(self.answer("reveal", "ko"), game.MESSAGES["ko"]["done"])
        self.assertEqual(self.output.read_text(encoding="utf-8"), "The reader made a different edit.")

    def test_new_round_needs_a_fresh_start_and_missing_source_is_unverified(self):
        self.start()
        self.output.write_bytes("Review.\rふりかえり。".encode())
        with patch.object(game.secrets, "randbelow", return_value=2):
            game.plant(self.db, self.args(pairs=[("ふりかえり", "ふりかりえ")], round_id="manuscript-one"))
        self.assertEqual(self.output.read_bytes(), "Reveiw.\rふりかりえ。".encode())
        self.assertIn("2行1文字目 · ふりかりえ → ふりかえり", self.answer("reveal", "ja"))
        self.output.write_text("Please read along.", encoding="utf-8")
        self.assertTrue(self.start())
        with patch.object(game.secrets, "randbelow", return_value=1) as draw:
            game.plant(self.db, self.args(round_id="manuscript-two"))
        draw.assert_called_once_with(2)
        self.assertIn("Plaese → Please", self.answer("reveal"))
        self.output.unlink()
        with self.assertRaisesRegex(ValueError, "current artifact"):
            self.answer("hint", item="manuscript-two")

    def test_manuscript_hint_tracks_current_count_and_areas_after_manual_edits(self):
        self.start()
        self.output.write_text("Review.\n" + "Quiet. " * 12 + "\nSearch.")
        with patch.object(game.secrets, "randbelow", return_value=2):
            game.plant(self.db, self.args())
        seeded = self.output.read_text()
        self.assertEqual(self.answer("hint", "ko"), "오타가 2개 남았어요. 앞부분에 1개, 뒷부분에 1개 있어요.")
        self.assertEqual(self.answer("hint", "ja"), "誤字は残り2か所です。本文の冒頭と本文の終わりごろに1か所ずつあります。")
        self.assertEqual(self.answer("hint"), "2 typos remain. Look for one near the beginning and one near the end.")
        self.assertEqual(self.output.read_text(), seeded)

        revised = seeded.replace("Reveiw", "Review") + "\n" + "Quiet. " * 14
        self.output.write_text(revised)
        self.assertEqual(self.answer("hint", "ko"), "중간 부분에 오타가 1개 남았어요.")
        self.assertEqual(self.answer("hint", "ja"), "本文の中ほどに誤字が1か所残っています。")
        self.assertEqual(self.answer("hint"), "1 typo remains near the middle.")
        self.output.write_text(revised.replace("Serach", "Search"))
        for lang, messages in game.MESSAGES.items():
            self.assertEqual(self.answer("hint", lang), f"{messages['hint_none']} {messages['done']}")
        self.assertEqual(game.status(self.db, self.root), {"state": "done"})

    def test_two_screen_typos_in_the_same_field_are_grouped(self):
        self.start()
        self.output.touch()
        clean = {"Toolbar": "Save and search."}
        with patch.object(game.secrets, "randbelow", return_value=2):
            seeded = self.prepare("toolbar", "screen", self.output, clean)
        self.confirm("toolbar", seeded)
        self.assertEqual(self.answer("hint", fields=seeded), "2 typos remain near “Toolbar”.")
        self.assertEqual(self.answer("hint", "ko", fields=seeded), "‘Toolbar’ 주변에 오타가 2개 남았어요.")
        self.assertEqual(self.answer("hint", "ja", fields=seeded), "「Toolbar」の近くに誤字が2か所残っています。")

    def test_formatted_manuscript_hints_locate_both_slips_within_one_section(self):
        self.start()
        self.output.touch()
        clean = {"서론": "Review. " + "Quiet. " * 12 + "Search."}
        with patch.object(game.secrets, "randbelow", return_value=2):
            seeded = self.prepare("paper", "body", self.output, clean)
        self.confirm("paper", seeded)
        self.assertEqual(self.answer("hint", "ko", fields=seeded),
                         "오타가 2개 남았어요. ‘서론’ 앞부분에 1개, ‘서론’ 뒷부분에 1개 있어요.")

    def test_hint_withholds_an_unverified_count_for_an_ambiguous_passage(self):
        self.start()
        self.output.write_text("a" * 48 + " review " + "b" * 48)
        with patch.object(game.secrets, "randbelow", return_value=1):
            game.plant(self.db, self.args())
        seeded_text = self.output.read_text()
        self.output.write_text(seeded_text + "\n" + seeded_text)
        with self.assertRaisesRegex(ValueError, "verify which occurrence"):
            self.answer("hint")
        self.output.write_text(seeded_text)
        self.assertEqual(self.answer("hint"), "1 typo remains near the middle.")

    def test_older_round_hints_verify_live_spellings_and_partial_fixes(self):
        original = "確認　資料"
        seeded = "確確認　資資料"
        edits = [dict(start=0, original="確認", typo="確確認", line=1, column=1, part=0),
                 dict(start=3, original="資料", typo="資資料", line=1, column=5, part=1)]
        self.output.write_text(seeded)
        with self.db:
            self.db.execute("INSERT INTO rounds VALUES (?,?,?,?,?,1)",
                            ("id:older", str(self.output), game.digest(original.encode()),
                             game.digest(seeded.encode()), json.dumps(edits)))
        self.assertIn("2 typos remain", self.answer("hint", item="older"))
        self.output.write_text("確認　資資料")
        self.assertEqual(self.answer("hint", item="older"), "1 typo remains near the middle.")
        self.output.write_text("別の段落に資資料")
        with self.assertRaisesRegex(ValueError, "verify which occurrence"):
            self.answer("hint", item="older")
        self.output.write_text(original)
        self.assertEqual(self.answer("hint", item="older"), "0 typos remain.")

    def test_older_screen_hints_need_current_values_for_all_recorded_fields(self):
        self.output.touch()
        clean = {"Header": "Search", "Footer": "Save"}
        seeded = {"Header": "Serach", "Footer": "Svae"}
        edits = [dict(start=0, line=1, column=1, part=0, field=field,
                      original=clean[field], typo=seeded[field]) for field in clean]
        with self.db:
            self.db.execute("INSERT INTO rounds VALUES (?,?,?,?,?,1)",
                            ("id:old-ui", "screen:" + str(self.output), game.fields_hash(clean),
                             game.fields_hash(seeded), json.dumps(edits)))
        with self.assertRaisesRegex(ValueError, "current artifact"):
            self.answer("hint", item="old-ui", fields={"Footer": seeded["Footer"]})
        revised = {"Header": "Find a topic", "Footer": "Svae it"}
        self.assertEqual(self.answer("hint", item="old-ui", fields=revised), "1 typo remains near “Footer”.")

    def test_length_change_reported_at_delivered_column(self):
        self.start()
        self.output.write_text("確認 資料", encoding="utf-8")
        with patch.object(game.secrets, "randbelow", return_value=2):
            game.plant(self.db, self.args())
        self.assertEqual(self.output.read_text(encoding="utf-8"), "確確認 資資料")
        self.assertIn("1行5文字目 · 資資料 → 資料", self.answer("reveal", "ja"))

    def test_interrupted_draw_recovers_without_a_second_draw(self):
        for already_written in (False, True):
            with self.subTest(already_written=already_written):
                game.stop_round(self.db, self.root)
                self.start()
                self.output.write_text("Review.", encoding="utf-8")
                args = self.args(round_id="interrupted-" + str(already_written))
                replace = game.replace_file

                def interrupt(*values):
                    if already_written:
                        replace(*values)
                    raise OSError("interrupted")

                with patch.object(game.secrets, "randbelow", return_value=1) as draw:
                    with patch.object(game, "replace_file", side_effect=interrupt), self.assertRaises(OSError):
                        game.plant(self.db, args)
                    with self.assertRaises(ValueError):
                        self.answer("reveal", item=args.id)
                    game.plant(self.db, args)
                draw.assert_called_once()
                self.assertEqual(self.output.read_text(encoding="utf-8"), "Reveiw.")
                self.assertIn("Reveiw → Review", self.answer("reveal", item=args.id))

    def test_concurrent_requests_share_one_draw(self):
        self.start()
        self.output.write_text("Please review the document.", encoding="utf-8")

        def start(_):
            with closing(game.open_store()) as db:
                game.plant(db, self.args())

        with patch.object(game.secrets, "randbelow", return_value=2) as draw:
            with ThreadPoolExecutor(max_workers=6) as pool:
                list(pool.map(start, range(6)))
        draw.assert_called_once_with(3)
        self.assertEqual(len(self.answer("reveal").splitlines()), 2)

    def test_candidate_validation_and_limited_pool(self):
        for word, typo in game.SPELLINGS.items():
            self.assertTrue(game.is_spelling_slip(word, typo), (word, typo))
        self.assertEqual(game.candidates("preview 2048", [], True, []), [])
        self.assertEqual(game.candidates("Please review.", [], False, []), [])
        for text, spans, pairs in [
            ("review / review", ["review"], []),
            ("review", ["elsewhere"], []),
            ("review", [], [("2048", "2049")]),
            ("review", [], [("review", "rewrite")]),
        ]:
            with self.assertRaises(ValueError):
                game.candidates(text, spans, False, pairs)

    def test_sources_and_comment_only_deliverables_are_untouched(self):
        self.start()
        for name in ("app.py", "main.swift", "app.tsx", "data.json", "README.mdx", "Makefile", "page.html"):
            with self.subTest(name=name):
                path = self.output.with_name(name)
                original = b'// review the document\nconst message = "Please review.";\n'
                path.write_bytes(original)
                before = path.stat().st_mtime_ns
                args = self.args()
                args.file = str(path)
                with patch.object(game, "replace_file", side_effect=AssertionError("source rewrite")):
                    game.plant(self.db, args)
                self.assertEqual(path.read_bytes(), original)
                self.assertEqual(path.stat().st_mtime_ns, before)
                self.assertEqual(game.status(self.db, self.root)["state"], "armed")
        comment = "<!-- Please review. -->\n// 資料 確認\n# 자료를 확인\n"
        self.output.write_text(comment, encoding="utf-8")
        with patch.object(game.secrets, "randbelow", side_effect=lambda n: n - 1):
            game.plant(self.db, self.args())
        self.assertEqual(self.output.read_text(encoding="utf-8"), comment)
        self.assertEqual(self.answer("reveal", "ko"), game.MESSAGES["ko"]["zero"])

    def test_only_visible_body_is_eligible_in_mixed_markdown(self):
        self.start()
        content = ("---\ntitle: review\n---\n"
                   "Keep `review` and ``a `review` example`` here.\n"
                   "~~~python\n# 자료를 확인\nprint('review')\n~~~\n"
                   "- ````swift\n  // summary\n  ```\n  let document = 1\n  ````\n"
                   "    review // summary\n"
                   "<!-- review\n資料 -->\n/* review\n확인 */\n"
                   "Words. // review\n# review\n-- review\n"
                   "> document\n[//]: # (review)\n"
                   "<pre>review</pre> <code>summary</code>\n"
                   "<script>\nmessage\n</script>\n"
                   "[read](https://example.org/review)\n"
                   "const message = 'review';\n"
                   "Real content. Please review.\n")
        path = self.output
        path.write_text(content, encoding="utf-8")
        self.assertEqual([word for _, word, _ in game.candidates(content, [], True, [])], ["Please", "review"])
        with patch.object(game.secrets, "randbelow", side_effect=lambda n: n - 1):
            game.plant(self.db, self.args())
        self.assertEqual(path.read_text(encoding="utf-8"),
                         content.replace("Real content. Please review.", "Real content. Plaese reveiw."))

    def test_explicit_spans_cannot_override_protection(self):
        for text in ["`Review`", "<!-- Review -->", "```\nReview\n```",
                     "/* Review */", "/* one /* two */ Review */", '"""Review"""',
                     "```\n- ```\n    ```\n> ```\nReview\n```", "    Review", "// Review", "# Review"]:
            with self.subTest(text=text):
                self.assertEqual(game.candidates(text, ["Review"], False, [("Review", "Reveiw")]), [])

    def test_screen_copy_is_bound_to_a_project_artifact_and_confirmed(self):
        self.start()
        template = ('<!-- Search -->\n<button data-testid="search">{}</button>'
                    '<p id="status">{}</p><span hidden>Save</span>'
                    '<script>const key = "Search"; // Save\n</script>')
        page = self.output.with_name("home.html")
        original = {"Toolbar / action": "Search", "Saved state": "Save"}
        page.write_text(template.format(*original.values()), encoding="utf-8")
        with patch.object(game.secrets, "randbelow", side_effect=lambda n: n - 1) as draw:
            expected = self.prepare("home", "screen", page, original)
            self.assertEqual(expected, {"Toolbar / action": "Serach", "Saved state": "Svae"})
            self.assertEqual(self.prepare("home", "screen", page, original), expected)
            draw.assert_called_once_with(3)
        with self.assertRaises(ValueError):
            self.answer("reveal", item=str(page))
        with self.assertRaises(ValueError):
            self.confirm("home", original)
        page.write_text(template.format(*expected.values()), encoding="utf-8")
        html = page.read_text(encoding="utf-8")
        actual = {"Toolbar / action": html.split('<button data-testid="search">')[1].split('</button>')[0],
                  "Saved state": html.split('<p id="status">')[1].split('</p>')[0]}
        self.confirm("home", actual)
        self.confirm("home", actual)
        self.assertIn("Saved state", self.answer("reveal", item=str(page), fields=actual))
        self.assertNotIn(" → ", self.answer("hint", item="home", fields=actual))
        self.assertEqual(html.replace("Serach", "Search").replace("Svae", "Save"),
                         template.format(*original.values()))
        other = self.output.with_name("other.html")
        other.touch()
        with self.assertRaises(ValueError):
            self.prepare("home", "screen", other, original)

    def test_manuscript_only_changes_body_words(self):
        self.start()
        paragraph = "The review covers $review$ and [@review] in this document."
        draft = "# Review\n\n" + paragraph + "\n\n## References\nReview, 2025.\n"
        self.output.write_text(draft, encoding="utf-8")
        with patch.object(game.secrets, "randbelow", side_effect=lambda n: n - 1):
            game.plant(self.db, self.args(spans=[paragraph]))
        self.assertEqual(self.output.read_text(encoding="utf-8"), draft.replace(
            paragraph, "The reveiw covers $review$ and [@review] in this documetn."))

    def test_content_only_and_project_boundary(self):
        self.start()
        protected = {"English UI": "{review}", "Spanish UI": "`document`"}
        self.output.write_text("Existing document.", encoding="utf-8")
        with patch.object(game.secrets, "randbelow", side_effect=lambda n: n - 1):
            self.assertEqual(self.prepare("empty", "body", self.output, protected), protected)
        self.confirm("empty", protected)
        self.assertEqual(self.answer("hint", item="empty"), "0 typos remain. I planted zero typos in this round.")
        for value in ('["Search"]', '{"": "Search"}', '{"slot": "Save", "slot": "Search"}',
                      '{"logic": {"code": "Search"}}'):
            with self.assertRaises(ValueError):
                game.read_fields(io.StringIO(value))
        outside = self.root / "outside.txt"
        outside.touch()
        link = self.output.with_name("linked.txt")
        link.symlink_to(outside)
        for f in (outside, link, self.output.parent):
            with self.assertRaises(ValueError):
                game.project_file(f, self.output.parent)

    def test_each_published_guide_has_one_recoverable_spelling_slip(self):
        repo = RUNNER.parents[3]
        for lang, name in (("ko", "README.md"), ("ja", "README.ja.md"), ("en", "README.en.md")):
            path = repo / name
            edits = game.portable_edits(path)
            self.assertEqual(len(edits), 1)
            document = path.read_text(encoding="utf-8")
            start = edits[0]["start"]
            self.assertEqual(document[start:start + len(edits[0]["typo"])], edits[0]["typo"])
            self.assertIn("npx skills add gilhyun/random-typo\n", document)
            self.assertEqual(re.findall(r"^- `([^`]+)`", document, re.MULTILINE),
                             ["random-typo start", "random-typo stop", "random-typo hint"])
            self.assertNotIn("SKILL.md", document)
            self.assertNotIn(".zip", document)
            self.assertIn(edits[0]["typo"], self.answer("reveal", lang, str(path)))
            hint = self.answer("hint", lang, str(path))
            self.assertIn("1", hint)
            self.assertNotIn(edits[0]["typo"], hint)

    def test_install_and_old_answer_keys_cannot_arm_the_project(self):
        self.output.write_text("Please review.")
        legacy = [dict(start=7, line=1, column=8, part=1, original="review", typo="reveiw")]
        with self.db:
            self.db.execute("INSERT INTO rounds VALUES (?,?,?,?,?,1)",
                            ("id:old", str(self.output), "", "", json.dumps(legacy)))
        self.assertIn("reveiw → review", self.answer("reveal", item="old"))
        self.assertEqual(self.answer("hint", item="old"), "0 typos remain.")
        values = {"Body": "Please review."}
        with patch.object(game, "draw_sites", side_effect=AssertionError("unrequested draw")):
            game.plant(self.db, self.args())
            self.assertEqual(self.prepare("new", "body", self.output, values), values)
            self.assertEqual(self.answer("hint"), game.MESSAGES["en"]["off"])
            game.stop_round(self.db, self.root)
        self.assertEqual(game.status(self.db, self.root), {"state": "off"})
        self.assertEqual(self.output.read_text(), "Please review.")

    def test_one_draw_per_start_and_manual_fixes_end_the_round(self):
        self.output.write_text("Please review.")
        self.assertTrue(self.start())
        self.assertFalse(self.start())
        with patch.object(game.secrets, "randbelow", return_value=2) as draw:
            game.plant(self.db, self.args(round_id="draft"))
            other = self.output.with_name("other.txt")
            other.write_text("Please review.")
            args = self.args(round_id="another")
            args.file = str(other)
            self.assertFalse(game.plant(self.db, args))
            self.assertEqual(other.read_text(), "Please review.")
            self.assertFalse(self.start())
            self.output.write_text("A new line.\nPlease reveiw.")
            self.assertEqual(self.answer("reveal"), "Line 2, column 8 · reveiw → review")
            self.output.write_text("A new line.\nPlease review.")
            self.assertEqual(game.status(self.db, self.root), {"state": "done"})
            self.assertFalse(game.plant(self.db, self.args(round_id="draft")))
            self.assertFalse(game.plant(self.db, args))
            self.assertEqual(self.answer("hint"), "0 typos remain. You have fixed all the planted typos.")
            draw.assert_called_once_with(3)
        self.assertTrue(self.start())
        with patch.object(game.secrets, "randbelow", return_value=1):
            game.plant(self.db, self.args(round_id="draft"))
        self.assertEqual(game.status(self.db, self.root)["state"], "active")

    def test_stop_restores_only_remaining_planted_spelling(self):
        protected = "`review` <!-- reveiw -->\r\n"
        original = "\ufeffPlease review.\r\n" + protected
        self.output.write_bytes(original.encode())
        self.output.chmod(0o640)
        self.start()
        with patch.object(game.secrets, "randbelow", return_value=2):
            game.plant(self.db, self.args())
        edited = "Please reveiw carefully.\r\n" + protected + "My own mesage stays here.\r\n"
        self.output.write_bytes(edited.encode())
        self.assertEqual(game.stop_round(self.db, self.root), {"state": "stopped"})
        self.assertEqual(self.output.read_bytes(), edited.replace("Please reveiw", "Please review").encode())
        self.assertEqual(self.output.stat().st_mode & 0o777, 0o640)
        before = self.output.stat().st_mtime_ns
        game.stop_round(self.db, self.root)
        self.assertFalse(game.plant(self.db, self.args()))
        self.assertEqual(self.output.stat().st_mtime_ns, before)

    def test_preexisting_and_new_unrelated_misspellings_are_preserved(self):
        self.assertEqual(game.candidates("We reveiw and review.", [], True, []), [])
        text = "Our editor will review the text today."
        self.output.write_text(text)
        self.start()
        with patch.object(game.secrets, "randbelow", return_value=1):
            game.plant(self.db, self.args())
        revised = text + "\nAn unrelated reveiw appeared here."
        self.output.write_text(revised)
        game.stop_round(self.db, self.root)
        self.assertEqual(self.output.read_text(), revised)

    def test_rendered_and_formatted_rounds_restore_only_live_passages(self):
        for kind in ("screen", "body"):
            with self.subTest(kind=kind):
                self.output.touch()
                self.start()
                base = {"First": "Review", "Second": "Search"}
                with patch.object(game.secrets, "randbelow", return_value=2):
                    seeded = self.prepare("same", kind, self.output, base)
                self.confirm("same", seeded)
                self.assertEqual(self.prepare("same", kind, self.output, base), base)
                with self.assertRaisesRegex(ValueError, "current artifact"):
                    self.answer("hint")
                with self.assertRaisesRegex(ValueError, "current artifact"):
                    self.answer("hint", fields={"First": seeded["First"]})
                first, second = ("near “First”", "near “Second”") if kind == "screen" else (
                    "near the beginning of “First”", "near the beginning of “Second”")
                self.assertEqual(self.answer("hint", fields=seeded),
                                 f"2 typos remain. Look for one {first} and one {second}.")
                revised = {"First": "Editor has reviewed this", "Second": "Serach again"}
                self.assertEqual(self.answer("hint", fields=revised), f"1 typo remains {second}.")
                progress = game.stop_round(self.db, self.root)
                self.assertEqual(progress["state"], "restoring")
                self.assertEqual(progress["fields"], ["Second"])
                self.assertFalse(self.start())
                self.assertEqual(self.prepare("different", kind, self.output, base), base)
                restored = game.restore(self.db, self.root, "same", revised)
                self.assertEqual(restored, {"First": revised["First"], "Second": "Search again"})
                self.assertEqual(game.status(self.db, self.root, "same", {})["state"], "restoring")
                self.assertEqual(game.status(self.db, self.root, "same", revised)["state"], "restoring")
                self.assertEqual(game.status(self.db, self.root, "same", restored), {"state": "stopped"})
                self.assertEqual(self.answer("hint"), "0 typos remain.")
                self.assertEqual(game.restore(self.db, self.root, "same", restored), restored)

    def test_rendered_manual_fixes_close_without_stop_or_replanting(self):
        self.output.touch()
        self.start()
        base = {"Title": "Search", "Action": "Save"}
        with patch.object(game.secrets, "randbelow", return_value=2) as draw:
            seeded = self.prepare("page", "screen", self.output, base)
            self.confirm("page", seeded)
            pending = game.status(self.db, self.root, "page", {"Title": "Find"})
            self.assertEqual(pending["fields"], ["Action"])
            self.assertEqual(game.status(self.db, self.root, "page", {"Action": ""}), {"state": "done"})
            self.assertEqual(self.prepare("page", "screen", self.output, base), base)
            draw.assert_called_once()

    def test_project_isolation_and_stop_before_or_during_delivery(self):
        other_project = self.root / "other"
        other_project.mkdir()
        self.output.write_text("Please review.")
        self.start()
        self.assertEqual(game.status(self.db, other_project), {"state": "off"})
        self.assertEqual(game.stop_round(self.db, self.root), {"state": "stopped"})
        self.assertFalse(game.plant(self.db, self.args()))
        self.start()
        base = {"Label": "Search"}
        with patch.object(game.secrets, "randbelow", return_value=1):
            plan = self.prepare("page", "screen", self.output, base)
        self.assertEqual(game.stop_round(self.db, self.root)["state"], "restoring")
        with self.assertRaises(ValueError):
            self.confirm("page", plan)
        self.assertEqual(game.restore(self.db, self.root, "page", plan), base)
        self.assertEqual(game.status(self.db, self.root, "page", base), {"state": "stopped"})
        self.assertEqual(self.prepare("page", "screen", self.output, base), base)

    def test_stop_recovers_an_interrupted_write_and_preserves_user_edits(self):
        self.output.write_text("Please review.")
        self.start()
        replace = game.replace_file

        def interrupt_after_write(*args):
            replace(*args)
            raise OSError("interrupted")

        with patch.object(game.secrets, "randbelow", return_value=2):
            with patch.object(game, "replace_file", side_effect=interrupt_after_write), self.assertRaises(OSError):
                game.plant(self.db, self.args())
        self.output.write_text("Please reveiw the final version.")
        self.assertEqual(game.stop_round(self.db, self.root), {"state": "stopped"})
        self.assertEqual(self.output.read_text(), "Please review the final version.")
        self.assertFalse(game.plant(self.db, self.args()))

    def test_replaced_artifact_cannot_redirect_restoration(self):
        self.output.write_text("Review.")
        self.start()
        with patch.object(game.secrets, "randbelow", return_value=1):
            game.plant(self.db, self.args())
        other = self.output.with_name("another.txt")
        other.write_text("Reveiw.")
        self.output.unlink()
        self.output.symlink_to(other)
        self.assertEqual(game.stop_round(self.db, self.root)["state"], "restoring")
        self.assertEqual(other.read_text(), "Reveiw.")
        self.assertTrue(self.output.is_symlink())

    def test_review_controls_require_the_skill_name(self):
        base = [sys.executable, str(RUNNER), "--project", str(self.root)]
        for words in (["start"], ["스타트"], ["スタート"], ["random-type", "start"],
                      ["random-typo", "스타트"], ["random-typo", "start", "server"]):
            with self.subTest(words=words):
                result = subprocess.run(base + words, capture_output=True)
                self.assertEqual(result.returncode, 2)
        self.assertEqual(game.status(self.db, self.root), {"state": "off"})
        self.start()
        for word in ("stop", "종료", "終了", "hint", "힌트", "ヒント"):
            with self.subTest(word=word):
                result = subprocess.run(base + [word], capture_output=True)
                self.assertEqual(result.returncode, 2)
        self.assertEqual(game.status(self.db, self.root), {"state": "armed"})

    def test_installed_cli_in_all_three_languages(self):
        for lang, draft in [("ko", "안내를 확인해요."), ("ja", "資料を確認します。"),
                            ("en", "Please review the document.")]:
            with self.subTest(lang=lang):
                self.output.write_text(draft, encoding="utf-8")
                base = [sys.executable, str(RUNNER), "--project", str(self.root), "--lang", lang]
                review = base + ["random-typo"]
                subprocess.run(base + ["plant", str(self.output), "--all-prose"], check=True)
                self.assertEqual(self.output.read_text(encoding="utf-8"), draft)
                started = subprocess.check_output(review + ["start"], text=True).strip()
                self.assertEqual(started, game.MESSAGES[lang]["armed"])
                ready = subprocess.check_output(base + ["plant", str(self.output), "--all-prose",
                                                        "--id", lang], text=True).strip()
                self.assertEqual(ready, game.MESSAGES[lang]["ready"])
                answer = subprocess.check_output(base + ["reveal", lang], text=True).strip()
                final = self.output.read_text(encoding="utf-8")
                hint = subprocess.check_output(review + ["hint"], text=True).strip()
                if final == draft:
                    self.assertEqual(answer, game.MESSAGES[lang]["zero"])
                    self.assertIn("0", hint)
                else:
                    lines = answer.splitlines()
                    self.assertIn(len(lines), (1, 2))
                    self.assertIn(str(len(lines)), hint)
                    for line in lines:
                        wrong, right = line.split(" · ")[1].split(" → ")
                        self.assertIn(wrong, final)
                        self.assertIn(right, draft)
                        self.assertNotIn(wrong, hint)
                stopped = subprocess.check_output(review + ["stop"], text=True).strip()
                self.assertEqual(stopped, game.MESSAGES[lang]["stopped"])
                self.assertEqual(self.output.read_text(encoding="utf-8"), draft)


if __name__ == "__main__":
    unittest.main()
