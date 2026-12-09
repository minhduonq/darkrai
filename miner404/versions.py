from dataclasses import replace

from .pipeline import Draft, StagePlan, Step
from .prompts import PLAYBOOK

_CHAIN = StagePlan(
    drafts=(
        Draft(start='plain', model='gpt-6.1-sol', effort='high'),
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
        Step(rewrites=(('gpt-6.1-sol', 'xhigh'),), fallback=('gpt-6.1-sol', 'high'), patch=True, info=('gate',), gate_views=1, nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.'),
        Step(rewrites=(('gpt-6.1-sol', 'xhigh'),), fallback=('gpt-6.1-sol', 'high'), patch=True, info=('gate',), gate_views=1, nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.'),
        Step(rewrites=(('gpt-6.1-sol', 'xhigh'),), fallback=('gpt-6.1-sol', 'high'), patch=True, info=('gate',), gate_views=1, nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.'),
        Step(rewrites=(('gpt-6.1-sol', 'xhigh'),), fallback=('gpt-6.1-sol', 'high'), patch=True, info=('gate',), gate_views=1, nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.'),
    ),
    draft_keep=1,
    fill=0.999,
    render_cap=76,
    keep_dark=True,
)

# The third and the fifth rewrite also get the viewer's order of importance (prompts.PLAYBOOK).
# HOLDER_PLAN is the round-9 winner team-59d586/proj-6d46ba @8bd330b1 as submitted (its ACTIVE_PLAN).
HOLDER_PLAN = replace(_CHAIN, steps=tuple(replace(step, nudge=step.nudge + PLAYBOOK) if index in (2, 4) else step
                                          for index, step in enumerate(_CHAIN.steps)))

# Local experiment: steps 8-11 send SEARCH/REPLACE patches instead of full rewrites (same model, effort, nudge and two-view
# gate), and two more patch steps like step 17 (one-view gate) use the credits this saves. Request ids of the extra steps:
# 1800/1900, gates 9180/9190.
PATCH8_PLAN = replace(HOLDER_PLAN, steps=tuple(replace(step, patch=True) if index in (7, 8, 9, 10) else step
                                               for index, step in enumerate(HOLDER_PLAN.steps)) + (HOLDER_PLAN.steps[16],) * 2)

# Round 10 ($3 per prompt; pricing.json credits_per_prompt 3,000,000): no Astra and no Sol max. Steps 1-5 are full Sol xhigh
# rewrites that fit_rest never lowers (fit_keep=5); steps 6-17 send SEARCH/REPLACE patches at Sol high. Focus, nudges
# (PLAYBOOK on steps 3 and 5), gates (one view on steps 14-17) and request ids are HOLDER_PLAN's.
BUDGET3_PLAN = replace(HOLDER_PLAN, fit_keep=5, steps=tuple(
    replace(step, rewrites=(('gpt-6.1-sol', 'xhigh'),), fallback=('gpt-6.1-sol', 'high')) if index < 5
    else replace(step, rewrites=(('gpt-6.1-sol', 'high'),), fallback=None, patch=True)
    for index, step in enumerate(HOLDER_PLAN.steps)))

# BUDGET3_PLAN with every gpt-6.1-sol call sent to gpt-6.2-sol (same price per token; the budget still prices 6.1-sol),
# and the stray second ======= line that gpt-6.2-sol writes in some patch blocks dropped.
BUDGET3_SOL62_PLAN = replace(BUDGET3_PLAN, send_as=(('gpt-6.1-sol', 'gpt-6.2-sol'),), patch_trim_separator=True)

# Tighter reservations: patch rewrites capped at 16384 output tokens and gate asks at 4096 (each reserves exactly its cap;
# the largest seen were about 12k and 1.4k), so only calls that keep a reservation below their cap (draft, steps 1-5,
# repairs, stretch guard: at most 88k over) can pass it, and 3.5% of the limit (105k) is kept back instead of 6%.
BUDGET3_TIGHT_PLAN = replace(BUDGET3_PLAN, patch_cap=16384, gate_cap=4096, safety=0.035)
BUDGET3_SOL62_TIGHT_PLAN = replace(BUDGET3_SOL62_PLAN, patch_cap=16384, gate_cap=4096, safety=0.035)

# The tight plans, and a patch step that no longer fits at 16384 is sent with the largest cap that does, down to 8192 (a
# reply cut there is no candidate: the parent stays, as when the step is skipped).
BUDGET3_FIT_PLAN = replace(BUDGET3_TIGHT_PLAN, patch_fit_floor=8192)
BUDGET3_SOL62_FIT_PLAN = replace(BUDGET3_SOL62_TIGHT_PLAN, patch_fit_floor=8192)

ACTIVE_PLAN = BUDGET3_SOL62_TIGHT_PLAN
