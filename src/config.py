"""Every tunable knob of the pipeline, in one place.

Change the defaults here (or build another `Config` and pass it to `pipeline.run`).
Everything that affects requests must stay fixed between generation and replay, so
keep it as committed source, never environment variables or wall-clock values.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from renderer_client import RenderOptions

ASTRA = "gpt-6-astra"
SOL = "gpt-6.1-sol"
LUNA = "gpt-6-luna"

Effort = Literal["none", "minimal", "low", "medium", "high", "xhigh"]
Detail = Literal["low", "high", "auto"]


@dataclass(frozen=True)
class Role:
    """One kind of model call: which model, how hard it thinks and how much it may write."""

    model: str
    effort: Effort = "medium"
    max_output_tokens: int = 32768
    detail: Detail = "high"
    # Construction strategy appended to a draft's request; empty for refinements and repairs.
    strategy: str = ""


DIRECT = "Strategy: model each part directly at its final position and size."
BLOCKOUT = (
    "Strategy: first block out the whole silhouette with coarse shapes and check the proportions against the "
    "target, then refine each block into its detailed shape without changing the proportions."
)
HIERARCHY = (
    "Strategy: build sub-assemblies as named Groups positioned relative to their parent part; write small helper "
    "functions for repeated or mirrored parts and reuse geometries and materials."
)
STRATEGIES = ("", DIRECT, BLOCKOUT, HIERARCHY)


@dataclass(frozen=True)
class Config:
    # Before the drafts, one call writes notes on the photo (view, proportions, parts with counts and hex colours) and
    # a checklist; the notes go into every draft request and the checklist into every refinement, as in the round-0
    # leader's round-1 entries (d872de's plan step). None: no plan call.
    planner: Role | None = None
    # Stage 0: one independent chain per entry (at most 8), each with its own construction strategy.
    # On the 15 round-0 images (GLM judge), four chains scored +33% against the round-0 leader and two chains +7%:
    # which chain is best varies by prompt, so more chains give the bracket better candidates.
    drafts: tuple[Role, ...] = tuple(Role(SOL, "high", strategy=strategy) for strategy in STRATEGIES)
    # Refinement rounds; in each round every surviving chain refines its own current module once.
    refine_rounds: tuple[Role, ...] = (Role(SOL, "high"), Role(SOL, "high"))
    # "sheets": the round-0 leader's refine turn with the front and side sheets (prompts.REFINE). "step": the round-1
    # winner's turn (prompts.REFINE_STEP), a written discrepancy list from the four front views as separate images.
    # "front": the round-1 leader's turn (prompts.REFINE_FRONT), the front sheet only, fixing only the differences.
    refine_style: Literal["sheets", "step", "front"] = "sheets"
    # The refine turn of final_refines; None: refine_style. With structure_check, the first final refinement also
    # checks the object's recognisable structure and part counts (prompts.FRONT_CHECK, the round-1 leader's first
    # refinement of the picked module; only with the "front" turn).
    final_style: Literal["sheets", "step", "front"] | None = None
    structure_check: bool = False
    # Refinements of the bracket winner after the pick, in order; a valid refinement always replaces it. Off: in
    # round 1, two teams each measured about +14 points for one more refinement of the picked module, but here three
    # Sol-high refinements made it worse. On the 15 round-0 images (GLM, same chains and pick), the unrefined winner
    # beat the winner after 1, 2 and 3 more refinements 13-2 (30 draws), and the margin against the round-0 leader
    # fell from +33% to +33%, +13% and 0%.
    final_refines: tuple[Role, ...] = ()
    # Duel each refinement against its parent before it replaces it. Off: a valid refinement always replaces its
    # parent (the round-0 leader's rule). On the round-0 images the gated four-chain run (34 calls) scored +7%
    # against the leader with GLM and the ungated one (about 18 calls) +33%.
    gate_refinements: bool = False
    # Called with the source and checker errors when a candidate is rejected, and for the
    # compact retry after a truncated reply.
    repairer: Role = Role(SOL)
    repair_attempts: int = 1
    # Retry once with a "be compact" hint when a reply hits max_output_tokens.
    retry_truncated: bool = True
    # Stage-1 penalties for duels, both seat orders: the final bracket and, when on, the refinement gates.
    judge: Role = Role(SOL, "low", max_output_tokens=1024)
    # With the gate on, a refinement replaces its parent unless the parent wins the duel outright; a draw keeps
    # the refinement.
    keep_refinement_on_draw: bool = True
    # Tilt objects lying flat 15 degrees towards the front cameras in the returned module only.
    tilt_flat: bool = True
    # Judge the bracket on front views of the modules as they would be returned, with the flat-object tilt, as the
    # official judge sees them (795539's selector renders the final module); refinements still see untilted previews.
    bracket_tilt: bool = False
    # The four near-front views the official judge scores in Stage 1 (judge-service S1_ANGLES), on white.
    # This render validates every candidate, is what the judge here compares, and is shown to refinements.
    front_preview: RenderOptions = field(
        default_factory=lambda: RenderOptions(
            thetas=(30.0, 330.0, 0.0, 0.0), phis=(0.0, 0.0, 15.0, -30.0), bg_color="ffffff", lighting="neutral"
        )
    )
    # +X, back, -X and top on gray, shown to refinements so they also see what the side guard checks.
    side_preview: RenderOptions = field(
        default_factory=lambda: RenderOptions(
            thetas=(90.0, 180.0, 270.0, 0.0), phis=(0.0, 0.0, 0.0, -90.0), bg_color="808080", lighting="neutral"
        )
    )
    # Self-imposed limits, kept under the official 5,000,000 credits / 60 calls per prompt. Reservations hold the
    # worst case of every call before it starts, so spending can reach these caps but never pass them.
    credit_cap: int = 4_950_000
    call_cap: int = 58
    # Conservative token estimate per input image, used to reserve worst-case credits.
    image_tokens: int = 2000
    # Return a simple coloured box instead of None when no candidate survives.
    placeholder: bool = True

    def __post_init__(self) -> None:
        if not 0 < len(self.drafts) <= 8:
            raise ValueError("Between 1 and 8 drafts")
        if not 0 <= self.repair_attempts <= 8:
            raise ValueError("repair_attempts must be 0 to 8")
        if len(self.refine_rounds) > 8:
            raise ValueError("At most 8 refinement rounds")
        if len(self.final_refines) > 4:
            raise ValueError("At most 4 final refinements")


DEFAULT = Config()
