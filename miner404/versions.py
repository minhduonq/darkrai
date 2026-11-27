"""The plan this submission runs."""

from __future__ import annotations

from dataclasses import replace

from . import prompts
from .pipeline import Draft, StagePlan, Step

# Six Sol drafts, a critique and a merge, then eleven gated rewrites on one lineage; the finished module is only baked and
# fitted (centered, one uniform scale). The output rules of 2026-11-20: the object keeps the orientation the model gives it
# (its normal orientation, front toward +Z; a flat object stands facing +Z), and nothing turns, moves or rescales it.
COMPLIANT_PLAN = StagePlan(drafts=(Draft(start='plain', model='gpt-6.1-sol', effort='high'), Draft(start='proportions', model='gpt-6.1-sol', effort='high'), Draft(start='plain', model='gpt-6.1-sol', effort='high'), Draft(start='proportions', model='gpt-6.1-sol', effort='high'), Draft(start='plain', model='gpt-6.1-sol', effort='high'), Draft(start='proportions', model='gpt-6.1-sol', effort='high')), steps=(Step(rewrites=(('gpt-6.1-sol', 'xhigh'),), lineage=(), keep=0, focus=('materials', 'shape'), each_lineage=True, fallback=None, tie_parent=False, feed_fixes=False, feed_history=False, feed_diffs=False, patch=False, merge=False, judge_pick=True, nudge='', gate_notes=False, part_memory=False), Step(rewrites=(('gpt-6-astra', 'high'),), lineage=(), keep=0, focus=('materials', 'shape'), each_lineage=True, fallback=None, tie_parent=False, feed_fixes=False, feed_history=False, feed_diffs=False, patch=False, merge=False, judge_pick=True, nudge='', gate_notes=False, part_memory=False), Step(rewrites=(('gpt-6.1-sol', 'xhigh'),), lineage=(), keep=0, focus=(), each_lineage=True, fallback=('gpt-6.1-sol', 'high'), tie_parent=False, feed_fixes=False, feed_history=False, feed_diffs=False, patch=False, merge=False, judge_pick=True, nudge='', gate_notes=False, part_memory=False), Step(rewrites=(('gpt-6.1-sol', 'xhigh'),), lineage=(), keep=0, focus=(), each_lineage=True, fallback=('gpt-6.1-sol', 'high'), tie_parent=False, feed_fixes=False, feed_history=False, feed_diffs=False, patch=False, merge=False, judge_pick=True, nudge='', gate_notes=False, part_memory=False), Step(rewrites=(('gpt-6-astra', 'high'),), lineage=(), keep=0, focus=(), each_lineage=True, fallback=None, tie_parent=False, feed_fixes=False, feed_history=False, feed_diffs=False, patch=False, merge=False, judge_pick=True, nudge='', gate_notes=False, part_memory=False), Step(rewrites=(('gpt-6.1-sol', 'xhigh'),), lineage=(), keep=0, focus=(), each_lineage=True, fallback=('gpt-6.1-sol', 'high'), tie_parent=False, feed_fixes=False, feed_history=False, feed_diffs=False, patch=False, merge=False, judge_pick=True, nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.', gate_notes=False, part_memory=False), Step(rewrites=(('gpt-6.1-sol', 'xhigh'),), lineage=(), keep=0, focus=(), each_lineage=True, fallback=('gpt-6.1-sol', 'high'), tie_parent=False, feed_fixes=False, feed_history=False, feed_diffs=False, patch=False, merge=False, judge_pick=True, nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.', gate_notes=False, part_memory=False), Step(rewrites=(('gpt-6.1-sol', 'xhigh'),), lineage=(), keep=0, focus=(), each_lineage=True, fallback=('gpt-6.1-sol', 'high'), tie_parent=False, feed_fixes=False, feed_history=False, feed_diffs=False, patch=False, merge=False, judge_pick=True, nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.', gate_notes=False, part_memory=False), Step(rewrites=(('gpt-6.1-sol', 'xhigh'),), lineage=(), keep=0, focus=(), each_lineage=True, fallback=('gpt-6.1-sol', 'high'), tie_parent=False, feed_fixes=False, feed_history=False, feed_diffs=False, patch=False, merge=False, judge_pick=True, nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.', gate_notes=False, part_memory=False), Step(rewrites=(('gpt-6.1-sol', 'xhigh'),), lineage=(), keep=0, focus=(), each_lineage=True, fallback=('gpt-6.1-sol', 'high'), tie_parent=False, feed_fixes=False, feed_history=False, feed_diffs=False, patch=False, merge=False, judge_pick=True, nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.', gate_notes=False, part_memory=False), Step(rewrites=(('gpt-6.1-sol', 'xhigh'),), lineage=(), keep=0, focus=(), each_lineage=True, fallback=('gpt-6.1-sol', 'high'), tie_parent=False, feed_fixes=False, feed_history=False, feed_diffs=True, patch=True, merge=False, judge_pick=True, nudge=' Before anything else, compare the reference photo with the current model for small visible details that the model leaves out or simplifies, and add or sharpen the most visible of them, keeping the overall shape, proportions, pose and colours as they are.', gate_notes=False, part_memory=False)), draft_keep=1, draft_each_start=True, fill=0.99, outline_fit=False, check=False, budget_plan=False, plan_rounds=0, astra_last=False, replan=False, merge_pick=True, outline_fit_last=True, post_pick_effort='xhigh', post_pick_steps=0)
# COMPLIANT_PLAN is the 2026-11-20 compliant plan (ACTIVE_PLAN until 2026-11-24); smoke baseline
# outputs/r6-compliant-baseline/smoke_ACTIVE.json.


# Variants of COMPLIANT_PLAN from the detail-focus research (2026-11-19). Each changes one thing behind
# its own flag; DETAIL_PLAN has all four. No variant adds a call or a request id.


def _each_step(plan: StagePlan, change) -> StagePlan:
    """The plan with change(step) applied to every step."""
    return replace(plan, steps=tuple(change(step) for step in plan.steps))


def _gate_notes(step: Step) -> Step:
    """Every rewrite gets the judge's notes from its lineage's last gate (prompts.GATE_NOTES_REJECTED / _KEPT)."""
    return replace(step, gate_notes=True)


def _open_focus(step: Step) -> Step:
    """Steps 1-2 keep the materials focus without "Keep the geometry as it is" (prompts.REWRITE_FOCUS["materials_open"])."""
    return replace(step, focus=tuple("materials_open" if focus == "materials" else focus for focus in step.focus))


def _geometry_nudge(step: Step) -> Step:
    """Steps 6-11: prompts.GEOMETRY_NUDGE (separate parts, counts, rims, undersides) instead of the small-details nudge."""
    return replace(step, nudge=prompts.GEOMETRY_NUDGE) if step.nudge else step


def _part_memory(step: Step) -> Step:
    """The last step's diff memory names the functions earlier rewrites changed (prompts.PARTS_BLOCK)."""
    return replace(step, part_memory=True) if step.feed_diffs else step


GATE_NOTES_PLAN = _each_step(COMPLIANT_PLAN, _gate_notes)
OPEN_FOCUS_PLAN = _each_step(COMPLIANT_PLAN, _open_focus)
GEOMETRY_NUDGE_PLAN = _each_step(COMPLIANT_PLAN, _geometry_nudge)
PART_MEMORY_PLAN = _each_step(COMPLIANT_PLAN, _part_memory)
DETAIL_PLAN = _each_step(COMPLIANT_PLAN, lambda step: _part_memory(_geometry_nudge(_open_focus(_gate_notes(step)))))

# Round 7 (2026-11-24): COMPLIANT_PLAN with three changes taken from the round-6 winner (team-7b04d7/proj-3e4fb7):
# every rewrite gets its lineage's last gate notes (GATE_NOTES_PLAN), each merged draft gets its own notes before the merge
# (StagePlan.draft_notes, ids 9401-9403), and the finished module is fitted to 0.999 with the bake's matrix reset
# (StagePlan.matrix_reset). Not judged before submission.
R7_PLAN = replace(GATE_NOTES_PLAN, fill=0.999, draft_notes=True, matrix_reset=True)

# R7_PLAN plus three safeguards (2026-11-25), taken from round-7 entries of other teams and not judged yet:
# - unstretch: the shipped module may not scale the whole object non-uniformly (the round-6 audit removed entries for
#   that); two rewrites move the stretch into the parts (ids 9790, 9791), else the latest clean ancestor is shipped;
# - merge_views: the merge call sees the renders of the drafts it merges (prompts.MERGE_PICK_SEEN);
# - merge_gate: the merged draft replaces the pick only if judge_pick keeps it (ids 9420, 9421).
R7B_PLAN = replace(R7_PLAN, unstretch=True, merge_views=True, merge_gate=True)
# The drafts, the merge and its gate only, no rewrite steps: a cheap run to compare the merge gate with GLM.
MERGE_PROBE_PLAN = replace(R7B_PLAN, steps=())
# R7B_PLAN with the text read-out (StagePlan.text_readout, id 9985): the photo's visible text, letter by letter, in every
# module-writing system text. Seen in several round-7 entries. GLM on 10 prompts with text against R7B_PLAN: +0.4
# (5 wins, 1 loss, 4 draws), within run noise.
READOUT_PLAN = replace(R7B_PLAN, text_readout=True)
READOUT_PROBE_PLAN = replace(MERGE_PROBE_PLAN, text_readout=True)


def _all_sol(plan: StagePlan) -> StagePlan:
    """The plan with its drafts at Sol xhigh and its two Astra steps on Sol: the first at xhigh, the second at effort max
    (cap 64k), each falling back one effort level when it does not fit the budget."""
    drafts = tuple(replace(draft, effort="xhigh") for draft in plan.drafts)
    steps, astra = list(plan.steps), [i for i, step in enumerate(plan.steps) if step.rewrites[0][0] == "gpt-6-astra"]
    assert len(astra) == 2, astra
    for index, (effort, fallback) in zip(astra, (("xhigh", "high"), ("max", "xhigh")), strict=True):
        steps[index] = replace(steps[index], rewrites=(("gpt-6.1-sol", effort),), fallback=("gpt-6.1-sol", fallback))
    return replace(plan, drafts=drafts, steps=tuple(steps))


# R7B_PLAN on Sol only (2026-11-26), as most round-7 entries of other teams run it: six Sol xhigh drafts (one entry measured
# 13 wins, 6 losses, 9 draws on 28 prompts against Sol high drafts), and the two Astra steps on Sol xhigh and Sol max
# (an Astra step cost about 2.4 times a Sol xhigh one, with no gain seen at the gate). GLM on 20 prompts against R7B_PLAN:
# +0.30 (10 wins, 4 losses, 6 draws), within run noise but positive on both halves of the set, for 3% more credits.
# ACTIVE_PLAN since 2026-11-27; smoke baseline outputs/r7-allsol-baseline/smoke_ACTIVE.json.
ALL_SOL_PLAN = _all_sol(R7B_PLAN)
ACTIVE_PLAN = ALL_SOL_PLAN
