# A finished model for every building in Somerville

A plan, written December 28, 2026, after Banks St, and revised that night. Steps marked **owner** need a yes first.

## The short version

- **The method is ready.** Opus models one house at a time from a page of instructions made for it, and works out the back as well as the front. Three houses made that way are live.
- **About 8,500 of the 11,000 ordinary houses have a photo we can use.** A random 300 say so: 78%, give or take 5 points.
- **The first 20 of the pilot are modeled.** 18 were right the first time, 2 after one round. The owner looked at them on December 29, 2026 and said they look right. About 205 more would follow, and the site can hold that many as it is now.
- **The site needs work before about 800.** At 2 seconds a house, the build passes its 30-minute limit there. Download size comes next.
- **Judging the models is the hard part to scale.** Scores miss what a person sees at once: a bare back, a ridge that stops short.
- **Every building is already covered in part.** 14,373 of 16,662 have a base shape, with its real roof.

## Decided

By the project's owner on December 28, 2026:

- **Opus, not a smaller model.** Quality comes before cost.
- **Do not tune the method to porches.** Banks St has more than most streets.
- **Site size waits** until there are enough houses to need it.

## What there is to do

| Group | Buildings | Plan |
| --- | ---: | --- |
| Ordinary houses: one main building on the lot, under 3,000 sq ft, up to 3 accounts | 10,959 | Finished models, where there is a photo |
| Larger, attached or many-unit buildings | 2,370 | Try 30 first, then decide |
| 600 sq ft or more, with no building in the assessor's list | 75 | Base shape. By hand if it is a landmark |
| Under 600 sq ft: garages and sheds | 3,258 | Base shape only |
| **All** | **16,662** | |

Counted from `data/`: a building belongs to the parcel under most of it.

## What Banks St tells us, and what it would mean citywide

| | Measured | 8,500 houses | Problem |
| --- | --- | --- | --- |
| Agent time | about 10 minutes a house on Banks St, 12 in the pilot | about 18 days nonstop with 4 agents | Slow, but possible |
| Agent cost, list prices | $1.92 on average in the pilot, $1.20 to $2.74. The review is not in it | about $16,000 | Accepted |
| Site size | 208 KB a house. The three newest are 54 to 116 KB compressed | 1.8 GB | GitHub Pages allows 1 GB for a site |
| List of models, loaded at the start of the Walk | 1.2 KB a house | 10 MB | Slows every visit |
| Site build | about 2 seconds a house on GitHub | about 5 hours | The build stops after 30 minutes |
| Records in Git | about 50 KB, 10 KB compressed | 85 MB compressed | Fine |
| Working pictures on disk | 19 to 54 MB a house, 35 on average | 300 GB | 14 GB was free on December 28, room for about 400 houses |
| Assessor requests, ordinary houses | up to 3 an account, 2.1 seconds each | 39,000 requests, 23 hours | Needs care. See step 1 |
| Photo archive, ordinary houses | 0.4 MB an account | 6 GB | Fits, if archived offsite as we go |
| Review | every house looked at by eye | 8,500 looks | Needs a queue that sorts by risk |

All 16 houses with new photos were published. 15 passed the checks. 45 Banks missed the outline check, because leaves and glare hide its roofline, and the owner chose to include it.

## Steps

### 1. Find out which houses have photos: sample done, **owner** for the rest

The assessor's site belongs to a vendor, and it has stated no terms for this. 39,000 requests is a different thing from 144, even at our pace.

1. **Ask the City.** Somerville Assessing may hand over the photos and sketches as files. That would be faster, kinder to the site, and settle the terms.
2. **The random sample of 300 is done.** See below.
3. If the City does not have files to give, go one neighborhood at a time, each its own approved batch: one process, 2 seconds apart, stop at the first refusal, a daily limit. Ask for the sketch only where there is a photo.

**What the sample says.** Fetched December 28, 2026 with 1,031 requests: `models/batches/sample-300.json`. The site had no account for one house, so the shares are of 299.

| | Houses | Share | Citywide, about |
| --- | ---: | ---: | ---: |
| Easy: front and one side in plain view | 178 | 60% | 6,500 |
| Hard: trees, glare, a tight crop, or mostly one side | 54 | 18% | 2,000 |
| Unusable | 3 | 1% | 100 |
| No photo | 64 | 21% | 2,300 |

- The share with a usable photo is 78%, and likely between 73% and 82%. Easy and hard were sorted once, by an agent, from small pictures. The line between them is a judgment.
- 6 of the 235 are not houses: two gas stations, three shops and an office. The assessor's `style` finds them, so leave them out of house batches.
- The dates stamped on some photos run from 2018 to 2022. A house may have changed since.
- New to us, next to Banks St: mansards, towers, three-deckers, row houses, stucco, and houses with no porch.

### 2. Pilot: the sample's usable houses, about 225

Being random, they show what the whole city is like. They will be scattered, one or two to a street.

