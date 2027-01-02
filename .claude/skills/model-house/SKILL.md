---
name: model-house
description: How to model one Somerville building in 3D from its assessor photo, sketch and laser points. Use when making or correcting a single building's record in models/specs/. For several buildings at once, use model-street.
---

# Model one house

You turn a photo, a floor sketch and laser points into `models/specs/<row>.json`. The aim is a house its neighbors would recognize, with every part honestly labeled.

`PY` is `sources/models/venv/bin/python`, `KIT` is `sources/models/kit/building-models` and `DIR` is `sources/models/work/<row>`. Run everything from the top folder you were given.

**What each source is good for.** The laser gives roofs, eaves, decks and steps, to about 0.2 ft. The sketch gives the walls' size and what each block is. The photo gives everything on the walls it shows. Good sense gives the rest, and that is labeled `guess`.

**Coordinates.** Feet. `x` runs from the street to the back, `y` is + on the left seen from the street, `z` is up from typical ground.

**Work in few, full turns.** Each turn rereads everything so far, and that is most of what a house costs. Open all the pictures you need in one turn. Make all your edits to `reading.json` and run `apply` in one command. Put several commands in one call and ask about several areas at once. Do not read the scripts' source or write modeling code (a short script that writes a long `reading.json` is fine): the two files in step 1 and this page are the whole format. A tool run without arguments prints its usage.

## 1. Start

```sh
PY models/model.py start row:<row> --archive      # add --pid if your prompt gives one
cat KIT/READING.md KIT/SPEC.md                    # the photo reading, and the list of parts
PY KIT/laser.py DIR summary; PY KIT/low_roofs.py DIR; PY KIT/laser.py DIR draw; PY KIT/part.py DIR list
```

In the output, **facing** should be the front door's street. The roof's **median miss** should be under about 0.3 ft. More means a complicated roof, trees, or a house that has changed.

## 2. Work out what the house is

Look at `DIR/sketch-0.png`, `DIR/laser.png` and `DIR/read.png`. Before writing anything, settle these:

- Which block is the main house, and which are wings, bays, porches and decks? Sketch codes: `BAS` first floor, `FUS` full upper floor, `FHS` half story, `FAT` finished attic, `UBM` basement, `FOP` open porch, `UEP` or `FEP` enclosed porch, `WDK` deck. The street is normally at the bottom.
- Where does every ridge start and end, and what does each lower roof run into?
- What does the draft have wrong? It often stretches the main roof over a porch, because the laser's labels call many low roofs vegetation. It also takes trees and deck railings for chimneys, and stacked decks for a wing.

Then measure what the draft lacks: porch floors, front steps, back decks and stairs.

```sh
PY KIT/laser.py DIR box -30 -18 0 12 1 16     # x, y and z ranges: planes, levels, wall lines
```

A plane it prints goes straight into `"top": {"planes": [[a, b, c]]}`. It is a roof only if the outline, sketch or photo shows one there. Hedges and parked vans make planes too.

Put walls at the sketch's size, centered under the laser's roof, with the difference as `overhang`. City outlines follow the roof edge and can be a foot or two off: where they differ, trust the laser.

## 3. Read the photo

Write `DIR/reading.json` as `READING.md` describes, as one object with no row number. Keep the key `"pixels": "photo"` that `start` put there. Every pixel is then a photo pixel, as numbered on `read.png` and the close-ups. Each `zoom` prints the name of a new picture.

```sh
PY KIT/photo.py DIR zoom 480 480 900 860  900 100 1300 560    # up to six areas in one picture
PY KIT/part.py DIR set A 'area=[-20, 14, -11, 11]'            # or drop, add, put, cut
```

Change parts in the reading, never in `spec.json`.

