# review/: local A/B review pages

Reviewers judge by watching: switchable variants of the same shot on one page, keeping the playhead, with a version label and
cache-busted media so a stale clip is never on screen. One generator, driven by a JSON spec; new rounds are added with
`add-version` instead of per-round patch scripts. Pages are plain files opened over `file://` (never published).

```
python3 review/review.py new  PAGE --title "shot 12: walk" [--blind] --group trio:"trio cam" v6=out/v6/trio.mp4:"v6"
python3 review/review.py add-version PAGE --group trio v7=out/v7/trio.mp4:"v7" --default \
        --qa out/qa/v7.md --qa-json out/qa/v7.json --note "held chord + carriage"
python3 review/review.py add-section PAGE --title "stills" --img sheet.jpg [--md notes.md | --html findings.html]
python3 review/review.py build PAGE          # regenerate index.html from PAGE/review.json
python3 review/review.py check PAGE [--browser]
python3 review/tests/test_review.py [--browser]   # self-test with generated test-pattern clips (needs ffmpeg)
```
stdlib only (Python >= 3.10). `--browser` needs node, puppeteer-core (`PLAYTHRU_PUPPETEER` = a directory whose node_modules has it)
and Chrome (`PLAYTHRU_CHROME`, default /usr/bin/google-chrome).

## What a page has
- `PAGE/review.json` (spec: title, note, blind, version, groups[{id, title, variants[{id, label, src, default, note, qa_md, qa_json}]}],
  sections[], history[]), `PAGE/index.html` (generated), `PAGE/lib/abswitch.js`, `PAGE/media/` (version-suffixed hard links or
  copies of the clips; media of older versions are dropped on rebuild, the sources stay where they are).
- Version: `YYYY-MM-DD` + letter, bumped by every add-* (or `--version`). Shown fixed top-right; every media URL carries `?v=<version>`;
  the stage corner label (`SHOWING: ...`) names the clip actually on screen.
- Groups (e.g. one per camera), buttons per variant; keys **V** / **1-9** switch (playhead, play state and rate kept, switch waits
  for `seeked`, latest click wins), **G** next group, **space** play/pause, **R** restart.
- QA on the page (principle: nothing goes to review unless QA passes or its failures are listed): `--qa-json` puts a FAIL/WARN badge
  on the variant button (sections in the result's `gate_ignore` are not counted); `--qa` embeds the markdown report
  (PASS/WARN/FAIL coloured) in a collapsible block.
- `--blind`: variant order shuffled per page load, buttons labelled X / Y / Z, media file names neutral hashes, a reveal button.
  (review.json in the page dir still holds the mapping: don't open it before deciding.)

`lib/abswitch.js` can also be used on hand-written pages: `ABSwitch.create({stage, version})` -> `add(video, label)`, `start(v)`,
`show(v, {time, play, keep})`, `jump(t)`, `bindKeys(onV)`, `cur`, `busy`, `label`.

## Not yet (Phase 2)
Stills sheets / close-up crop tools and per-frame metric strips (image diff, SSIM / dE2000) from the first production's look test
are not generalised yet; sections can embed their outputs as images or html meanwhile.
