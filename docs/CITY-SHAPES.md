# Could every building have a base shape?

A test on December 28, 2026. [models/shapes.py](../models/shapes.py) measured 310 buildings from the 2021 laser scan, picked at random within eight kinds. The test's own shapes were not kept in the repository.

**Short answer: yes for about 87% of buildings.** The first run got 80%. Three changes to the tool brought the same 310 buildings to 87%, and no building that had passed was lost.

| Kind | In the city | Tested | First run | After the changes |
| --- | ---: | ---: | ---: | ---: |
| House, one to three units | 7,966 | 70 | 91% | 94% |
| Decker | 3,114 | 45 | 89% | 96% |
| Under 400 sq ft, any use | 2,308 | 40 | 20% | 50% |
| Condominium | 1,636 | 35 | 91% | 91% |
| Commercial or industrial | 513 | 40 | 92% | 92% |
| Apartments | 492 | 30 | 83% | 83% |
| Public, school or church | 341 | 25 | 92% | 96% |
| 10,000 sq ft or more, any use | 268 | 25 | 64% | 72% |
| **All, weighted to the city** | **16,662** | **310** | **80%** | **87%** |

Saved means at least 75% of roof returns within 1 ft, and returns over at least 60% of the outline. The kinds come from the assessor's use and style of the parcel under most of the building, so a garage behind a house can count as a house. Each kind is a small sample: a result of 94% from 70 buildings could be 86% to 98%. 24 left-over structures of other uses were not tested. Nothing crashed. One building passed the 90 second limit.

## Why buildings failed in the first run

1. **Sheds and garages (32 of the 37 with no roof).** The scan's publisher labeled many as vegetation. In 14 of the 37, first returns under those labels form a level or gently sloped roof 7 to 11 ft up. Most of the rest are under trees.
2. **An unfair score (10 of the 27 that had a shape but failed).** Dark flat roofs send back little light, so hits on the walls at the edge outweigh the roof. These shapes look right. Leaving out edge hits well below the roof lets them pass and takes the city from 80% to 84%.
3. **Roofs no single form fits.** Open Cambridge's drafting tool, which this uses, does fit mansards, but only with a flat top and four sides of one slope. 76 Willow Ave has steep sides under a low hip, so no form there gets more than 66% of returns within 1 ft. 16 Westwood Rd and 61 Pearl St are other complex roofs. In Open Cambridge the draft is a start, and is corrected from a photo.
4. **Large buildings on several levels.** 3 Hawkins St and 9 Medford St are examples.
5. **Built or rebuilt since spring 2021.** 10 Prospect St has no roof returns. These need another source.

## A pass is not proof

Of 24 random passes looked at in 3D, none was plainly wrong. Two had visible faults: 62 Park St was half hidden from the scan, and 15 Westwood Rd misses two raised parts. Of 17 passes picked because something looked odd, one was plainly wrong: a shed at 10 Summit Ave with a 33 ft tower, probably the next house. The score uses the same returns the shape was made from.

## What changed

1. **Small roofs labeled as vegetation are read** when one or two smooth planes, low down, cover most of the outline and hold nearly everything the laser hit first there. This added 12 of the 310. Trees over sheds are still refused.
2. **Wall hits near the edge are left out of the score** when the returns around them are at many heights. This added 8. The score with them is kept in each record as `within_1ft_with_wall_hits`.
3. **A small structure loses any part standing more than 8 ft above the rest of it.** This removed the tower at 10 Summit Ave.

## The whole city

`models/shapes.py --city FOLDER` measured all 16,662 buildings the same day, with every score and refusal in `results.jsonl`. It can be stopped and started again. Tables and laser blocks are kept between neighboring buildings, which halves the processor time.

| Result | Buildings |
| --- | ---: |
| Saved | 14,373 (86%) |
| Too few roof returns: newer than the scan, hidden, or mislabeled | 1,312 |
| Under 75% of returns within 1 ft, or returns over under 60% of the outline | 648 |
| Walls on under 70% of the outline | 254 |
| A roof face nearly upright, or a roof down to the ground | 64 |
| Too slow, or could not be drafted | 11 |

The last two checks were added after looking at the result. Of 24 saved shapes picked at random and viewed, none was plainly wrong. The shapes take 8.9 MB in `models/shapes/`.

Mansards with a pitched top, other complex roofs and large buildings on several levels are the next gain.

## The buildings

Building rows in snapshot `somerville-2026-12-28`:

- house: 100168, 100765, 101077, 101274, 101584, 101593, 101659, 101885, 101983, 102367, 102594, 102863, 102913, 103008, 103418, 104116, 105070, 105480, 105654, 105746, 106144, 106315, 106339, 106386, 106457, 106641, 106736, 107625, 107687, 108755, 108908, 108991, 109115, 109422, 109825, 110021, 110034, 110069, 110128, 110285, 110489, 110490, 110851, 110963, 111099, 112011, 112615, 112896, 113274, 113297, 113300, 113765, 113767, 113774, 113838, 113908, 113989, 114038, 114039, 114641, 114677, 114758, 114981, 115204, 115208, 115581, 115618, 116387, 116421, 116602
- decker: 100150, 100335, 100348, 100439, 100648, 101043, 101498, 101680, 103209, 103445, 103836, 104430, 104437, 104706, 104862, 104876, 104935, 105284, 105991, 106114, 107052, 107218, 107434, 107661, 107787, 107982, 108344, 109250, 110141, 110395, 111500, 112330, 112583, 112691, 113472, 114316, 114414, 114939, 114994, 115011, 115292, 115299, 115317, 115418, 116442
- exempt/institutional: 100345, 100878, 101008, 101437, 101730, 101849, 101873, 103382, 104042, 104150, 104167, 104181, 104200, 104836, 106121, 107639, 109155, 110825, 110924, 111067, 111666, 111747, 113203, 114359, 115188
- small under 400: 100146, 100510, 100820, 101408, 102352, 103990, 104003, 104487, 105227, 105935, 105998, 106379, 106447, 106634, 106644, 109479, 109592, 109995, 110751, 111150, 111408, 111431, 111790, 111976, 112113, 112449, 112578, 112717, 113884, 113921, 114330, 114630, 114906, 114990, 115509, 115607, 115654, 116087, 116437, 116628
- commercial/industrial: 101573, 102736, 103253, 103941, 104110, 104163, 104182, 104194, 104205, 104551, 104559, 104561, 105216, 106346, 107262, 107263, 107270, 107271, 107293, 108032, 108073, 108161, 108172, 109874, 109933, 110202, 110932, 110967, 111086, 111092, 111095, 111158, 111375, 111379, 111546, 112856, 112903, 112908, 113510, 115246
- apartments: 100707, 102164, 102416, 102432, 102791, 103025, 103552, 103733, 103846, 103851, 103870, 104607, 105609, 107358, 107739, 108576, 108671, 108757, 109436, 111353, 112765, 112999, 113291, 113703, 113941, 113978, 114182, 114343, 115132, 116001
- large 10000+: 101919, 102021, 102091, 102217, 102519, 103859, 103934, 103940, 103946, 105491, 105494, 105793, 107972, 108080, 108101, 108476, 111188, 111651, 112918, 112919, 113231, 114721, 116323, 116665, 116669
- condo: 14607, 14695, 100520, 102685, 102954, 103206, 103978, 104279, 104315, 105033, 105396, 106310, 106462, 106853, 107127, 107731, 107917, 107966, 108167, 110108, 110949, 111155, 112497, 112599, 113226, 113700, 113984, 114207, 114356, 114455, 114874, 115309, 115940, 116098, 116457