**Marks fix the camera, and everything depends on it.** Give both sides of the front, one far back and one at the ground. The kit's `solve.py` automatically runs during `apply` to fit barrel distortion (`k1`), use the street-corridor ground prior, refine the camera onto visible 3D roof/wall edges, and snap opening boxes onto photo gradients (with occlusion guards). Rough ±10–15 px clicks from `read.png` suffice for clear front-facing corners and boxes; still run one `zoom` on steeply foreshortened or heavily occluded side walls so you do not miscount panes or miss obscured openings. Set `"align": false` if automatic edge refinement worsens good marks, `"eye_ft": [lo, hi]` for non-street photos, `"snap": false` or `"snap_limit_px"` on openings that should hold their marked box, and `"more"` for additional photos (see `READING.md` and `SPEC.md`).

- At the ground, use the foot of the front steps or a visible wall corner (`PY models/corners.py <row>` prints copy-ready ground marks; `--windows` prints shared window marks for a second photo and `--neighbors` prints neighbor roof corners). Take the step foot from the laser, or count: risers are about 0.6 ft and treads about 0.95 ft.
- A corner's height is the roof plane's value there, `a x + b y + c`. Work it out.
- A gable's eave has two ends, at the wall and at the front. Mark the one the plan names.
- If a ridge or eave tip is out of the picture or behind leaves, extend its two straight edges until they cross and mark that point. A negative pixel is fine. Leave out any other corner you cannot see.

**Openings.** Give measured ones as `px`, which is what the checks count. List a wall's windows or put the wall in `blank`. For an angled wall, as in a bay, tower or cut corner, or a wall set back behind a porch, name the part it is on and add it under `parts`. It is placed on that part's wall each time you apply:

```json
{"type": "window", "name": "bay left window", "from": "photo", "on": "front bay", "px": [584, 580, 615, 761]}
```

`PY KIT/photo.py DIR wall "front bay" 584,580,615,761` shows where that would land. A `door` works too.

**Colors.** A key such as `"door on front A door 2"`, `"frame on front A window*"` or `"trim on porch rail*"` in `colors` paints that material on those parts alone. Compare each door, railing and lattice with the photo. For part of a wall, use `paint`.

```sh
PY models/model.py apply <row> --model <your exact model ID> --thinking unknown
```

This builds, compares and scores in about 10 seconds, or less if the marks stay as they were.

## 4. Make the front right

Read the SUMMARY and look at `DIR/review.png`. Passing the gate is not the goal. In this order:

1. **Camera.** The eye is 4 to 7 ft above the street, or a little less from a car; `review.py` prints the eye height and any alignment shift, and `gate.py` stops outside 1 to 12 ft (unless `eye_ft` is set). The front door is 6.5 to 7 ft tall with its sill at the top of the steps, and windows are 2.5 to 4 ft wide. If not, fix this first. `PY KIT/photo.py DIR marks` finds a wrong mark.
2. **The photo painted on the model.** Siding ends where walls end.
3. **Red edges on the photo.** Rooflines, porch posts, bays and steps lie on the real ones.
4. **The four views.** Follow each ridge and eave to its end. A ridge that stops short leaves a stray gable. Each lower roof meets a wall or a roof. Nothing floats or pokes through.
5. **Openings.** Green is measured, red is guessed. Red on a wall you can see is a mistake.
6. **Colors and window panes.**
7. **The surface list.** Look at each `<<`. `hardly measured` on a part you called laser means it is a guess.

Fix everything you found in one go, then apply again. Open one of the full pictures (`compare`, `drape`, `views`, `openings`, `windows`, `paint`) only where the small one leaves a doubt. If something will not come right, read [FAULTS.md](FAULTS.md). Two to four rounds are normal. Stop when what is left is smaller than a window frame, or the photo cannot settle it.

### Before you call it done

A fresh reviewer checks these six slips first. A fix round costs about half as much as the whole first build, so fix them yourself before saving. Start with `python3 models/brief.py <row> --slips`: it lists roofs with no edge trim, front windows that are not level, and upper decks with a deck-colored edge. Each is a question for the photo, not a fault by itself.

