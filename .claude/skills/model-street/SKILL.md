---
name: model-street
description: Model a batch of Somerville buildings with parallel house-modeler agents, then review them. Use when asked to model a street or a list of houses.
argument-hint: <batch name>
---

# Model a batch of houses

One `house-modeler` agent per house. You choose the houses, start the agents and judge the results. `models/WORKFLOW.md` has the details: sections 0 to 2 for setup and photos, 7 and 8 for the records and the Walk.

1. **Photos first.** Each house needs its photo and sketch in `sources/assessor/`. If any are missing, ask the owner before fetching. One yes covers one named batch, and only `models/fetch.py` may ask the site.
2. **Queue.** `python3 models/jobs.py add <batch>`, then `list`. For each house, `claim <row>` makes its branch and worktree and prints its first command, with the account number.
3. **Start agents**, up to ten at a time, in one message. Use `subagent_type: house-modeler` and no `model`. Its prompt needs only this:

   > Row 103144, 9 Banks St. Work in <worktree path>. Queue job. First command: <the one claim printed>. Commit trailer: <the line from your own instructions>.

   Add what you know that the data does not say, such as "the photo is dark". Do not repeat the method: the agent has it.
4. **Model → Blind Review → Verify & Fix → Recheck cycle** for each house when `house-modeler` reports:
   - **Blind independent review.** First write the text the reviewer reads: `python3 models/brief.py <row> > sources/models/work/<row>/brief.txt` (again before any recheck). Start a fresh `house-reviewer` agent (`review-house` skill) on the house. **Do not pass what the modeler said** — give only the row, address, and folder so the reviewer forms a photo-first inventory before opening `compare.png`, `views.png`, `windows.png`, `openings.png`, `drape.png`, and `sketch-0.png`. It returns `APPROVE`, `REVISE` (with `MUST-FIX` / `POLISH` faults), or `REJECT`.
   - **Verify & fix (if `REVISE`).** Send the reviewer's findings back to the **same** `house-modeler` conversation (or a `house-fixer` agent if starting fresh). It verifies every finding against the photo/laser (refusing wrong ones with evidence), fixes confirmed faults in `reading.json`, rebuilds and re-saves, and returns `shape_changed: true|false`.
   - **Recheck only when it matters.** Send the fixer's report to a `house-reviewer` if `shape_changed: true` (camera, roof, or main wall/wing changed), if the fixer refused or left open a MUST-FIX, or if the gate does not pass. It checks the changed areas, or does a full second review if the camera or massing changed. Otherwise skip it: in batches 17 to 21, 2 of about 92 rechecks found anything that had to be fixed. Your own final check then decides, so compare `review.png` with each MUST-FIX, open `views.png` if a fix is not clear in it, and recheck when in doubt. Default cap is **1 fix round** (allow a 2nd round only if broken geometry such as a roof pokethrough or wrong massing remains).
   - **Final check.** Spot-check `review.png` yourself against the photo for every house (and in the Walk, stand where each photo was taken: four browser tabs at once load in about half a minute).
5. **Bring them together** on one branch, do section 8 of the workflow for the whole set, and run `python3 tools/check.py`. Then `jobs.py done <row>` for each. That also deletes the pictures in its work folder, except `review.png`, so make any contact sheet first, or add `--keep`.
6. **Improve the method.** If two agents hit the same trap (or the reviewer flags the same recurring miss), add a line to `.claude/skills/model-house/FAULTS.md`. Take a line out when a script starts to handle it.

Report which houses passed, which needed fix rounds and what improved, which did not pass and why, and what you did not check. Commit, push or publish only when the owner asks.
