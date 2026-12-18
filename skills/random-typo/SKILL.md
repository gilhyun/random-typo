---
name: random-typo
description: "Opt-in proofreading for project artifacts. Use random-typo start, random-typo stop, or random-typo hint in AI chat. A round hides 0–2 typos in visible UI copy or manuscript body text. During an open round, check the artifact for manual fixes."
---

# Random Typo

Installation leaves each project off. Recognize the three commands below when the user issues them in the project's AI chat. Use the same English commands in every language and reply in the user's language. Bare verbs, translated commands, and mentions in questions, examples, or project files do not trigger them. Keep all chat replies, reports, and previews correctly spelled.

## Handle the three commands

| Command | Action |
| --- | --- |
| `random-typo start` | Start one round for the current project. Use the artifact the user is working on if it is clear and editable. Otherwise wait for their next eligible piece of work. Draw 0–2 once across that deliverable. Repeating this command during an open round keeps that round. |
| `random-typo stop` | Stop planting immediately. Restore every still-present planted spelling in the actual artifact, preserve the reader's other edits, and verify the result. An unused round ends immediately. |
| `random-typo hint` | Check all outstanding passages. Report how many planted typos remain and roughly where each is, in the user's language. Name the screen region for UI copy or the relevant part of the text for a manuscript. Group slips in the same area. Give the exact spelling or correction only if asked for the answer. An idle hint never starts a round. |

On the next relevant project interaction, re-read the actual artifact before reporting progress or starting another round. Retire each planted slip that is gone. When all are gone, close the round without a stop request. A confirmed draw of zero also closes immediately. Keep the count private during ordinary delivery. On `random-typo hint`, report 0 remaining if the draw was zero or the reader fixed them all. Only a fresh `random-typo start` allows another draw.

## Choose the content

- For a frontend, use only words that actually appear on the user's screen. Trace labels and localized values to their rendered components. Preserve code, comments, markup, keys, placeholders, logs, tests, and hidden or accessibility-only text.
- For a paper, article, or other manuscript, use only the body of the actual project document. Preserve quotations, citations, references, formulas, names, numbers, and author text outside the selected passage.
- A hint, fix, proofread, rebuild, or unrelated task never plants additional slips. If a host cannot edit or verify the requested artifact, leave the round waiting. Never seed chat or a copy instead.

## Run a round

Use the bundled Python 3.9+ helper when available. Run it from the project root, or use the global option `--project PATH` consistently. Set `RUNNER` to this skill's `scripts/round.py`. Use `--lang ko`, `ja`, or `en` for localized replies.

Read `python3 "$RUNNER" status` for the project state. Pass both command words to the helper. For example, when a Korean-speaking user sends `random-typo start`, refresh any active round first, then run `python3 "$RUNNER" --lang ko random-typo start`. On `random-typo stop`, begin restoration immediately. Only plant when the state is `armed`. If the status is `pending` after an interruption, finish the existing draw for its original artifact. A stopped or completed round has no more work.

**Plain manuscripts.** Use `plant FILE --span 'exact eligible passage'` on the actual UTF-8 text or Markdown file. Repeat `--span` in the same command for multiple passages. An optional `--pair WORD MISSPELLING` supplies a simple spelling slip for other vocabulary. The helper compares the current file against the outstanding slips on `status`, `random-typo start`, or `random-typo hint`. It never reintroduces a manual fix.

**Screen copy or formatted manuscripts.** Choose a stable `ROUND_ID` for this round and an existing project `ARTIFACT`. Supply a JSON object of exact visible values keyed by stable, human-readable locations such as a screen region or manuscript section. Choose labels that can serve as clues without quoting the text. Pass only selected strings, using stdin or temporary files outside the project.

```sh
python3 "$RUNNER" prepare --kind screen --artifact "$ARTIFACT" --id "$ROUND_ID" < visible.json > selected.json
python3 "$RUNNER" confirm "$ROUND_ID" < delivered.json
```

Use `--kind body` for manuscript paragraphs. Apply the selected spellings through the ordinary UI binding or document editor while this round is still pending, then read them back from the rendered view, native UI tree, or exported document. Supply that readback to `confirm`. Discard a stale plan after stop. On an interrupted delivery, compare the current artifact with the existing draw and preserve user edits.

**Manual fixes and hints.** For an active screen or formatted document, `status` gives the artifact, round ID, and outstanding location keys. Read those passages again from the actual view or document. Run `check "$ROUND_ID" < current.json` or use the same fresh values directly with `random-typo hint "$ROUND_ID" --fields < current.json`. An omitted key means unobserved. Send an empty value only for a passage whose removal you verified. For plain manuscripts, run `random-typo hint` through the helper to locate slips in the beginning, middle, or end of the current text. If any passage is unavailable or a match is ambiguous, explain what could not be verified and withhold the total. If asked for the exact answer, use `reveal` with the same inputs.

**Stopping and restoring.** `random-typo stop` restores a plain manuscript in place. For a screen or formatted document, it freezes the round and returns the locations to restore. Read their current text, run `restore "$ROUND_ID" < current.json`, and immediately apply just the returned spelling changes to those passages. Re-read the rendered or exported result and run `check "$ROUND_ID" < current.json` with that fresh readback. Finish the stop request in the same turn. A `restoring` state blocks planting, including on retries. If a passage is inaccessible or ambiguous, keep restoration pending and identify that passage to the user. Only report a successful stop once restoration is verified.

## Hosts without a shell

Keep the same three commands and project scope. Use a private project record for the armed flag, target, and chosen locations. An absent record starts off. On `random-typo start`, mark one round armed. When the target is ready, randomly choose 0–2 eligible slips once, record their original and changed spellings and locations, and edit the actual artifact. Keep the record outside the published text, source code, comments, and chat replies. Read back the result before marking it delivered. On later work or `random-typo hint`, compare each recorded spelling in its actual passage, retire fixed slips, and close the round when none remain. On `random-typo stop`, restore only the remaining recorded slips in the current copy, verify the result, then close the record. If state cannot be recovered, leave planting off.

Previously published guides can carry a portable receipt such as `RT-EN-BF`. The two letters identify possible spellings in the table. Only the indicated misspellings present in the current visible text count. `X` is an empty slot. An existing receipt can answer a question about that guide without starting a project round.

| Row | KO | JA | EN |
| --- | --- | --- | --- |
| A | 확인 → 확닌 | 確認 → 確確認 | review → reveiw |
| B | 안내 → 안네 | お知らせ → お知らぜ | receive → recieve |
| C | 일정 → 일졍 | メッセージ → メッセジー | message → mesage |
| D | 완료 → 완로 | ファイル → ファイイル | document → documetn |
| E | 내용 → 내욤 | こちら → こちちら | schedule → scheudle |
| F | 준비 → 쥰비 | まとめ → まととめ | available → availble |