1. **Parts typed in feet** (chimneys, posts, columns, hoods, rails, cornices, gutters, bays): the gate does not check them. Zoom on each with `PY KIT/photo.py DIR zoom "NAME*"` and fix any 0.5–1 ft offset or double thickness.
2. **Windows and doors**: act on every `LOOK: the kit changed ...` line; check `windows.png` for real pane grids (`1/1`, `2/2`, `6/1`, `6/6`) and matching paired/stacked window sizes.
3. **Right wall**: next to a corner, bay, or recess, check in `views.png` that openings sit on the wall the photo shows, with nothing drawn twice or hanging off an edge.
4. **What the laser saw**: act on every `LOOK: the laser has ...` line (often a chimney, hatch, or vent labeled vegetation), and run `PY KIT/laser.py DIR box` along the front steps/wall if lower floors look high or low.
5. **Broken geometry**: inspect all four elevations in `views.png` for roof pokethroughs, upright triangular fins between roofs, eaves cutting off windows, or floating posts/rails/trim.
6. **Photo inventory**: compare the model against everything `photo-0.png` shows — white roof-edge `coping`, corner boards, frieze/belly bands, porch fascia and lattice colors, brick/stone foundation, basement windows, and fences. Model it or note it in `unresolved`.

## 5. Yard walls and fences

A front fence or yard wall is a large part of how a house meets the street, so model what the photo shows of it: walls and their piers, picket, iron, chain-link and board fences, and closed gates. Do it once the camera is right.

```sh
PY models/lot.py <row>                                    # the lot line in house feet, and lot.png: that line on the photo
PY KIT/photo.py DIR feet x=-37.2 705,1195 780,925         # y and z of a post's foot and top, on the plane the fence stands in
```

Most fences stand on the lot line or just inside it. Compare the fence's foot with the red line, choose its plane, then read posts, corners, heights and gate openings with `feet`. Do not place a fence with `z=0`: the ground is seen edge-on and slopes. The laser often caught the top of a fence or board: `PY KIT/laser.py DIR box -38 -27 -20 20 1 7` finds its plane and height, which beats the lot line. If the foot is hidden, the plane is unsure: check it against a picket's width or the laser. Under `parts`:

```json
{"type": "fence", "name": "front fence", "from": "photo", "style": "picket", "line": [[-31, 14], [-31, 3]], "h": 3.2, "material": "trim"},
{"type": "fence", "name": "yard wall", "from": "photo", "style": "wall", "line": [[-36.7, 20.8], [-36.7, 14]], "z": ["ground", 1.75], "thick": 0.8, "material": "brick", "cap": {"h": 0.17, "out": 0.12, "material": "stone"}},
{"type": "fence", "name": "yard iron", "from": "photo", "style": "iron", "line": [[-36.7, 20.8], [-36.7, 14]], "z": [1.72, 3.3], "post": 0},
{"type": "block", "name": "yard pier", "from": "photo", "area": [-37.2, -35.95, 20.7, 21.95], "z": ["ground", 3.55], "material": "brick", "cap": {"h": 0.17, "out": 0.1, "material": "stone"}}
```

