# Handoff: model the rest of the sample houses

Written December 29, 2026, for the agent that takes over. The plan and results are in [CITY-MODELS.md](CITY-MODELS.md), and the method is in [models/WORKFLOW.md](../models/WORKFLOW.md).

## Where it stands

The batch is `models/batches/pilot-rest.json`, 188 houses. The owner stopped the run at 13:55 on December 29, 2026.

| | Houses |
| --- | ---: |
| Finished, reviewed twice and committed on `modeling-helpers` | 124 |
| Modeled, with faults still to correct: step 1 | 3 |
| Partly modeled, back in the queue: step 2 | 7 |
| Not started: step 2 | 54 |

Nothing is running. The 124 are not published. A push to `main` publishes, and only the owner can ask for that.

**This has to run on the same computer, in the main checkout.** The photos, laser points, queue and work folders are in `sources/`, which is not in Git. Every photo is already there: fetch nothing.

`sources/models/handoff/` holds, also outside Git:

- `run-a.js` and `run-b.js`: the workflow that ran the 188, now listing the 61 houses of step 2
- `free.py ROW`: removes the worktree of a submitted house and keeps its branch
- `look.py OUT.jpg ROW ...`: a sheet of photo, model and four views for houses in review
- `reviews.json`: every maker's report, review and correction so far, by address
- `sheets/`: the sheets of the 124 finished houses

## The owner's rules for this work

- Opus, not a smaller model. Cost is not a concern.
- Ten agents at a time, in one full run and not in batches of 40.
- Model yard walls and fences too. Do not tune the method to porches.
- Ask before publishing.

## 1. Correct three houses

They are in review, with their worktrees in `.claude/worktrees/model-<row>`. Give each to a `house-modeler` agent with the `correct` prompt in `run-a.js`, and its faults from `reviews.json` under the address.

| Row | Address | Faults |
| --- | --- | --- |
| 100488 | 113 North St | Glass in both front doors too short. Porch ceiling should be dark brown. The front corner bay needs its small hipped roof, not a flat one |
| 103720 | 130 Walnut St #A | Basement windows on the left have dense white grids and should not. A corner of the main roof pokes through the roof of the second-floor front projection |
| 109638 | 17 Cedar St | Left eave of the front gable runs 1 to 2 ft too low and too far out. The downspout under it starts in mid-air. The upstairs back porch floor is labeled as from the photo, and no photo shows it |

The agent for 103720 was stopped partway: its `reading.json` is newer than its commit, so compare them before going on. The commits of all three are the versions the reviewer saw.

## 2. Model the other 61

Start both workflows, `run-a.js` (31 houses) and `run-b.js` (30). Each keeps five agents busy. For each house one agent models it, a second reviews it, and a third corrects any faults. A workflow stops after four failures in a row, which is what a usage limit looks like. The Workflow tool needs the owner's yes to run agents at this scale. Without it, use `/model-street` and the three prompts in the script.

- **Do not start a list twice.** `claim` refuses a house that is taken. After an interruption, list what is left with `python3 models/jobs.py list` and cut the script's `houses` down to that.
- **Seven houses have a start.** `claim` and `start` keep `reading.json` in the work folder, so tell the agent to read it first. 105423 (33 Grant St) and 108648 (86 Flint St) were nearly done, and 104374 (143 Powder House Blvd) and 113468 (7 Park Pl) were partly built. 101746, 106013 and 113489 had hardly begun.
- **Disk:** about 45 MB a house until it is cleaned, so 61 need about 3 GB. Check with `df -h .` first.
- **Time:** the first 127 took 4 hours and 8 minutes, from 09:46 to 13:54. At that pace 61 take about 2 hours.

Do not change `models/` on `modeling-helpers` during the run: worktrees are cut from its last commit. Other sessions use this checkout too, so stage your own files by name.

## 3. Look at every house yourself

Make sheets with `look.py`, six houses to a sheet, using `sources/models/venv/bin/python`. Compare the front with the photo, then follow every ridge and eave round the back. The second reviewer finds most faults, but not all are real and it can miss some.

A gate that says STOP is not a refusal. Read why, look at the picture, and keep the house if the gate is what is wrong. Five of the 124 were kept that way, and are named in CITY-MODELS.md.

## 4. Bring them together

1. Copy each finished branch's one file, `models/specs/<row>.json`, into the main checkout.
2. Run these, in this order:

   ```sh
   sources/models/venv/bin/python models/model.py check
   .venv/bin/python tools/walk.py --models
   .venv/bin/python tools/make.py
   python3 tools/check.py
   ```

3. In the Walk, look at houses that share a wall, include a garage, or whose photo shows another address. Serve the repository on port 8274 and open `http://localhost:8274/walk/index.html#X,Y,heading`.
4. Keep the sheets, then run `python3 models/jobs.py done <row>` for each. It deletes the work folder's pictures except `review.png`, so make the sheets first.
5. Commit by file name. Update CITY-MODELS.md with the results for all 188.

## Watch for

- **An account tied to the wrong house.** Row 105717 was queued as 45 Lexington Ave #2 and is really 85-87 Lexington Ave. Its agent saw that the photo did not fit and used the other account. 45 Lexington still needs its own outline.
- **One outline over two houses.** At 20 Winslow Ave and 24 Wyatt St the City draws both halves as one, so both are modeled. At 20 Lake St only the left half is, because the right half has its own outline.
- **20 Mondamin Ct** (row 115139) is modeled and held back until its row is. Leave it out.
- **What the photo cannot settle** is under `unsure` in `reviews.json`. Nobody has gone through those lists as a whole.

## Done when

All 188 records are on `modeling-helpers`, the checks pass, CITY-MODELS.md has the results, the queue has nothing in `queued`, `claimed` or `review`, and the owner has been asked about publishing.
