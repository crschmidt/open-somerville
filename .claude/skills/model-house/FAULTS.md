# When a model will not come right

## What you see, and the usual cause

| What you see | Usual cause | Fix |
| --- | --- | --- |
| Main roof runs out over the front porch | The porch roof is labeled vegetation, so the draft took the whole outline as one wing | Shorten `A`, add the porch as a `mass` with its own plane |
| `bay 1` as tall as the house at the back | Leftover outline with no building returns | `drop` it, add the porch or ell |
| Everything on one side is off | A hidden or wrongly named corner | `photo.py <row> marks`, then look at the mark it points to |
| Roof fits, door too tall, sill too low | No mark near the ground | Mark the foot of the steps |
| Floor area far above the assessor's | The check adds up `BAS` only and the model's slice includes enclosed porches | Add `UEP`, `FEP` and similar by hand and compare |
| Windows named "off the wall" | Wrong wall name, or a wall in the wrong place | Check the wall's `area` |
| Guessed windows on top of yours | An added mass is not in `blank` | Name each added mass whose windows you list by hand |
| A roof plane rises through the main roof | A flared skirt or bay roof with sloped `planes` | Give it a `cap` |
| A loose piece | `rail` starts 0.3 ft above its line | Lower the line, or add posts |
| Not watertight | A part only touches another, often a lattice on a wall | Overlap or separate them |
| A skirt roof under a gable scores feet off | It is scored against the model's top | Score its plane alone with `laser.py <row> box` |

## Camera and photo

- A porch deck's white edge can be 1 ft below its floor. Check it against the laser before using it as a mark.
- The side edge of a porch, running back to the wall, can look like its front corner. Use the post.
- Laser returns can trace stair handrails, which make good low marks.
- On a side wall seen at a steep angle, 0.2 ft across the wall moves a window 1 ft along it. Check against the far corner, and call the positions rough. A box worked out there can be nonsense, so check its numbers.
- Check the depth of a wall behind a porch against its far corner in the photo before trusting the sketch.

## Openings

- An angled window, as in a bay, needs `"wall": "front", "at": 0`, `"turn": [x, y, degrees]` and a `box` worked out from the camera. Degrees is the direction the wall faces, outward from the bay, `atan2(ny, nx)`, less 180. `px` ignores `turn`. Say so in `notes`.
- Do not turn any other measured opening into a `box` just to pass the gate.
- A door on an upper floor needs a `porches` floor under it, at its sill, or the gate objects. For the floor alone, use `{"raised": true, "roof": false, "rail": false, "levels": [z]}`. `set` and `drop` do not reach parts that `porches` makes: change its entry.
- `panes.py` crashes if the first `px` window is very wide. Split a long band of windows.
- `trim`: `"sill"` draws a tan stone sill. If `"casing"` leaves the glass too small, mark `px` around the outside of the trim, not the opening.
- A slanted window or a single shutter is made by hand, from a `box` with `turn` or a thin `block`.
- `glass_from` must be under 1, or the build crashes.
- A door 1 ft wide or less crashes the build. So does a one-word window name in `solve`.
- For an opening you know is there but cannot measure, add a `fill` part and say so in `unresolved`.

## Parts

- Give an added `mass` `"roof": "roof"`, a `thick` and an `overhang`, or its roof takes the wall color and has no edge.
- `paint` ranges on one part must not overlap, or the later one may not show.
- `lattice` takes numbers for `z`, not `"ground"`. Some lengths come out not watertight, and a slightly different one fixes it.
- `steps` fills in solid down to the ground or floor below. For an open flight between decks, use a thin `block` for each tread and a sloped `coping` for each side board.
- White boards along roof edges are not automatic. Add them as `coping` where the photo shows them.
- A curved wall edge has no part of its own. Stack thin blocks, and say so in `unresolved`.
- A gutter drawn as a full slab covers the deck.
- Eaves can differ by a foot between front and sides. A white band under a roof edge can be a flat frieze.
- Wall returns high up can lie 0.6 ft inside the real wall. Use the lower ones.
- On a dark flat roof most returns can be labeled vegetation, so it looks unmeasured. Look at `laser.py <row> draw` before giving up.

## When to stop

If the camera will not settle after four or five honest tries, or leaves hide the roofline, stop and report what you found. Do not force the gate.