1. **Start with 20,** chosen to be unlike each other and unlike Banks St. A person looks at all of them, front and back. Fix the method before going on. Done December 29, 2026; see below. They are:
   - Roofs: 36 Putnam St (mansard), 61 Columbus Ave (mansard with a tower), 11 Pembroke St (corner tower), 1055 Broadway (gambrel), 70 Lowell St (flat), 8 Hawthorne St (long side to the street, dormers).
   - Shapes: 1 Virginia St (additions), 460 Medford St (two wings), 41 Marshall St and 20 Autumn St (double houses), 20 Mondamin Ct (middle of a row).
   - Common kinds: 18 Puritan Rd (two-decker), 43 Jaques St (three-decker), 313 Summer St (two-family with bays), 85 Vernon St (1960).
   - Materials and use: 12 Michigan Ave (stucco), 76 Highland Ave (brick and shingle), 509 Medford St (brick, shop below).
   - Behind trees: 71 Wallace St, 19 Meacham St.
2. **Then the rest,** ten agents at a time, with `/model-street`. Keep every fault found, and what caused it.
3. **Test the review** in step 3 on them: a person sees them all, so we learn what the second agent misses.
4. **Clear working pictures** once a house is reviewed. Keep its reading, measurements and record. Without this the disk fills at about 400 houses.

**Done when** we know, for easy and hard photos apart: how many come out right the first time, what goes wrong, and time and cost a house. Then decide whether to go on, and how far.

**What the first 20 showed.** All 20 passed the checks. The agent that ran the batch reviewed them front, back and in the Walk from where each photo was taken. Then the owner looked and said they look right.

| | First 20 |
| --- | --- |
| Right the first time | 18 of 20 |
| Right after one round | 2 of 20 |
| Agent time | 12 minutes on average, 6 to 30. All 20 took a little over an hour, four at a time |
| Agent cost, list prices | $1.92 on average, $38.38 in all |
| Size in the Walk | 199 KB a house on average, 72 KB compressed |

- **Faults sent back:** 313 Summer St had pale front doors where the photo shows dark ones. 71 Wallace St had a strip of roof edge through its rear gable, which its agent did not report and no check caught, and balusters of the wrong color.
- **Trees did not stop either house behind them.** Enough showed to place the camera, and the laser gave the rest.
- **A row must be modeled together.** 20 Mondamin Ct is right by itself. In the Walk the made-up neighbors stand about 1.6 ft in front of it, leave a half-foot gap on its right, and put a porch across half its entry. It is held back from the site until its row is modeled; its record is on the local branch `model/115139-20-mondamin-ct`.
- **Backs are the laser's shapes with guessed doors and windows,** in every house. No photo shows one.
- **Tools the agents asked for more than once are built,** on December 29, 2026: an opening is placed on an angled wall from its pixels; the parts where a model is not closed are named; the questions about backs see photo doors, separate treads and landings beside decks; and a single door, frame, railing or lattice can have its own color.

**What the next 20 showed.** They are the next in the sample's random order with a usable photo (`models/batches/pilot-40.json`), so they are a fair sample. They used those new tools, and ten agents worked at a time. The agent that ran the batch reviewed them front, back and in the Walk. The owner approved them on December 29, 2026.

| | First 20 | Next 20 |
| --- | --- | --- |
| Right the first time | 18 of 20 | 18 of 20, and all 4 with a hard photo |
| Agent time, average | 12 minutes | 9 minutes, 7 to 13 |
| All 20 | a little over an hour, four at a time | 22 minutes, ten at a time, before the last correction |
| Agent cost, list prices, average | $1.92 | $1.83 |
| Size in the Walk, average | 199 KB, 72 KB compressed | 274 KB, 99 KB compressed, with fences |

- **Faults sent back:** 16 Kenwood St had a corner of its bay roof showing through the main roof. 170 Hudson St had a back wing that the City outlines as another building, so the Walk drew it twice. Neither its agent nor the first review caught that: a test of every model against its neighbors did. `backs.py` now makes that test on each house.
- **The gate stopped two good models.** 24 Houghton St's photo is tilted, and the gate judged its windows as if they were upright. They are now also scored along their true sides, with a stricter limit. 98 Porter St has white trim washed out by sun, which no score can settle, so a person must look.
- **Where the time goes:** a third on corrections, a third on rebuilding and drawing the pictures, a quarter on looking and measuring. A rebuild takes 13 seconds alone and 21 with ten agents, and most houses need 4 to 12. Fewer rebuilds would save the most.
- **Crashes that three or more agents met are gone:** very small windows, door glass that starts too high, and porches too shallow to stand on. `blank` takes a part's name, and guessed windows on top of given ones are named.
- **Yard walls and fences are now modeled,** at the owner's request, because they are much of what a house shows the street. Twelve of these 20 have one. The state's lot line, drawn on the photo by `models/lot.py`, and the laser give the position, and the photo gives the rest. It took an agent about 4 minutes a house as an addition. The first 38 models were then done the same way: 30 of them have one, and 8 show none of their own. That makes 42 of 58.
- **The Walk's ground was too coarse, and is now finer.** With a point every 125 ft it was more than 1 ft off in front of 15 of the 58 modeled houses, and at 79 Bailey Rd it hid most of a yard wall. It now has a point every 25 ft (patch 0009), and that wall shows.
- **24 Houghton St's outline covers two attached houses,** and so does its model. The photo shows a little of the left one.

