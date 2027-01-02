# When a model will not come right

## What you see, and the usual cause

| What you see | Usual cause | Fix |
| --- | --- | --- |
| Main roof runs out over the front porch | The porch roof is labeled vegetation, so the draft took the whole outline as one wing | Shorten `A`, add the porch as a `mass` with its own plane |
| `bay 1` as tall as the house at the back | Leftover outline with no building returns | `drop` it, add the porch or ell |
| Everything on one side is off | A hidden or wrongly named corner | `KIT/photo.py DIR marks`, then look at the mark it points to |
| Roof fits, door too tall, sill too low | No mark near the ground | Mark the foot of the steps |
| Floor area far above the assessor's | The check adds up `BAS` only and the model's slice includes enclosed porches | Add `UEP`, `FEP` and similar by hand and compare |
| Windows named "off the wall" | Wrong wall name, or a wall in the wrong place | Check the wall's `area` |
| Guessed windows on top of yours | The wall is not in `blank`. Windows you give under `parts` do not stop the guesses, only `openings` do | Put the wall in `blank`: the output names it. A part's name alone means all its walls, and `*` works. For no guesses at all, `"fill": false` |
| A corner or strip of a small roof shows through the main roof. The commonest fault: 6 houses of 20 | A bay, porch, skirt or dormer roof carries its overhang back under the main roof and comes out of it | Add the main roof's own `planes` to the small roof's, 0.1 ft lower. Or end the small roof at the wall, as a part of its own. A `cap` does for a flared skirt |
| A nick or bump where two ridges meet | One roof runs a little past the other's ridge | End it at that ridge, 0.1 ft lower |
| A back wing stands on another outline | The City drew the wing as a building of its own, and the Walk draws that too | Leave the wing out, end your walls where that outline begins, and say so in `unresolved` |
| A loose `rail` | `rail` starts 0.3 ft above its line | Lower the line, or add posts |
| Not watertight, or a loose piece | Two parts share only an edge, or a lattice's own bars do | The output names them. Move or thicken one by 0.03 ft. For a lattice alone, change its height by 0.05 ft |
| A dark strip or ragged patch on a wall | A roof ends exactly in the plane of that wall | End it 0.4 ft inside the wall |
| A roof-colored stripe under a parapet, or a dark line along a wall | A flat roof flush with the wall | Inset one of them, 0.02 ft or more |
| Two surfaces flicker | They lie in one plane with different paint | Give them the same `paint`, or move one 0.03 ft |
| A skirt roof under a gable scores feet off | It is scored against the model's top | Score its plane alone with `KIT/laser.py DIR box` |

## Camera and photo

- A porch deck's white edge can be 1 ft below its floor. Check it against the laser before using it as a mark.
- The side edge of a porch, running back to the wall, can look like its front corner. Use the post.
- Laser returns can trace stair handrails, which make good low marks.
- On a side wall seen at a steep angle, 0.2 ft across the wall moves a window 1 ft along it. Check against the far corner, and call the positions rough. A box worked out there can be nonsense, so check its numbers.
- `read.png` is shown to you scaled. Read pixels from its printed grid labels.
- A wall seen nearly edge-on needs two or more marks at its far end, or distances along it stretch.
- In a row, the neighbors' chimneys, stoops and siding seams make good far marks, and their spacing finds the shared walls.
- Marks on one side only can fit to 5 px and leave the far end of a porch 65 px off. Add evenly spaced porch posts as `edges`, or a mark at the far end.
- Low laser returns on steps and railings make good marks. Use one even if the gate already passes: a camera can be 0.8 ft off near the ground.
- Marks near the eaves can fit while lower floors sit a foot too low. Run `KIT/laser.py DIR box` over a 2 ft strip along the front wall to check `levels z` for window sills, and add a ground-level mark (`PY models/corners.py <row>`) or sill mark if lower floors drift.
- "misses over 2 ft" in the scores can mean a dormer or porch you have not drawn.
- A photo may carry a date stamp. Record that date. The sketch can be blank.
- Check the depth of a wall behind a porch against its far corner in the photo before trusting the sketch.

## Openings

