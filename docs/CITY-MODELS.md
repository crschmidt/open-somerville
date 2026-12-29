# A finished model for every building in Somerville

A plan, written December 28, 2026, after Banks St. Nothing in it has started. Steps marked **owner** need a yes first.

## The short version

- **We cannot just repeat Banks St 13,000 times.** The method works, but the site, the build and the review would each break first. Fix those three, then scale up.
- **About 11,000 ordinary houses are the target.** They are the kind Banks St tested. Big, attached and many-unit buildings need a different method, and sheds are fine as base shapes.
- **Photos decide how far we get.** 19 of the 29 buildings looked up had one. If that held citywide, about 7,000 ordinary houses could be finished from photos. One street cannot tell us that, so the first step is to find out.
- **Every building is already covered in part.** 14,373 of 16,662 have a base shape, with its real roof. A finished model replaces it where we can see the house.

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

| | Banks St, measured | 7,000 houses | Problem |
| --- | --- | --- | --- |
| Agent time | about 10 minutes a house | about 12 days nonstop with 4 agents | Slow, but possible |
| Agent tokens, written | about 47,000 a house | about 330 million | **The main cost**, with the next two. Bring it down first |
| Agent tokens, read for the first time | about 196,000 a house | about 1.4 billion | Mostly pictures, instructions and script output |
| Agent tokens, read again at each step | about 3.3 million a house | about 23 billion | Cheapest each, but grows with every step taken |
| Site size | 201 KB a house, 72 KB compressed | 1.4 GB | GitHub Pages allows 1 GB for a site |
| List of models, loaded at the start of the Walk | 1.2 KB a house | 8 MB | Slows every visit |
| Site build | about 2 seconds a house on GitHub | about 4 hours | The build stops after 30 minutes |
| Records in Git | 46 KB, 10 KB compressed | 70 MB compressed | Fine |
| Working pictures on disk | 19 to 54 MB a house, 35 on average | 240 GB | 17 GB is free now |
| Assessor requests, ordinary houses | up to 3 an account, 2.1 seconds each | 39,000 requests, 23 hours | Needs care. See step 2 |
| Photo archive, ordinary houses | 0.4 MB an account | 6 GB | Fits, if archived offsite as we go |
| Review | every house looked at by eye | 7,000 looks | Needs a queue that sorts by risk |

All 16 houses with new photos were published. 15 passed the checks. 45 Banks missed the outline check, because leaves and glare hide its roofline, and the owner chose to include it.

## Steps

### 1. Make room

Put off by the owner on December 28, 2026. Step 3 comes first. This is still needed before the site holds thousands of models.

Mostly shared code, so it is offered to OpenMedford and Open Cambridge rather than changed in `.engine/`.

1. Store packed models by 1,000 ft tile, compressed, as the base shapes are. Split the list of models the same way.
2. Leave out what nobody can see from the street or roof, and share repeated parts such as balusters and windows. Goal: under 40 KB a house compressed, which is about 280 MB for 7,000.
3. Build only the houses that changed. Keep the packed files between builds, keyed by the record's digest, and rebuild a random sample each time to prove they still match.
4. Delete a house's working pictures once it is reviewed. Keep its reading and measurements.

**Done when** a test site with 7,000 copies of the Banks St houses builds in under 15 minutes, is under 500 MB, and opens as fast as today.

### 2. Find out which houses have photos (**owner**)

The assessor's site belongs to a vendor, and it has stated no terms for this. 39,000 requests is a different thing from 144, even at our pace.

1. **Ask the City first.** Somerville Assessing may hand over the photos and sketches as files. That would be faster, kinder to the site, and settle the terms. This is the best outcome.
2. If not, fetch a random sample of 300 ordinary houses: about 1,050 requests, about 40 minutes. It tells us the share with photos, and how many are blocked by trees or cars.
3. Then go one neighborhood at a time, each its own approved batch, with the same rules: one process, 2 seconds apart, stop at the first refusal. Run overnight, with a daily limit. Ask for the sketch only where there is a photo.

### 3. Make each house cheaper and more reliable

Test on the same 40 houses, chosen at random from step 2, so that changes can be compared.

