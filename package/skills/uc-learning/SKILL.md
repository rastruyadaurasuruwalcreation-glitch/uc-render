---
name: uc-learning
description: Reverse-engineer reference videos for one niche, frame by frame, and turn the learning into files GitHub can execute (style profile, missing templates, script blueprint, audio rules, QC criteria). Load when the operator gives reference videos or links, starts a new niche, or asks why a niche's videos look the way they do.
---

# Reference learning (uc-learning)

Learning is the main work. Take time. Shallow learning followed by "let's make it" wastes more limit than deep learning.

## Method
1. Keep references private: download/store only in the operator's private niche folder (`references.private.json` holds links and local paths, never frames in the repo).
2. Measure the whole video by machine: `python3 core/tools/ref_deep.py <video> <shots.json> <out>` and `uc analyze` / `uc analyze-segments` (every frame: cuts, motion, colour, luminance, saturation, text regions, audio events).
3. Watch every shot: dense strips (start, middle, end, motion peaks) with transcript and audio events beside them.
4. Use several references per niche (ideally 3-6): what stays constant is style, what varies is content.
5. Label every finding: **measured** (number), **observed** (seen/heard), **inferred** (best explanation), **unknown** (test or ask).
6. Write `LEARNING.md` (prose with labels) and the machine files below.

## Checklist (expand per niche; examples are never the limit)
- **A Identity:** genre, audience, promise, title/thumbnail pattern, length distribution, cadence, series formats, next topics.
- **B Script:** hook at 3/10/30 s and its type; beats per minute; explain-example-payoff loop; retention devices and spacing; sentence length; words per minute; stance; humour/tone; ending/CTA; line-to-visual mapping.
- **C Voice and audio:** narrator profile; pace, pitch, emphasis; pauses and silence; music genre, tempo, changes, ducking; SFX vocabulary and sync; ambience; LUFS, peaks, dynamics; stereo.
- **D Shot grammar:** shot-length distribution by section; cut types; transitions; rhythm vs voice/music; shot-type vocabulary and frequency; recurring motifs.
- **E Camera:** lens feel, depth of field; moves with speeds and easing; framing rules; distance per shot type; axis continuity.
- **F Composition:** safe areas, placement, negative space, layers, depth cues, balance, grids.
- **G Colour and light:** palette with proportions; grade; per-section colour coding; lighting style; shadows; texture and grain.
- **H Visual form:** 2D / 2.5D / 3D / mixed per shot and how layers combine; render style; line weight; materials.
- **I Characters:** design and silhouette, consistency, expression set, body movement and acting, lip sync, count, interaction.
- **J Environment and assets:** backgrounds and reuse, props, icon/map/chart style, stock/archival use (replaced by original equivalents, never copied).
- **K Motion and effects:** curves, frames per action, kinetic type, particles/glows/blurs, shake, speed ramps, masks, physics feel, loops.
- **L Typography and captions:** fonts (licence), sizes vs frame, weights, colours, case, animation, caption style, lower thirds, numbers.
- **M Whole-video continuity:** motifs, colour arc, energy curve, information density, recaps.
- **N Why it works:** engagement mechanics; "must keep" and "free to vary" lists.
- **O Feasibility:** each element -> existing template, missing template (spec, test, cost) or not feasible free (nearest alternative).

## Outputs (niche folder, schemas in the pinned core where they exist)
| File | Holds | Used by |
|---|---|---|
| `style_profile.json` | measured numbers: shot lengths, palette proportions, LUFS, wpm, caption spec, camera-move mix | planner defaults, QC bounds, style-match report |
| `missing_templates.json` | template specs with params, test, cost estimate | template build queue (each closes with a test) |
| `script_blueprint.json` | hook types, beat map, retention spacing, wpm | topic/script options, timing |
| `audio_rules.json` | voice, music moods, SFX-to-event map, loudness | audio stage |
| `qc_criteria.json` + `owner_criteria.md` | technical bounds + what the operator likes/dislikes | QC gates, review |
| `judgements.jsonl` | every like/dislike with reasons and what changed | next videos |

## Executability gate
Learning is finished only when a **new topic** plus the profile produces a complete manifest/plan with **zero unsupported features** (`uc validate`, `uc plan`). Until then, list the gaps and build them first. Then make a short from-scratch sequence for the operator's judgement before any bulk production.