**What the rest shows so far.** The other 188 houses (`models/batches/pilot-rest.json`) ran on December 29, 2026, ten agents at a time, each house reviewed by a second agent. The owner stopped the run at 127. 124 are finished; [HANDOFF-MODELS.md](HANDOFF-MODELS.md) covers the other 64.

| | Easy photo | Hard photo |
| --- | ---: | ---: |
| Finished | 91 | 33 |
| Passed the second agent the first time | 34 | 13 |
| Corrected after one round | 57 | 20 |

- **A second agent is stricter than one person looking.** It sent back 80 of 127, where the first 40 had 4 sent back. Most faults were small: a pane, a color, a step, a label. So these shares do not compare with the ones above.
- **A hard photo did no worse than an easy one.**
- **After corrections, the agent that ran the batch looked at all 124,** front and back, beside the photo, and sent none back. It looked at eight in the Walk, chosen for garages, shared walls or a doubtful address.
- **The gate stopped five that are kept:** 148 North St, 24 Wyatt St and 88 Gilman St, where leaves, blossom or glare hide the roofline; 75 Bartlett St, with a basement door its agent measured at about 5 ft tall; and 18 Grand View Ave, whose entry has narrow side windows.
- **127 houses took 4 hours and 8 minutes,** review and corrections included.

### 3. Review by risk

Built during the pilot, because it is what lets us go beyond it.

- **A second agent, which did not make the model,** compares it with the photo and walks around the back. It asks what `backs.py` asks, follows each ridge and eave to its end, and reads `unresolved` against the picture. It says what differs and fixes nothing.
- The house's own agent gets one round to answer.
- **A person sees** every house still flagged, every one that only just passed a score, and a random 5% of the rest. If more than 1 in 20 of those is wrong, stop and fix the cause.
- A drawn sheet of each street, in the Walk, catches a house turned backward or running into its neighbor.

### 4. Make room, before about 800 houses

Mostly shared code, so it is offered to OpenMedford and Open Cambridge rather than changed in `.engine/`.

1. **Build only the houses that changed.** Keep the packed files between builds, keyed by the record's digest, and rebuild a random sample each time to prove they still match. This is the first limit we reach.
2. Store packed models by 1,000 ft tile, compressed, as the base shapes are. Split the list of models the same way.
3. Leave out what nobody can see from the street or roof, and share repeated parts such as balusters and windows. Goal: under 40 KB a house compressed, which is about 340 MB for 8,500. The fuller backs make this harder: balusters and stairs are most of what they add.

**Done when** a test site with 8,500 copies of finished houses builds in under 15 minutes, is under 500 MB, and opens as fast as today.

### 5. Go neighborhood by neighborhood

One street, or about 50 houses, is one branch and one pull request, with one commit a house as on Banks St.

1. **1,000 houses,** main streets first: that is where people walk. Measure faults and visitor load time again.
2. **Then the rest.** At ten agents and 9 minutes a house, 8,500 houses is about 5 days of running, spread over as long as the photos and the review take.

### 6. Houses with no usable photo

- Invite residents to send a photo of their own house, with permission to use it, and record it as `reported`.
- Photos the project takes from the sidewalk are the surest source. They must follow the same rule: never published, because they show people and plates.
- Until then the base shape stays, and the Walk already says its details are illustrated.

### 7. Large and attached buildings

Try 30: ten apartment blocks, ten shopfronts, ten rows. Give a whole row to one agent, so that shared porches, chimneys and walls meet. One photo rarely shows enough of them. Decide after that whether they need new tools, or stay as base shapes.

## Rules that do not change

- No owner names, values or sales. No photos in the repository or on the site.
- A side nobody has seen is a guess, and the record says so.
- Leave out damage, props and anything passing. These are people's homes.
- Take a model down when a resident asks. The site needs a plain way to ask before the pilot.

## What only the owner can decide

1. The pilot's first 20, whether to ask the City for the files, and any photos beyond the sample.
2. After the pilot: how much of the city is worth doing.
3. Who looks at the flagged houses and the 5%.

## Not known

- Whether the site's owner minds 39,000 requests.
- How the method does on houses unlike Banks St: three-deckers, cottages, brick, and streets with few porches.
- How often a second agent misses a fault. It finds many, but nobody has counted what it misses.
- Whether anything here is right on the ground. Nobody has checked a finished model against the real house.

## Tried, and what came of it

- **A smaller model, December 28, 2026.** Sonnet 5.6 modeled five Banks St houses at about half the cost of Opus 5.6. All passed the gate. 50 was visibly worse, 12 had a porch too low, and 9 had a blank back. Told to work out the back, it made sensible ones at 9 and 23, for about 30% less than Opus, but left a stray gable that no check caught. The owner chose Opus.
- **Asking for the back.** The first instructions never did, and the published models of the time show it. `backs.py` and a step of its own fixed that.
- **A lean agent.** Without the session's other instructions and connectors, an agent starts at 9,700 tokens instead of 47,400. One house cost 25% less than its earlier Opus run, and looks better.