- On an angled wall, give the opening `"on"` and `px` as in step 3, and it is placed for you. If it is reported past the end of the wall, or almost edge-on, look before you trust it. To place one by hand, use `"wall": "front", "at": 0`, `"turn": [x, y, degrees]` and a `box` about that point. Degrees is `atan2(ny, nx)` of the wall's outward direction, less 180.
- Do not turn any other measured opening into a `box` just to pass the gate.
- A door on an upper floor needs a `porches` floor under it, at its sill, or the gate objects. For the floor alone, use `{"raised": true, "roof": false, "rail": false, "levels": [z]}`. `set` and `drop` do not reach parts that `porches` makes: change its entry.
- **Glass too narrow, frames too heavy** (the remark reviewers make most often): the default `"casing"` takes 0.36 ft off each side of the box, inside it. On a wall the camera faces, mark `px` around the outside of the white trim. If the photo shows only a thin frame, mark the opening and set `"trim": "none"`. Then compare the glass with the photo in `windows.png`. `"trim": "sill"` draws a tan stone sill.
- A single shutter is made by hand, from a thin `block`.
- On a steep wall, give `px` as the window's true top-left and bottom-right corners, not a box around it. Mark the glass, not a white casing. Note that `solve.py` clamps steep-angle openings in `openings` to 2.4–3.1 ft wide even with `"snap": false`; for a wider or narrower steep-wall window, place it under `parts` with its own `"wall"`, `"at"`, `"px": ["photo-0", ...]`, and `"snap": false`.
- Windows that share one casing are one entry, with `panes` and `post`.
- `"shutters": true` on a paired window makes them too wide. Use thin blocks.
- A window behind a `block` counts as buried. Build its surround from separate strips.
- Doors share one color, and so do window frames, trim and lattices, unless `colors` has a key for the part. See step 3.
- A one-word window name crashes `solve`.
- A window set in a thin `block` does not show. Use a `mass` with a `base`.
- On an angled wall that no photo shows, `on` cannot help, because it needs `px`. Place the window by hand with `turn` and `box`. For a bay on the right side, the front slant turns by 45 and the back slant by 135 from the front wall: check with the formula above.
- For an opening you know is there but cannot measure, add a `fill` part and say so in `unresolved`.

## Parts

- Give an added `mass` `"roof": "roof"`, a `thick` and an `overhang`, or its roof takes the wall color and has no edge.
- `paint` ranges on one part must not overlap, or the later one may not show.
- `lattice` and `column` take numbers for `z`, not `"ground"`. A lattice ignores its own `material`: color it with `"lattice on NAME"` in `colors`.
- An added `mass` gets an overhang unless you set it to 0. Give a roof that runs into another none on that side. A list of overhangs is ignored where `area` is a polygon.
- Mansard: one `mass` with four steep planes, a `cap` and a `base`, with separate masses for the lower eave and the top roof. A dormer's face stands at the mansard's foot or beyond.
- Steep gambrel sides need `thick` near 0.06. A flared tower roof is two masses.
- Under an angled corner tower, cut the main block's corner back far enough to hide its eave too. Otherwise its wall or eave pokes through the tower's face.
- A wall gable flush with the front: set the main roof's front `overhang` to 0, add the eaves as `coping`, give the gable a `base` and stand it 0.15 ft proud.
- `"cap": null` on a drafted chimney crashes the build. Use a thin cap.
- White boards along roof edges are not automatic. Add them as `coping` where the photo shows them.
- A curved wall edge has no part of its own. Stack thin blocks, and say so in `unresolved`.
- A gutter drawn as a full slab covers the deck.
- `porches` is for a floor at least 1.9 ft deep outside the walls. For a landing or a recessed balcony, use a `block` and a `rail`.
- A `rail` takes exactly two points: one part for each side. Decks one above another need posts drawn.
- A flat `mass` under an overhanging floor needs its `roof` in the wall's color. Slate goes on each mass as `"roof": "slate"`.
- `trim on back *` in `colors` also paints window casings there. Name the parts.
- `panel` on a wall is dark red unless you give it a color.
- `colors` has no "roof on NAME" or "wood on NAME". Give that part its own `material` or `roof`.
- `from` on a `porches` entry is ignored and its parts are called photo. Say in `unresolved` which are guesses.
- One City outline can cover two attached houses. Model both, and say which one the photo shows.
- Eaves can differ by a foot between front and sides. A white band under a roof edge can be a flat frieze.
- Wall returns high up can lie 0.6 ft inside the real wall. Use the lower ones.
- On a dark flat roof most returns can be labeled vegetation, so it looks unmeasured. Look at `KIT/laser.py DIR draw` before giving up.
- If `model.py check` says a saved model `doesn't rebuild the same`, check guessed `steps`: give them an explicit `"to"` ground height in feet so tiny rounding cannot add or drop a riser.

## When to stop

If the camera will not settle after four or five honest tries, or leaves hide the roofline, stop and report what you found. Do not force the gate.