1. **Fix the tools where agents lost time:** windows on angled walls, upper-floor doors, porch roofs labeled vegetation, dark flat roofs, trees drafted as chimneys. The list is in [WORKFLOW.md](../models/WORKFLOW.md). Tools for the work every agent on Banks St did by hand are written: `laser.py`, `photo.py`, `part.py` and `review.py`. How much they save is not measured yet.
2. **Start from a type.** Most houses here are a few kinds: two-family with stacked porches, three-decker, cottage. A starting reading for each kind leaves the agent only to correct it.
3. **Try a smaller AI model** for easy photos, and keep the strongest for hard ones. Compare on the same scores and by eye.
   - **Tried on December 28, 2026.** Sonnet 5.6 modeled 9, 12, 23, 30 and 50 Banks St without seeing the finished versions, which Opus 5.6 made. All five passed the gate. At list prices a house cost about $1.27 against $2.39, and model time averaged 252 seconds against 395.
   - Seen from the street, 9, 23 and 30 are close to the first versions. 12 has its third-floor porch too low, and 50 is visibly worse. The backs are plainer, and 9 has no windows or door there at all. The gate noticed none of this.
   - **Asked for the back, Sonnet makes one.** The workflow did not ask for a back until then. With a step for it, and `backs.py` to question it, Sonnet redid 9 and 23 Banks: doors, decks, railings, stairs and windows that make sense, and a fuller back at 23 than the published Opus one. The two cost $1.57 a house on average against $2.29 for Opus, about 30% less, or about $11,000 for 7,000 houses. Model time was about the same as Opus.
   - Still wrong in those two: a ridge that stops short at 9 Banks, and a model at 23 that is not watertight, as the published Opus one is not either. The gate caught none of this. 50 Banks, the hard one, was not tried again.
   - Five houses on one street is a small test. Sonnet also had the notes from the first round, which the Opus agents did not.
4. **Sort photos first.** One cheap look says easy, hard or unusable, before a full attempt.

**Goal:** half the tokens written and a third of the tokens read again, with scores no worse than Banks St. If we miss it, decide again how much of the city is worth doing.

### 4. Review by risk

- A house goes to **the fast line** if every score is comfortably inside the limits, not just at them. Of Banks St, 50 (windows) and 12 (outline) passed exactly at the minimum and would not.
- A second agent that did not make the model compares it with the photo, and says what differs.
- A person sees every house that is flagged, and a random 5% of the rest. If more than 1 in 20 of those is wrong, stop and fix the cause.
- A drawn sheet of each street, in the Walk, catches a house turned backward or running into its neighbor.

### 5. Go street by street

One street, or about 50 houses, is one branch and one pull request, with one commit a house as on Banks St.

1. **Pilot: 200 houses** around Banks St and Davis Square. Measure cost, faults and visitor load time again.
2. **Then 1,000**, mixing neighborhoods, to find the kinds of house we have not met.
3. **Then the rest**, one neighborhood at a time. Main streets first: that is where people walk.

### 6. Houses with no usable photo

- Invite residents to send a photo of their own house, with permission to use it, and record it as `reported`.
- Photos the project takes from the sidewalk are the surest source. They must follow the same rule: never published, because they show people and plates.
- Until then the base shape stays, and the Walk already says its details are illustrated.

### 7. Large and attached buildings

Try 30: ten apartment blocks, ten shopfronts, ten rows. One photo rarely shows enough of them. Decide after that whether they need new tools, or stay as base shapes.

## Rules that do not change

- No owner names, values or sales. No photos in the repository or on the site.
- A side nobody has seen is a guess, and the record says so.
- Leave out damage, props and anything passing. These are people's homes.
- Take a model down when a resident asks. The site needs a plain way to ask before step 5.

## What only the owner can decide

1. Whether to ask the City for the photos, or to approve the 300-house sample.
2. How much to spend on agents. Step 3 gives the number to decide with.
3. Who looks at the flagged houses and the 5%.

## Not known

- The share of houses with a photo, beyond 29 buildings.
- Whether the site's owner minds 39,000 requests.
- Whether cheaper agents can match these scores.
- Whether anything here is right on the ground. Nobody has checked a finished model against the real house.
