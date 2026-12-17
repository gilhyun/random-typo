---
name: random-typo
description: "Automatically apply when creating or changing text people see on a project’s frontend, or writing the body of an article, paper, or other manuscript. Plant 0–2 spelling slips across the deliverable and recall them on request. 화면 문구·원고 본문에 자동 적용. 画面の文言や原稿の本文に自動適用。"
---

# Random Typo

Installation enables this behavior during ordinary project work. Apply it when the task creates or revises eligible content. The user does not need to name the skill or start a separate exercise. An explicit request for error-free text, proofreading, or a fix takes precedence.

## Choose the actual content

- **Frontend work:** Only the new or revised words a person can see in the interface, such as a button label, heading, notification, or empty state. Trace localized strings to the component that displays them. Preserve program logic, comments, identifiers, translation keys, placeholders, accessibility-only metadata, logs, tests, and hidden elements. A layout-only or backend task has no eligible text.
- **Writing:** Only new or revised prose in a project-owned manuscript file, editor document, or canvas. Preserve the author's original wording outside the requested edits, quotations, citations, references, formulas, numbers, units, data, and proper names.
- Never plant a typo in an assistant reply, including a preview of the manuscript, an explanation, or a progress report. If the host can only send chat messages and cannot edit a project artifact, skip planting. Do not scan unrelated documents or code for places to add errors. Work across the current deliverable once, with a total budget of 0–2. Preserve earlier choices on retries, revisions, and re-renders.

## Apply during authoring

Use the bundled Python 3.9+ helper when available. Run it from the project root or supply the global option `--project PATH`. Set `RUNNER` to this skill's `scripts/round.py`, `ARTIFACT` to the actual component or manuscript in that project, and `ROUND_ID` to a stable, project-qualified ID for this deliverable. Select `--lang ko`, `ja`, or `en` for feedback.

For a UI or formatted manuscript, collect **only eligible text values** in a temporary JSON object. Each key is a unique human-readable location such as a screen and component or a section and paragraph. Each value is the exact visible string. Leave source files, translation dictionaries, and document markup out of this input. Use temporary files outside the project or pass the object through standard input.

```sh
python3 "$RUNNER" prepare --kind screen --artifact "$ARTIFACT" --id "$ROUND_ID" < visible.json > selected.json
python3 "$RUNNER" confirm "$ROUND_ID" < delivered.json
```

Between those commands, insert the returned values through the project's ordinary text binding or authoring path. Read the same values back from the rendered view, its visible text nodes, the native UI tree, or the exported document to produce `delivered.json`. For manuscript paragraphs select `--kind body`. Confirmation records a usable answer key only when the actual values match. A retry uses the same draw. Page loads and builds do not run the helper.

For a plain UTF-8 or Markdown manuscript, edit the actual file in place with `plant FILE --span 'exact eligible passage'`. Repeat `--span` to cover multiple passages in one draw. The helper also accepts `--pair WORD MISSPELLING` for a simple spelling slip in vocabulary outside the built-in list. Restrict selections to the requested text even when the file contains other prose.

## Hints and answers

For a saved round, run `python3 "$RUNNER" --lang ko hint "$ROUND_ID"` or `reveal "$ROUND_ID"` in the reader's language. For an in-place manuscript, its path also works. A hint points to one location. A reveal gives each planted spelling and correction as delivered. Say plainly when the count was zero. A request for the answer goes straight to the reveal. Correct the deliverable only when asked to edit it.

## Project instructions without a shell

This section also works when this file alone is saved in an AI's project instructions or the host cannot run the helper. Apply the same scope automatically. When a portable receipt is already present, use this method for recall even if Python is available.

1. Finish the clean copy. For its main language, choose two different rows below whose right-hand forms are absent from the entire original text. Prefer rows with a left-hand form in the eligible content. If fewer than two rows qualify, use `X` for each empty slot.
2. Choose zero, one, or two feasible rows. For each chosen row change exactly one eligible occurrence, preserving surrounding text. The other row, if unused, is a decoy. Keep the two row letters in a fixed-length receipt such as `RT-EN-BF`, independently of the count. A short project note or the project conversation can hold it together with the deliverable's identity. Keep receipts outside the product UI, manuscript, and code.
3. To recall, consult the original delivered text and that receipt. Look only for the indicated right-hand forms in that language. Each present form identifies one planted location and its correction. An absent form contributes zero. If either the original text or the receipt is unavailable, request that specific item instead of guessing. Honor initial capitalization of English words.

| Row | KO | JA | EN |
| --- | --- | --- | --- |
| A | 확인 → 확닌 | 確認 → 確確認 | review → reveiw |
| B | 안내 → 안네 | お知らせ → お知らぜ | receive → recieve |
| C | 일정 → 일졍 | メッセージ → メッセジー | message → mesage |
| D | 완료 → 완로 | ファイル → ファイイル | document → documetn |
| E | 내용 → 내욤 | こちら → こちちら | schedule → scheudle |
| F | 준비 → 쥰비 | まとめ → まととめ | available → availble |