- `style` is `picket`, `iron`, `chain`, `board` or `wall`. `h` follows the ground. `z` is level, for a wall with a level top or iron standing on one. `post` is feet between posts, `gap` from the middle of one picket to the next, and `wide` a picket's width.
- The model's ground is smoothed, so it runs low at the sidewalk and buries a retaining wall's foot. Where the photo shows a fence's top, give the measured heights: `"z": ["ground", [3.1, 3.6]]`, one for each point of the line.
- Color it with `"trim on front fence"` or `"metal on front fence"` in `colors`. `wood` and `deck` cannot be colored for one part, so give a wood fence the material `trim`. Brick has one color for the whole model.
- For horizontal boards, open rails or a flat top board, use thin `wall` fences with `z` from the bottom to the top of each board. A `column` needs numbers in `z`, not `"ground"`; use a `block`.
- Stone or concrete steps that lead up from the sidewalk through an opening in a yard wall go with the wall, as their own flight apart from the porch steps. `block`s work best, because the smoothed ground can cover a `steps` part.
- Leave the way to the front steps and the driveway open. A gate is a short fence of its own, named as a gate, shut or open as in the photo.
- A fence often runs on out of the photo. Carry it to the likely corner or gate as a separate part, `"from": "guess"`, and say so in `unresolved`.
- Only this lot's. Leave out a neighbor's fence, hedges and plants, and never guess a fence in a back yard. One there that the photo shows in part and the laser gives a line for may be drawn. If you cannot tell whose a side fence is, draw it when it stands on or inside the lot line.
- If the photo shows none, add none.
- A piece of wall only a few feet long that runs on into the neighbor's lot is better left out: alone it looks like a loose block.

## 6. The back of the house

People see the back, and no photo shows it. It counts as much as the front. Do it as its own step once the front fits. Think about how people live in this house. Use the sketch, the laser, the number of units and floors, and what you now know of the front and sides. Zoom in on the photo's far edges too: a sliver of a back deck or porch often shows there, with its railing and color. Then answer:

1. **How do people get out the back?** Most houses here have a back door. Where units are stacked by floor, each usually has a second way out, often through back porches or a back hall.
2. **What is each deck, porch or landing for?** Which room or unit opens onto it, through which door? What are its floor, posts, railing and roof? Is it open, or closed in?
3. **How do you get from there to the yard?** Stairs, a few steps, or a stair inside.
4. **Which floors need windows, and where?** Kitchens, baths and bedrooms are often at the back. Keep windows clear of doors, decks and roofs, in the size and style of the measured ones. A bath or stair window is smaller.
5. **What carries on around the corner?** Foundation, bands, corner boards, eaves and gable trim normally do.
6. **What stands against that wall?** A neighbor a few feet away can mean few windows or none.

Do the same for a side no photo shows. Build the likeliest ordinary house and invent no features. All of it is `"from": "guess"` unless the laser or sketch gives it. `fill` alone is not an answer: it copies a few windows, never adds a door, and skips walls in `blank`.

Apply, read OUT OF SIGHT at the end of the output, and open the full `views.png` for the two back views. Each `<<` is a question to answer, not a box to tick. Would someone who lives on this street believe it?

## 7. Say what is not known

- `notes`: every disagreement between sources, anything left out on purpose, and odd conditions such as scaffolding or damage, which are not modeled.
- `unresolved`: everything a visitor could mistake for a fact. Name the walls no photo shows and what you guessed there and why, rough positions, and anything that may have changed since the laser scan of spring 2021. Say the photo's date is not known, unless the picture carries one. `server_date` is not it.

Check both against the model. Claim nothing it does not have.

## 8. Save and report

Before reporting, delete any temporary scratch files you created (`zoom-*.png`, temp scripts) by name, leaving all kit outputs (`compare.png`, `views.png`, `windows.png`, `openings.png`, `drape.png`, `review.png`) intact for the reviewer.

```sh
PY models/model.py save <row>      # also checks this record
```

For a queue job only, then commit `models/specs/<row>.json` alone, as one commit named "Add a building model of <address>" with a short body on sources, fit and guesses and the trailer your prompt gives. Amend it if you go on. Then `python3 models/jobs.py submit <row>`. If the house cannot be modeled, `python3 models/jobs.py block <row> "why"`.

Report in under 250 words:

- the roof's median miss and share within 1 ft, corner misses in pixels, eye height, door size, floor area against the assessor's
- parts by laser, photo and guess, and the number of rounds
- what is at the back, and why
- what still looks wrong
- anything this page or FAULTS.md should have told you
