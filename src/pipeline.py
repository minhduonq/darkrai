"""Chains of draft → refinements, a bracket of mirrored Stage-1 duels to pick the chain, then refinements of the winner.

From the round-0 leader (reports/round0-competitor-analysis.md): every chain refines its own module on renders of the
judge's views, a valid refinement replaces its parent, the generator asks for a detailed module, the asset is fitted
at 0.99 and a flat object is tilted towards the front cameras in the returned module. From 3d-gen-api: chains with
different construction strategies, a bracket of duels to pick the chain and, optionally (Config.gate_refinements), a
mirrored duel before a refinement replaces its parent. From the round-1 leaders (reports/round1-competitor-analysis.md),
all optional: more refinements of the picked module (Config.final_refines), a plan call whose notes guide the drafts
and refinements (Config.planner) and a bracket judged on the modules as returned (Config.bracket_tilt).

Replay determinism rules followed here:
- request IDs come from (stage, slot, attempt), never from completion order;
- budget is reserved per slot at stage boundaries, so admission never depends on timing;
- shuffles are seeded from the round seed, the image hash and the stage.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import math
import random
import re
from dataclasses import dataclass, replace
from fractions import Fraction
from typing import TYPE_CHECKING

from renderer_client import RenderOptions, RenderRejected

from . import judge, prompts
from .budget import Ledger, OverBudget, Reservation
from .config import DEFAULT, Config, Role
from .js import extract, normalize, placeholder, precheck
from .session import CallFailed, Session, text

if TYPE_CHECKING:
    from witness_client import AsyncWitnessClient

logger = logging.getLogger(__name__)
JUDGE_FAILURES = (CallFailed, OverBudget, ValueError, KeyError, TypeError)
GATE_STAGE = 50  # the gate duels of refinement round r use stage GATE_STAGE + r
BRACKET_STAGE = 90  # bracket round k uses stage BRACKET_STAGE + k
FINAL_STAGE = 95  # refinement k of the bracket winner uses stage FINAL_STAGE + k
PLAN_STAGE = 89  # the plan call (Config.planner) runs before the drafts
MAX_ERROR_CHARS = 4000
PLAN_CHARS = 2500
CHECK_ITEMS = 7
CHECK_ITEM = re.compile(r"\s*(?:[-*•]|\d+[.)])\s+(.+)")


@dataclass(frozen=True)
class Candidate:
    raw: str  # what the model wrote; shown back to the model when refining
    source: str  # normalized module that was rendered
    front: bytes  # Config.front_preview: the judge's near-front views on white
    sides: bytes  # Config.side_preview: +X, back, -X and top on gray


def request_id(stage: int, slot: int, attempt: int) -> int:
    return 1 + stage * 100 + slot * 10 + attempt


async def run(
    image: bytes,
    seed: int,
    witness: AsyncWitnessClient,
    config: Config = DEFAULT,
) -> str | None:
    digest = hashlib.sha256(image).hexdigest()
    session = Session(witness, config, Ledger(config.credit_cap, config.call_cap), digest[:12])
    pipeline = Pipeline(session, image, seed, digest)

    duels = len(config.drafts) - 1
    bracket = pipeline.ledger.reserve(pipeline.duel_worst() * duels, 2 * duels)
    if config.planner is not None:
        await pipeline.plan(config.planner)
    chains = await pipeline.stage(0, [(slot, role, None) for slot, role in enumerate(config.drafts)])
    for number, role in enumerate(config.refine_rounds, start=1):
        chains = await pipeline.refine(number, role, chains)
    if bracket is not None:
        pipeline.ledger.release(bracket)

    finalists = [chain for chain in chains if chain is not None]
    if not finalists:
        logger.warning("%s | no valid draft", session.tag)
        return fallback(image) if config.placeholder else None
    winner = await pipeline.bracket(finalists)
    for number, role in enumerate(config.final_refines):
        winner = await pipeline.polish(number, role, winner)
    logger.info("%s | done: %s", session.tag, session.ledger)
    return normalize(winner.raw, tilt=config.tilt_flat)


class Pipeline:
    def __init__(self, session: Session, image: bytes, seed: int, digest: str) -> None:
        self.session = session
        self.config = session.config
        self.ledger = session.ledger
        self.image = image
        self.seed = seed
        self.digest = digest
        self.notes = ""  # Config.planner's notes for the draft requests
        self.checklist = ""  # and their checklist for the refinement requests

    # Budget planning -------------------------------------------------------------------

    def slot_calls(self) -> int:
        return 1 + self.config.repair_attempts + int(self.config.retry_truncated)

    def style(self, stage: int) -> str:
        """The refine turn of a stage: Config.final_style for the refinements of the picked module, if set."""
        if stage >= FINAL_STAGE and self.config.final_style is not None:
            return self.config.final_style
        return self.config.refine_style

    def slot_worst(self, role: Role, parent: Candidate | None, stage: int) -> Fraction:
        """Worst case of the first call plus one repair. Further follow-ups only run on what the
        slot's own earlier calls left unspent, so admission never depends on other slots' timing."""
        chars = len(prompts.GENERATOR) + len(prompts.DRAFT) + len(role.strategy) + len(prompts.COMPACT)
        if self.notes:
            chars += len(prompts.PLAN_NOTES) + len(self.notes) + len(prompts.CHECK_REFINE) + len(self.checklist)
        images = 1
        style = self.style(stage)
        if parent is not None and style == "step":
            chars += len(prompts.REFINE_STEP) + len(prompts.REFERENCE_LABEL) + len(prompts.RENDERS_LABEL)
            chars += len(prompts.CODE_LABEL) + len(parent.raw) + 32
            images += len(self.config.front_preview.thetas)
        elif parent is not None and style == "front":
            chars += len(prompts.REFINE_FRONT) + len(prompts.FRONT_CHECK) + len(parent.raw)
            images += 1
        elif parent is not None:
            chars += len(prompts.REFINE) + len(prompts.FRONT_SHEET) + len(prompts.SIDE_SHEET) + len(parent.raw)
            images += 2
        first = self.session.worst_for(role, text_chars=chars, images=images)
        if self.slot_calls() == 1:
            return first
        repair_chars = len(prompts.GENERATOR) + len(prompts.DRAFT) + len(prompts.REPAIR) + MAX_ERROR_CHARS
        repair_chars += role.max_output_tokens * 4 + 8192
        return first + self.session.worst_for(self.config.repairer, text_chars=repair_chars, images=1)

    def duel_content(self, first: bytes, second: bytes) -> list[dict[str, str]]:
        session, role = self.session, self.config.judge
        return [
            text("Reference image (target object):"),
            session.image(self.image, role),
            text("3D model 1:"),
            session.image(first, role),
            text("3D model 2:"),
            session.image(second, role),
            text(prompts.JUDGE_USER),
        ]

    def duel_worst(self) -> Fraction:
        """Both seat orders of one duel."""
        one = self.session.worst_case(self.config.judge, self.duel_content(b"", b""), prompts.JUDGE_SYSTEM)
        return 2 * one

    # Stages ----------------------------------------------------------------------------

    async def stage(self, number: int, jobs: list[tuple[int, Role, Candidate | None]]) -> list[Candidate | None]:
        """Run one call per (slot, role, parent) concurrently; the result lines up with `jobs`, None where a slot
        was not admitted by the budget or produced no valid module."""
        reservations: list[Reservation] = []
        admitted: list[bool] = []
        calls = []
        for slot, role, parent in jobs:
            reservation = self.ledger.reserve(self.slot_worst(role, parent, number), self.slot_calls())
            admitted.append(reservation is not None)
            if reservation is None:
                logger.info("%s | stage %d: budget leaves no call for slot %d", self.session.tag, number, slot)
                continue
            reservations.append(reservation)
            calls.append(self.candidate(number, slot, role, reservation, parent))
        results = iter(await asyncio.gather(*calls))
        self.ledger.release(*reservations)
        return [next(results) if ok else None for ok in admitted]

    async def refine(self, number: int, role: Role, chains: list[Candidate | None]) -> list[Candidate | None]:
        """Every live chain refines its module once. Ungated, a valid refinement replaces its parent; gated, it
        replaces its parent unless the parent wins their duel."""
        live = [slot for slot, chain in enumerate(chains) if chain is not None]
        if not live:
            return chains
        parents = {slot: chain for slot, chain in enumerate(chains) if chain is not None}
        if not self.config.gate_refinements:
            children = await self.stage(number, [(slot, role, parents[slot]) for slot in live])
            result = list(chains)
            for slot, child in zip(live, children, strict=True):
                logger.info(
                    "%s | round %d chain %d: %s",
                    self.session.tag,
                    number,
                    slot,
                    "refinement kept" if child is not None else "no valid refinement, parent kept",
                )
                if child is not None:
                    result[slot] = child
            return result
        gate = self.ledger.reserve(self.duel_worst() * len(live), 2 * len(live))
        if gate is None:
            logger.info("%s | round %d: budget leaves no gate", self.session.tag, number)
            return chains
        children = await self.stage(number, [(slot, role, parents[slot]) for slot in live])
        contested = [(slot, child) for slot, child in zip(live, children, strict=True) if child is not None]
        verdicts = await self.duels(GATE_STAGE + number, [(parents[slot], child) for slot, child in contested], gate)
        self.ledger.release(gate)
        result = list(chains)
        for (slot, child), verdict in zip(contested, verdicts, strict=True):
            keep = verdict.winner == 1 or (verdict.winner is None and self.config.keep_refinement_on_draw)
            logger.info(
                "%s | round %d chain %d: %s %s (%s)",
                self.session.tag,
                number,
                slot,
                "refinement kept" if keep else "parent kept",
                verdict.penalties,
                verdict.reason[:160],
            )
            if keep:
                result[slot] = child
        return result

    def refine_step(self, stage: int) -> tuple[int, int]:
        """(k, n) for "REFINEMENT STEP k of n": the chain rounds first, then the final refinements."""
        rounds, steps = len(self.config.refine_rounds), len(self.config.refine_rounds) + len(self.config.final_refines)
        return (stage if stage <= rounds else rounds + stage - FINAL_STAGE + 1), steps

    async def candidate(
        self,
        stage: int,
        slot: int,
        role: Role,
        reservation: Reservation,
        parent: Candidate | None,
    ) -> Candidate | None:
        session, config = self.session, self.config
        check = prompts.CHECK_REFINE.format(checklist=self.checklist) if self.checklist else ""
        if parent is None:
            request = prompts.DRAFT + ("\n" + role.strategy if role.strategy else "")
            if self.notes:
                request = prompts.PLAN_NOTES.format(notes=self.notes) + request
            content = [text(request), session.image(self.image, role)]
        elif self.style(stage) == "front":
            first = config.structure_check and stage == FINAL_STAGE
            request = prompts.REFINE_FRONT.format(check=prompts.FRONT_CHECK if first else "", source=parent.raw)
            content = [text(request + check), session.image(self.image, role), session.image(parent.front, role)]
        elif self.style(stage) == "step":
            step, steps = self.refine_step(stage)
            content = [
                text(prompts.REFINE_STEP.format(step=step, steps=steps) + check),
                text(prompts.REFERENCE_LABEL),
                session.image(self.image, role),
                text(prompts.RENDERS_LABEL.format(size=config.front_preview.img_size)),
                *(session.image(view, role) for view in split_views(parent.front, config.front_preview)),
                text(f"{prompts.CODE_LABEL}\n```javascript\n{parent.raw.rstrip()}\n```"),
            ]
        else:
            content = [
                text("TARGET:"),
                session.image(self.image, role),
                text(prompts.REFINE.format(source=parent.raw) + check),
                text(prompts.FRONT_SHEET),
                session.image(parent.front, role),
                text(prompts.SIDE_SHEET),
                session.image(parent.sides, role),
            ]
        current, attempt, repairs, compacted = role, 0, 0, False
        while True:
            rid = request_id(stage, slot, attempt)
            try:
                reply = await session.call(current, rid, prompts.GENERATOR, content, reservation)
            except CallFailed as error:
                if error.truncated and config.retry_truncated and not compacted:
                    compacted, attempt, current = True, attempt + 1, config.repairer
                    content = [*content, text(prompts.COMPACT)]
                    continue
                logger.warning("%s | %s", session.tag, error)
                return None
            except OverBudget:
                logger.info("%s | call %d skipped: over its reservation", session.tag, rid)
                return None
            raw = extract(reply)
            source = normalize(raw)
            errors = precheck(source)
            if not errors:
                try:
                    front = await session.render(source, config.front_preview)
                    sides = await session.render(source, config.side_preview)
                    return Candidate(raw, source, front, sides)
                except RenderRejected as rejection:
                    errors = [rejection.detail_json]
            logger.info("%s | call %d rejected: %s", session.tag, rid, "; ".join(errors)[:300])
            if repairs >= config.repair_attempts:
                return None
            repairs, attempt, current = repairs + 1, attempt + 1, config.repairer
            content = [
                text(prompts.DRAFT),
                session.image(self.image, current),
                text(prompts.REPAIR.format(errors="\n".join(errors)[:MAX_ERROR_CHARS], source=raw)),
            ]

    # Judging ---------------------------------------------------------------------------

    async def duels(
        self, stage: int, pairs: list[tuple[Candidate, Candidate]], reservation: Reservation
    ) -> list[judge.Verdict]:
        """Mirrored Stage-1 duels on the front sheets, all sent together; a failed call makes its duel a draw."""
        calls = []
        for index, (a, b) in enumerate(pairs):
            for order, (first, second) in enumerate(((a, b), (b, a))):
                calls.append(
                    self.session.call(
                        self.config.judge,
                        request_id(stage, index, order),
                        prompts.JUDGE_SYSTEM,
                        self.duel_content(first.front, second.front),
                        reservation,
                        schema=prompts.JUDGE_SCHEMA,
                    )
                )
        scores: list[judge.Score | None] = []
        for reply in await asyncio.gather(*calls, return_exceptions=True):
            if isinstance(reply, JUDGE_FAILURES):
                logger.warning("%s | judge failed: %s", self.session.tag, reply)
                scores.append(None)
            elif isinstance(reply, BaseException):
                raise reply
            else:
                scores.append(judge.score(reply))
        return [judge.verdict(scores[2 * i], scores[2 * i + 1]) for i in range(len(pairs))]

    async def bracket(self, finalists: list[Candidate]) -> Candidate:
        """Single elimination in a seeded order; a draw goes to the lower mean penalty, then to the earlier entry."""
        judged = finalists
        if self.config.bracket_tilt and self.config.tilt_flat and len(finalists) > 1:
            judged = await self.as_returned(finalists)
        alive = list(range(len(finalists)))
        random.Random(f"{self.seed}:{self.digest}:bracket").shuffle(alive)  # nosec B311
        number = 0
        while len(alive) > 1:
            pairs = [(alive[i], alive[i + 1]) for i in range(0, len(alive) - 1, 2)]
            reservation = self.ledger.reserve(self.duel_worst() * len(pairs), 2 * len(pairs))
            if reservation is None:
                logger.info("%s | bracket: budget leaves no duel", self.session.tag)
                return finalists[alive[0]]
            verdicts = await self.duels(BRACKET_STAGE + number, [(judged[a], judged[b]) for a, b in pairs], reservation)
            self.ledger.release(reservation)
            winners = []
            for (a, b), verdict in zip(pairs, verdicts, strict=True):
                pick = verdict.winner
                if pick is None:
                    pick = 1 if verdict.penalties[1] < verdict.penalties[0] else 0
                logger.info("%s | bracket %d: %s %s", self.session.tag, number, pick, verdict.penalties)
                winners.append(b if pick else a)
            alive = winners + alive[2 * len(pairs) :]
            number += 1
        return finalists[alive[0]]

    async def as_returned(self, finalists: list[Candidate]) -> list[Candidate]:
        """The finalists with front views of the module as it would be returned (flat-object tilt); a rejected
        render keeps the untilted preview."""

        async def front(candidate: Candidate) -> bytes:
            try:
                return await self.session.render(normalize(candidate.raw, tilt=True), self.config.front_preview)
            except RenderRejected:
                return candidate.front

        fronts = await asyncio.gather(*(front(candidate) for candidate in finalists))
        return [replace(candidate, front=view) for candidate, view in zip(finalists, fronts, strict=True)]

    async def plan(self, role: Role) -> None:
        """Notes on the photo for the drafts and their checklist for the refinements; without a reply, neither."""
        content = [text(prompts.PLAN_USER), self.session.image(self.image, role)]
        reservation = self.ledger.reserve(self.session.worst_case(role, content, prompts.PLAN_SYSTEM), 1)
        if reservation is None:
            logger.info("%s | plan: budget leaves no call", self.session.tag)
            return
        try:
            reply = await self.session.call(role, request_id(PLAN_STAGE, 0, 0), prompts.PLAN_SYSTEM, content, reservation)
        except (CallFailed, OverBudget) as error:
            logger.warning("%s | plan: %s", self.session.tag, error)
            return
        finally:
            self.ledger.release(reservation)
        notes = reply.strip()
        if len(notes) > PLAN_CHARS:
            notes = notes[:PLAN_CHARS].rsplit("\n", 1)[0].rstrip()
        items = checklist(notes)
        self.notes, self.checklist = notes, "\n".join(f"- {item}" for item in items)
        logger.info("%s | plan: %d characters, %d checklist items", self.session.tag, len(notes), len(items))

    async def polish(self, number: int, role: Role, module: Candidate) -> Candidate:
        """Refine the picked module once more; a valid refinement replaces it, as in the ungated chain rounds."""
        (child,) = await self.stage(FINAL_STAGE + number, [(0, role, module)])
        logger.info(
            "%s | final refinement %d: %s",
            self.session.tag,
            number + 1,
            "kept" if child is not None else "no valid refinement, previous module kept",
        )
        return module if child is None else child


def checklist(notes: str) -> list[str]:
    """The bulleted lines after the notes' "Checklist" heading, at most CHECK_ITEMS."""
    lines = notes.splitlines()
    for index, line in enumerate(lines):
        if not line.strip().lstrip("#*_ ").lower().startswith("checklist"):
            continue
        items = []
        for row in lines[index + 1 :]:
            match = CHECK_ITEM.match(row)
            if match is None and row.strip():
                break
            if match is not None:
                items.append(match.group(1).strip())
        return items[:CHECK_ITEMS]
    return []


