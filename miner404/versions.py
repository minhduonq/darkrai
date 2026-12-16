from .pipeline import Draft, StagePlan, Step

ACTIVE_PLAN = StagePlan(
    drafts=(
        # one plain draft: with a single draft the draft select, the critique and the merge do not run
        Draft(start='plain', model='gpt-6.2-sol', effort='high'),
    ),
    steps=(
        Step(rewrites=(('gpt-6.2-sol', 'xhigh'),), focus=('materials', 'shape'), fallback=('gpt-6.2-sol', 'high'), info=('gate',)),
        Step(rewrites=(('gpt-6-astra', 'high'),), focus=('materials', 'shape'), fallback=('gpt-6.2-sol', 'xhigh'), info=('gate',)),
        Step(rewrites=(('gpt-6.2-sol', 'xhigh'),), fallback=('gpt-6.2-sol', 'high'), info=('gate',)),
        Step(rewrites=(('gpt-6.2-sol', 'xhigh'),), fallback=('gpt-6.2-sol', 'high'), info=('gate',)),
        Step(rewrites=(('gpt-6-astra', 'high'),), fallback=('gpt-6.2-sol', 'xhigh'), info=('gate',)),
        Step(rewrites=(('gpt-6.2-sol', 'max'),), fallback=('gpt-6.2-sol', 'xhigh'), info=('gate',), nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.'),
        Step(rewrites=(('gpt-6-astra', 'high'),), fallback=('gpt-6.2-sol', 'xhigh'), info=('gate',), nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.'),
        Step(rewrites=(('gpt-6.2-sol', 'xhigh'),), fallback=('gpt-6.2-sol', 'high'), info=('gate',), nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.'),
        Step(rewrites=(('gpt-6.2-sol', 'xhigh'),), fallback=('gpt-6.2-sol', 'high'), info=('gate',), nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.'),
        Step(rewrites=(('gpt-6.2-sol', 'xhigh'),), fallback=('gpt-6.2-sol', 'high'), info=('gate',), nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.'),
        Step(rewrites=(('gpt-6.2-sol', 'xhigh'),), fallback=('gpt-6.2-sol', 'high'), info=('gate',), nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.'),
        Step(rewrites=(('gpt-6.2-sol', 'xhigh'),), fallback=('gpt-6.2-sol', 'high'), patch=True, info=('gate',), nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.'),
        Step(rewrites=(('gpt-6.2-sol', 'xhigh'),), fallback=('gpt-6.2-sol', 'high'), patch=True, info=('gate',), nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.'),
        # rounds 14-17: four more patch rounds, each kept only if the left front view judges it no worse
        Step(rewrites=(('gpt-6.2-sol', 'xhigh'),), fallback=('gpt-6.2-sol', 'high'), patch=True, info=('gate',), gate_views=1, nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.'),
        Step(rewrites=(('gpt-6.2-sol', 'xhigh'),), fallback=('gpt-6.2-sol', 'high'), patch=True, info=('gate',), gate_views=1, nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.'),
        Step(rewrites=(('gpt-6.2-sol', 'xhigh'),), fallback=('gpt-6.2-sol', 'high'), patch=True, info=('gate',), gate_views=1, nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.'),
        Step(rewrites=(('gpt-6.2-sol', 'xhigh'),), fallback=('gpt-6.2-sol', 'high'), patch=True, info=('gate',), gate_views=1, nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.'),
    ),
    draft_keep=1,
    fill=0.999,
    render_cap=76,
    keep_dark=True,
)


# rounds 3 and 5: a short guide to which differences from the photo matter most
from dataclasses import replace as _replace
from .prompts import PLAYBOOK as _PLAYBOOK
ACTIVE_PLAN = _replace(ACTIVE_PLAN, steps=tuple(_replace(step, nudge=step.nudge + _PLAYBOOK) if index in (2, 4) else step
                                               for index, step in enumerate(ACTIVE_PLAN.steps)))


# rounds 18-19: two more patch rounds after round 17, as rounds 14-17 (detail nudge, left-only gate); each runs only while its
# rewrite and gate ask fit the budget at their worst case with the end reserve and two calls kept (pipeline.run_tail); the
# planner does not see them, so rounds 1-17 are planned and run as before
ACTIVE_PLAN = _replace(ACTIVE_PLAN, tail=(ACTIVE_PLAN.steps[-1],) * 2)


# The round-11 chain holder's plan as submitted (team-15cd7f/proj-d0c673 @2a218518), byte for byte.
HOLDER_PLAN = ACTIVE_PLAN

# Rounds 4 and 5 also get the small-details nudge of rounds 6-17 (2026-12-13): the judge's notes on the round-10 winner's
# lost duels name simplified or missing small details most, and below the full limit rounds 9-17 are the first to be cut.
# Round 5 keeps its PLAYBOOK after the nudge (dropped unless the photo is slant-routed, as before).
_DETAIL_NUDGE = HOLDER_PLAN.steps[5].nudge
assert _DETAIL_NUDGE.startswith(" Before anything else, compare the reference photo") and not HOLDER_PLAN.steps[3].nudge
DETAIL4_PLAN = _replace(HOLDER_PLAN, steps=tuple(_replace(step, nudge=_DETAIL_NUDGE + step.nudge) if index in (3, 4) else step
                                                 for index, step in enumerate(HOLDER_PLAN.steps)))

# DETAIL4_PLAN with the shipped pitch matched to the photo only (2026-12-15): tilt.pitch (8, 15 or 22 degrees when the
# photo shows a low object from above), without the fixed 22-degree low-object tilt where tilt.pitch keeps it level.
DETAIL4_PHOTO_PLAN = _replace(DETAIL4_PLAN, ship_low_tilt=False)

# The PLAYBOOK on every photo in rounds 3 to 7 (upstream: rounds 3 and 5), without its last bullet (2026-12-15). Upstream
# drops it unless the photo is slant-routed: 13 of the 128 round-11 photos, 3 of the 23 the holder lost most. Its bullets
# name the holder's usual losses (parts out of place or off size, deleted parts, simplified patterns, colour shifts), while
# the dropped bullet ("No effect: parts under about 2%") contradicts the judge's notes on those losses (cup holder, side
# buttons, LED strip). Rounds 6 and 7 keep their small-details nudge first.
_PLAYBOOK_SMALL = "\n- No effect: parts under about 2% of the object's size."
assert _PLAYBOOK.endswith(_PLAYBOOK_SMALL)


def _playbook_rounds_3_to_7(plan):
    assert [index for index, step in enumerate(plan.steps) if _PLAYBOOK in step.nudge] == [2, 4]
    return _replace(plan, playbook_all=True, steps=tuple(
        _replace(step, nudge=step.nudge.replace(_PLAYBOOK, "") + _PLAYBOOK[:-len(_PLAYBOOK_SMALL)]) if 2 <= index <= 6 else step
        for index, step in enumerate(plan.steps)))


PLAYBOOK_ALL_PLAN = _playbook_rounds_3_to_7(HOLDER_PLAN)

# The same on DETAIL4_PHOTO_PLAN (2026-12-15, for the submission copy of this tree): rounds 4 to 7 put the small-details
# nudge first, then the PLAYBOOK; round 3 has the PLAYBOOK alone.
DETAIL4_PHOTO_PLAYBOOK_PLAN = _playbook_rounds_3_to_7(DETAIL4_PHOTO_PLAN)

# DETAIL4_PHOTO_PLAN with the cut PLAYBOOK on every photo in every round from round 4 to the last, the two tail rounds
# included, after each round's own nudge; round 3 has none (2026-12-15, A/B against DETAIL4_PHOTO_PLAN on the holder's
# weakest round-11 prompts).
assert [index for index, step in enumerate(DETAIL4_PHOTO_PLAN.steps) if _PLAYBOOK in step.nudge] == [2, 4]
DETAIL4_PHOTO_PLAYBOOK4_PLAN = _replace(DETAIL4_PHOTO_PLAN, playbook_all=True, steps=tuple(
    _replace(step, nudge=step.nudge.replace(_PLAYBOOK, "") + (_PLAYBOOK[:-len(_PLAYBOOK_SMALL)] if index >= 3 else ""))
    for index, step in enumerate(DETAIL4_PHOTO_PLAN.steps)),
    tail=tuple(_replace(step, nudge=step.nudge + _PLAYBOOK[:-len(_PLAYBOOK_SMALL)]) for step in DETAIL4_PHOTO_PLAN.tail))

# The holder's plan with the whole-rewrite rounds' system text asking for the request's own reply format (2026-12-16):
# first the differences found, most damaging first, then the module in one fenced block. Upstream's system text says
# "Return only the JavaScript module", so the request's difference list is never written. Patch rounds, drafts and repairs
# keep their system text.
LIST_FIRST_PLAN = _replace(HOLDER_PLAN, list_first=True)

ACTIVE_PLAN = LIST_FIRST_PLAN
