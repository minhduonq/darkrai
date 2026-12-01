from dataclasses import replace

from .pipeline import Draft, StagePlan, Step

# The round-7 winner as submitted (team-e4452c/proj-6060c4 @a64d02af, +0.234 against the defender on 128 prompts; the
# code base since 2026-12-01): six Sol high drafts, 13 gated steps X A X X A M A X X X X Xp Xp with the round planner
# (fit_rest) before every step from the second. In its official run only 0.76 of the 3 Astra steps per prompt stayed on Astra.
LEADER_PLAN = StagePlan(
    drafts=(
        Draft(start='plain', model='gpt-6.1-sol', effort='high'),
        Draft(start='proportions', model='gpt-6.1-sol', effort='high'),
        Draft(start='plain', model='gpt-6.1-sol', effort='high'),
        Draft(start='proportions', model='gpt-6.1-sol', effort='high'),
        Draft(start='plain', model='gpt-6.1-sol', effort='high'),
        Draft(start='proportions', model='gpt-6.1-sol', effort='high'),
    ),
    steps=(
        Step(rewrites=(('gpt-6.1-sol', 'xhigh'),), focus=('materials', 'shape'), fallback=('gpt-6.1-sol', 'high'), info=('gate',)),
        Step(rewrites=(('gpt-6-astra', 'high'),), focus=('materials', 'shape'), fallback=('gpt-6.1-sol', 'xhigh'), info=('gate',)),
        Step(rewrites=(('gpt-6.1-sol', 'xhigh'),), fallback=('gpt-6.1-sol', 'high'), info=('gate',)),
        Step(rewrites=(('gpt-6.1-sol', 'xhigh'),), fallback=('gpt-6.1-sol', 'high'), info=('gate',)),
        Step(rewrites=(('gpt-6-astra', 'high'),), fallback=('gpt-6.1-sol', 'xhigh'), info=('gate',)),
        Step(rewrites=(('gpt-6.1-sol', 'max'),), fallback=('gpt-6.1-sol', 'xhigh'), info=('gate',), nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.'),
        Step(rewrites=(('gpt-6-astra', 'high'),), fallback=('gpt-6.1-sol', 'xhigh'), info=('gate',), nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.'),
        Step(rewrites=(('gpt-6.1-sol', 'xhigh'),), fallback=('gpt-6.1-sol', 'high'), info=('gate',), nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.'),
        Step(rewrites=(('gpt-6.1-sol', 'xhigh'),), fallback=('gpt-6.1-sol', 'high'), info=('gate',), nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.'),
        Step(rewrites=(('gpt-6.1-sol', 'xhigh'),), fallback=('gpt-6.1-sol', 'high'), info=('gate',), nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.'),
        Step(rewrites=(('gpt-6.1-sol', 'xhigh'),), fallback=('gpt-6.1-sol', 'high'), info=('gate',), nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.'),
        Step(rewrites=(('gpt-6.1-sol', 'xhigh'),), fallback=('gpt-6.1-sol', 'high'), patch=True, info=('gate',), nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.'),
        Step(rewrites=(('gpt-6.1-sol', 'xhigh'),), fallback=('gpt-6.1-sol', 'high'), patch=True, info=('gate',), nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.'),
    ),
    draft_keep=1,
    fill=0.999,
    render_cap=76,
    keep_dark=True,
)


def _all_sol(plan: StagePlan, drafts: bool = True) -> StagePlan:
    """The plan without Astra: every Astra step becomes a Sol xhigh step that falls back to Sol high, and with `drafts` the
    drafts run at Sol xhigh instead of Sol high. The round planner still lowers xhigh steps to high when the rest does not fit."""
    astra = [i for i, step in enumerate(plan.steps) if step.rewrites[0][0] == "gpt-6-astra"]
    assert len(astra) == 3, astra
    steps = tuple(replace(step, rewrites=(("gpt-6.1-sol", "xhigh"),), fallback=("gpt-6.1-sol", "high")) if i in astra else step
                  for i, step in enumerate(plan.steps))
    return replace(plan, steps=steps,
                   drafts=tuple(replace(draft, effort="xhigh") for draft in plan.drafts) if drafts else plan.drafts)


# LEADER_PLAN on Sol only (2026-12-01), our earlier code's all-Sol change moved onto this code base: six Sol xhigh drafts and
# the three Astra steps on Sol xhigh (X X X X X M X X X X X Xp Xp). On the earlier base the same change scored +0.30 on 20
# prompts (10 wins, 4 losses, 6 draws) against the Astra plan with Sol high drafts. ACTIVE_PLAN; not judged on this base.
ALL_SOL_PLAN = _all_sol(LEADER_PLAN)
# The steps on Sol only but the drafts left at Sol high: to tell the two halves of ALL_SOL_PLAN apart.
SOL_STEPS_PLAN = _all_sol(LEADER_PLAN, drafts=False)
# ALL_SOL_PLAN with the flat-lying bullet (2026-12-01, user request): the photo-pose text of our earlier code base, which
# scored +0.67 (9-1-2) against its canonical pose on 12 prompts; the rest of that text is already this base's pose rule.
# ACTIVE_PLAN; not judged on this base.
FLAT_EDGE_PLAN = replace(ALL_SOL_PLAN, flat_on_edge=True)
ACTIVE_PLAN = FLAT_EDGE_PLAN