def split_views(grid: bytes, options: RenderOptions) -> list[bytes]:
    """The views of a render grid, each as its own PNG (render-service-js renderGrid: ceil(sqrt(n)) columns,
    row-major, `gap` pixels apart)."""
    from PIL import Image

    sheet = Image.open(io.BytesIO(grid)).convert("RGB")
    size, gap = options.img_size, options.gap
    columns = math.ceil(math.sqrt(len(options.thetas)))
    views = []
    for index in range(len(options.thetas)):
        x, y = (index % columns) * (size + gap), (index // columns) * (size + gap)
        buffer = io.BytesIO()
        sheet.crop((x, y, x + size, y + size)).save(buffer, "PNG")
        views.append(buffer.getvalue())
    return views


def fallback(image: bytes) -> str:
    """A valid placeholder coloured like the target's foreground, or neutral grey without Pillow."""
    try:
        from PIL import Image

        pixels = list(Image.open(io.BytesIO(image)).convert("RGB").resize((32, 32), Image.Resampling.NEAREST).getdata())
    except Exception:  # noqa: BLE001 - any decode problem just means a grey box
        return placeholder("b0b0b0")
    corner = pixels[0]
    foreground = [p for p in pixels if sum(abs(a - b) for a, b in zip(p, corner, strict=True)) > 48] or pixels
    channels = [sorted(p[i] for p in foreground)[len(foreground) // 2] for i in range(3)]
    return placeholder("".join(f"{min(c, 0xE6):02x}" for c in channels))
