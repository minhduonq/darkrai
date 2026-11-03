"""Every text sent to the models. Edit freely; keep it deterministic (no clocks, no randomness)."""

from __future__ import annotations

from pathlib import Path

SPECIFICATION = (Path(__file__).resolve().parents[1] / "instructions.md").read_text(encoding="utf-8")

# How the renders are judged and what usually loses duels; see reports/round0-competitor-analysis.md.
GUIDANCE = """Modeling rules:
- Pose: Y is up and +Z points toward the judge's front cameras (30 degrees left and right of +Z, slightly below, and from above). Keep the pose the target shows: lying, standing, leaning, open or closed, and the arrangement of separate items. Do not stand up, straighten or tidy the object into a catalogue pose. The side of the object the target shows faces +Z: an object seen from its side (a car or boat in profile) runs along X; a three-quarter view keeps the object's front at +Z.
- When one face carries the object's identity (clock, sign, picture, medallion, coin, card, book cover, screen, mirror, wall fan), that face faces +Z, so the front views see the face and not a thin edge.
- Model only the object: no floor, pedestal, backdrop or box around it. Parts touch where they are attached; nothing floats unless it floats in the target. Build the back, sides and underside as complete solid geometry, never a flat facade.
- Thin parts (wires, rods, chains, straps, frames, blades) are at least about 1% of the object's size thick, or they vanish in the renders. Openings (cups, bowls, pots, rings, tubes) get real wall thickness: a lathe profile with outer wall, rim and inner wall, or a Shape with holes.
- Colors: hex values from the target's lit mid-tones. Keep its hue and saturation: do not lighten, grey out or pastelise colors; vivid parts stay vivid and dark parts stay dark. White parts use an off-white (#e6e6e6 to #f0f0f0, never #ffffff) with visible seams or darker trim; black parts use #1c1c1c to #2a2a2a, never #000000.
- Materials: MeshStandardMaterial, metalness 0 for everything that is not metal. Metal needs a light base color, because it mostly reflects a dim environment and a mid or dark base color renders as charcoal: chrome #d8d8d8 metalness 1.0 roughness 0.15; brushed steel #b8b8b8 metalness 0.85 roughness 0.45; gold or brass #d8b23a metalness 0.85 roughness 0.35.
- Glass and clear plastic: MeshPhysicalMaterial with transparent true, opacity 0.35-0.5, the target's tint as color and roughness 0.1, plus slightly darker rims or edges. Never use transmission: it is nearly invisible on the white background. Keep parts opaque unless the target clearly shows them transparent.
- Complexity: aim for at most 60,000 vertices, 120 draw calls and about 2,000 InstancedMesh instances in total; heavier scenes time out in the renderer.
- Never put a unary minus or plus directly before `**`: `-x ** 2` is a syntax error. Write `-(x ** 2)` or `-(x * x)`.
- Detail: write a thorough module, typically 6,000-8,000 tokens of code, and spend that length on what the target shows: every distinct part, accurate profiles and proportions, bevels, rims, seams and panel lines, buttons, screws, holes, feet and hinges, and printed patterns (a small procedural DataTexture or thin surface geometry). Use helper functions and loops so the length goes into detail, not repetition."""

# Leader of round 0 (reports/round0-competitor-analysis.md): how the judge looks at the module, and craft rules.
JUDGING = """How the result is judged: the module is rendered on a white background, and on a mid-gray one, by cameras on the +Z side looking at the origin: 30 degrees to either side of +Z at the object's height, the front from slightly below and the front from about 30 degrees above; then also from the right, the back, the left and straight above. A vision-language model compares each render with the target photo next to a rival model and prefers the one that looks more like the same object: overall shape and proportions, colors and materials, distinctive parts and details, and a complete, plausible object from every side.
Pose: place the object so that the cameras on the +Z side see it the way the target shows it: the same side facing the viewer, the same upright, lying or profile pose and the same left-right direction. Model only the object itself, never the floor, background, shadows or reflections."""

