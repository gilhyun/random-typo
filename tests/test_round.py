import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import importlib.util
import io
import os
from pathlib import Path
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

    def answer(self, action, lang="en", item=None):
        return game.recall(self.db, item or str(self.output), action, game.MESSAGES[lang])

    def test_zero_is_recorded_and_never_rerolled(self):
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
            for action in ("hint", "reveal"):
                self.assertEqual(self.answer(action, lang), messages["zero"])
            with self.assertRaises(ValueError) as error:
                self.answer("reveal", lang, "absent-round")
            self.assertEqual(str(error.exception), messages["missing"])

    def test_two_in_real_text_protected_ranges_and_locations(self):
        original = "\ufeff자료를 확인해요.\r\n\r\n`review` 12:30 https://example.org/review\r\n"
        self.output.write_bytes(original.encode())
        self.output.chmod(0o640)
        with patch.object(game.secrets, "randbelow", return_value=2):
            game.plant(self.db, self.args(spans=["자료를 확인해요."]))
        self.assertEqual(self.output.read_bytes(), original.replace("자료를 확인", "자룔를 확닌").encode())
        if os.name == "posix":
            self.assertEqual(self.output.stat().st_mode & 0o777, 0o640)
        self.assertEqual(self.answer("reveal", "ko").splitlines(),
                         ["전달 당시 1행 1열 · 자룔 → 자료", "전달 당시 1행 5열 · 확닌 → 확인"])
        self.assertNotIn("확닌", self.answer("hint", "ko"))
        self.assertEqual(list(self.output.parent.iterdir()), [self.output])
        self.output.write_text("The reader made a different edit.", encoding="utf-8")
        game.plant(self.db, self.args())
        self.assertIn("확닌 → 확인", self.answer("reveal", "ko"))
        self.assertEqual(self.output.read_text(encoding="utf-8"), "The reader made a different edit.")

    def test_named_manuscripts_recall_the_original_after_source_disappears(self):
        self.output.write_bytes("Review.\rふりかえり。".encode())
        with patch.object(game.secrets, "randbelow", return_value=2):
            game.plant(self.db, self.args(pairs=[("ふりかえり", "ふりかりえ")], round_id="manuscript-one"))
        self.assertEqual(self.output.read_bytes(), "Reveiw.\rふりかりえ。".encode())
        self.assertIn("2行1文字目 · ふりかりえ → ふりかえり", self.answer("reveal", "ja"))
        self.output.write_text("Please read along.", encoding="utf-8")
        with patch.object(game.secrets, "randbelow", return_value=1) as draw:
            game.plant(self.db, self.args(round_id="manuscript-two"))
        draw.assert_called_once_with(2)
        self.assertIn("Plaese → Please", self.answer("reveal"))
        self.output.unlink()
        self.assertIn("Reveiw → Review", self.answer("reveal", item="manuscript-one"))

    def test_length_change_reported_at_delivered_column(self):
        self.output.write_text("確認 資料", encoding="utf-8")
        with patch.object(game.secrets, "randbelow", return_value=2):
            game.plant(self.db, self.args())
        self.assertEqual(self.output.read_text(encoding="utf-8"), "確確認 資資料")
        self.assertIn("1行5文字目 · 資資料 → 資料", self.answer("reveal", "ja"))

    def test_interrupted_draw_recovers_without_a_second_draw(self):
        for already_written in (False, True):
            with self.subTest(already_written=already_written):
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
                self.assertEqual(self.answer("reveal", item=str(path)), game.MESSAGES["en"]["zero"])
        comment = "<!-- Please review. -->\n// 資料 確認\n# 자료를 확인\n"
        self.output.write_text(comment, encoding="utf-8")
        with patch.object(game.secrets, "randbelow", side_effect=lambda n: n - 1):
            game.plant(self.db, self.args())
        self.assertEqual(self.output.read_text(encoding="utf-8"), comment)
        self.assertEqual(self.answer("reveal", "ko"), game.MESSAGES["ko"]["zero"])

    def test_only_visible_body_is_eligible_in_mixed_markdown(self):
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
        template = ('<!-- Search -->\n<button data-testid="search">{}</button>'
                    '<p id="status">{}</p><span hidden>Save</span>'
                    '<script>const key = "Search"; // Save\n</script>')
        page = self.output.with_name("home.html")
        original = {"Toolbar / action": "Search", "Saved state": "Save"}
        page.write_text(template.format(*original.values()), encoding="utf-8")
        with patch.object(game.secrets, "randbelow", side_effect=lambda n: n - 1) as draw:
            expected = game.prepare(self.db, "home", "screen", page, original, [])
            self.assertEqual(expected, {"Toolbar / action": "Serach", "Saved state": "Svae"})
            self.assertEqual(game.prepare(self.db, "home", "screen", page, original, []), expected)
            draw.assert_called_once_with(3)
        with self.assertRaises(ValueError):
            self.answer("reveal", item=str(page))
        with self.assertRaises(ValueError):
            game.confirm(self.db, "home", original)
        page.write_text(template.format(*expected.values()), encoding="utf-8")
        html = page.read_text(encoding="utf-8")
        actual = {"Toolbar / action": html.split('<button data-testid="search">')[1].split('</button>')[0],
                  "Saved state": html.split('<p id="status">')[1].split('</p>')[0]}
        game.confirm(self.db, "home", actual)
        game.confirm(self.db, "home", actual)
        self.assertIn("Saved state", self.answer("reveal", item=str(page)))
        self.assertNotIn(" → ", self.answer("hint", item="home"))
        self.assertEqual(html.replace("Serach", "Search").replace("Svae", "Save"),
                         template.format(*original.values()))
        other = self.output.with_name("other.html")
        other.touch()
        with self.assertRaises(ValueError):
            game.prepare(self.db, "home", "screen", other, original, [])

    def test_manuscript_only_changes_body_words(self):
        paragraph = "The review covers $review$ and [@review] in this document."
        draft = "# Review\n\n" + paragraph + "\n\n## References\nReview, 2025.\n"
        self.output.write_text(draft, encoding="utf-8")
        with patch.object(game.secrets, "randbelow", side_effect=lambda n: n - 1):
            game.plant(self.db, self.args(spans=[paragraph]))
        self.assertEqual(self.output.read_text(encoding="utf-8"), draft.replace(
            paragraph, "The reveiw covers $review$ and [@review] in this documetn."))

    def test_content_only_and_project_boundary(self):
        protected = {"English UI": "{review}", "Spanish UI": "`document`"}
        self.output.write_text("Existing document.", encoding="utf-8")
        with patch.object(game.secrets, "randbelow", side_effect=lambda n: n - 1):
            self.assertEqual(game.prepare(self.db, "empty", "body", self.output, protected, []), protected)
        game.confirm(self.db, "empty", protected)
        self.assertEqual(self.answer("hint", item="empty"), game.MESSAGES["en"]["zero"])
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
            self.assertIn(edits[0]["typo"], self.answer("reveal", lang, str(path)))
            self.assertNotIn(edits[0]["typo"], self.answer("hint", lang, str(path)))

    def test_installed_cli_in_all_three_languages(self):
        for lang, draft in [("ko", "안내를 확인해요."), ("ja", "資料を確認します。"),
                            ("en", "Please review the document.")]:
            with self.subTest(lang=lang):
                self.output.write_text(draft, encoding="utf-8")
                base = [sys.executable, str(RUNNER), "--project", str(self.root), "--lang", lang]
                ready = subprocess.check_output(base + ["plant", str(self.output), "--all-prose",
                                                        "--id", lang], text=True).strip()
                self.assertEqual(ready, game.MESSAGES[lang]["ready"])
                answer = subprocess.check_output(base + ["reveal", lang], text=True).strip()
                final = self.output.read_text(encoding="utf-8")
                if final == draft:
                    self.assertEqual(answer, game.MESSAGES[lang]["zero"])
                else:
                    lines = answer.splitlines()
                    self.assertIn(len(lines), (1, 2))
                    for line in lines:
                        wrong, right = line.split(" · ")[1].split(" → ")
                        self.assertIn(wrong, final)
                        self.assertIn(right, draft)


if __name__ == "__main__":
    unittest.main()