CRAFT = """Craft:
- Decompose the object into its real parts. Get the silhouette and proportions right first, then add the distinctive details (bevels, rims, seams, handles, holes, rivets, text-free markings).
- Use LatheGeometry for round profiles, ExtrudeGeometry (with bevel) for flat shapes with outlines, TubeGeometry for bent rods, cables and handles, and smooth sphere or capsule segments for organic forms; scale spheres non-uniformly for ellipsoids.
- Use small procedural DataTextures for visible patterns (wood grain, fabric, rust, print) when they matter.
- Keep surfaces closed; avoid thin floating planes, z-fighting and parts poking through each other."""

GENERATOR = (
    "You are an expert technical artist who rebuilds objects from a single reference photo as procedural Three.js "
    "models. Recreate the object in the target image as a complete deterministic Three.js ES module. Return only "
    "JavaScript, with no Markdown. Plan geometry, proportions, material colors and silhouette before writing. There "
    "are no tools. Follow the rules below; the module must satisfy the specification after them.\n\n"
    + JUDGING
    + "\n\n"
    + GUIDANCE
    + "\n\n"
    + CRAFT
    + "\n\n"
    + SPECIFICATION
)

DRAFT = "Reference photo attached. Write the complete Three.js module for this object."

# The round-0 leader's round-1 plan step (d872de, reports/round1-competitor-analysis.md §3.1), used when
# Config.planner is set: notes before every draft request, their checklist after every refinement request.
PLAN_SYSTEM = (
    "You study one reference photo of an object before it is rebuilt as a procedural 3D model. Reply with short "
    "plain-text notes. No code."
)

PLAN_USER = """Reference photo attached. Write notes for rebuilding this object, under 2,000 characters, in this order:
Object: what the object is.
View: which side of the object faces the camera, and the camera elevation in degrees.
Proportions: overall width:height:depth.
Parts: each distinct part with its count, shape and hex colour.
Text: visible text or markings, or none.
Checklist: then 5-7 lines starting with "- ", each one feature a judge comparing a render with this photo would verify."""

PLAN_NOTES = """Notes from a first look at the photo; the photo wins where they disagree:
{notes}

"""

CHECK_REFINE = """

Checklist from a first look at the photo (the photo wins where they disagree); make sure each item matches:
{checklist}"""

REFINE = """Below the target are two sheets of renders of your current module. Compare them with the target and list to yourself the largest visible differences: shape and proportions, pose or orientation, colors and materials, missing or wrong parts, and sides, back or top that look missing or paper-thin. Then fix them and keep what already matches. Ignore differences caused only by the renders' background, lighting or automatic centering and scaling.
Return the complete improved module (only JavaScript), not a patch.

Current module:
```js
{source}
```"""

# The round-1 winner's refine turn (30b435, team-58f04c's "f1" refine; reports/round1-competitor-analysis.md §3.2): a
# written discrepancy list, then the complete module, from the four front views as separate images. Used when
# Config.refine_style is "step".
REFINE_STEP = (
    "REFINEMENT STEP {step} of {steps}: a chance to improve your module before it is judged. Below are the reference "
    "photo, renders of your current module and its code. The renders were made by the judge's own renderer from the "
    "four front angles the judge compares with the photo first, so every visible difference costs points.\n"
    "1. Compare the renders with the photo and list the concrete discrepancies, most damaging first: pose and "
    "orientation (which face points toward the front cameras; lying, standing, leaning or diagonal; tilt and turn), "
    "overall proportions (width : height : depth) and the sizes and positions of the parts, missing or extra parts "
    "(count every repeated part: legs, wheels, buttons, windows, slats, petals, spokes), colours and materials (hue, "
    "saturation, brightness, transparency, metal or gloss), and framing (the object alone fills the frame as in the "
    "photo: no floor, base, stand or backdrop). Ignore differences caused only by the plain white background and "
    "neutral light of the renders, and by the fit step that re-centres and rescales the object.\n"
    "2. Then write the COMPLETE corrected module that fixes these discrepancies, under the same module contract and "
    "rules. Keep every part that already matches the photo; do not simplify, drop correct detail or start over "
    "unless the object is fundamentally wrong. If nothing needs fixing, return the module unchanged.\n"
    "3. The corrected module must pass the same validator: only the allowed THREE members, THREE passed only in "
    "direct calls of named helpers (never to methods of helper objects), and the limits with a margin: added detail "
    "must keep the total under about 220,000 vertices, 200 draw calls and 4 MiB of texture data (use 512x512 "
    "DataTextures: one 1024x1024 RGBA texture alone fills the 4 MiB).\n"
    "Reply format for this step: first the discrepancy list (plain text, at most 12 short bullets, no code), then "
    "exactly one ```javascript fenced code block that contains the complete module."
)

# The round-1 leader's refine turn (795539, Candidate 2; reports/round1-competitor-analysis.md §3.3): only the front
# sheet, keep what matches and fix only the differences. Used when Config.refine_style or Config.final_style is
# "front"; FRONT_CHECK goes into the first refinement of the picked module when Config.structure_check is on.
REFINE_FRONT = """Attached: (1) the reference photo, (2) a 2x2 sheet of renders of your current module on white: exactly the judge's four cameras: top-left from 30 degrees right of front, top-right from 30 degrees left of front, bottom-left from slightly below the front, bottom-right from above the front.
Compare them with the photo. List to yourself what already matches the photo (keep it unchanged) and the largest visible differences (pose/orientation, shape, proportions, part counts, colors and saturation, labels, missing or wrong parts), then fix only those differences.
{check}Return the complete improved module (only JavaScript).

Current module:
```js
{source}
```"""

FRONT_CHECK = (
    "Before changing anything, go over the photo part by part and check the model against it: the overall width : "
    "height : depth, every part's shape, size and position, and the exact count of every repeated part (legs, "
    "handles, cushions, petals, rings, spokes, buttons). Name the structure that makes the object recognisable (for "
    "example X-shaped folding legs, two moulded side handles, thin double rings, plump rolled arms) and make sure the "
    "model has that structure and not a simpler substitute.\n"
)

REFERENCE_LABEL = "Reference photo of the object:"

RENDERS_LABEL = (
    "Renders of your current module by the judge's renderer ({size} x {size} pixels, white background, neutral "
    "light), in this order: front-left 30 degrees, front-right 30 degrees, front from 15 degrees below, front from "
    "30 degrees above:"
)

CODE_LABEL = "Your current module:"

FRONT_SHEET = (
    "Front sheet: the current module from the four views the judge scores, on white, in a 2x2 grid: top-left "
    "slightly left of the front (camera turned 30 degrees towards +X), top-right slightly right of the front "
    "(30 degrees towards -X), bottom-left the front from slightly below, bottom-right the front from slightly above."
)

SIDE_SHEET = (
    "Side sheet: the same module on mid-gray, in a 2x2 grid: top-left camera on +X, top-right camera behind (-Z), "
    "bottom-left camera on -X, bottom-right camera directly above. The judge rejects a model whose sides, back or "
    "top look missing, paper-thin or unrelated to its front."
)

REPAIR = (
    "Repair this rejected module to satisfy the specification while preserving its reconstruction "
    "of the target. Fix every reported error. Return a complete module, not a patch.\n"
    "Errors:\n{errors}\nRejected source:\n{source}"
)

COMPACT = (
    "Your previous reply ran out of output tokens before the module was complete. Write a more compact "
    "module: reuse helpers and loops, avoid long literal arrays, and keep comments minimal."
)

# Stage S1 of the official judge (judge-service multi_stage.py), with each model shown as its front sheet.
JUDGE_SYSTEM = (
    "You are a specialized 3D model evaluation system.\n"
    "Analyze visual quality and prompt adherence with expert precision.\n"
    "Always respond with valid JSON only."
)

JUDGE_USER = (
    "You see two 3D models rendered from four angles around the front; each model is a 2x2 grid of the same object "
    "(30 degrees to either side, slightly below, above).\n"
    "The reference image shows the target object.\n\n"
    "Which model is a more faithful 3D reproduction of the reference?\n\n"
    "Penalty 0-10:\n"
    "0 = Perfect match to reference\n"
    "3 = Minor issues (slight shape differences, missing small details)\n"
    "5 = Moderate issues (wrong style, significant details missing)\n"
    "7 = Major issues (wrong category but related, e.g. chair vs stool)\n"
    "10 = Completely wrong object\n\n"
    'Output: {"penalty_1": <0-10>, "penalty_2": <0-10>, "issues": "<brief>"}'
)

JUDGE_SCHEMA: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["penalty_1", "penalty_2", "issues"],
    "properties": {
        "penalty_1": {"type": "integer"},
        "penalty_2": {"type": "integer"},
        "issues": {"type": "string"},
    },
}
