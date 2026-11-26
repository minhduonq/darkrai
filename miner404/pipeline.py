"""Image to Three.js: candidates narrowed by selection and rewritten against their own renders.

Per prompt (the plan is fixed per round; see StagePlan and versions.py):
  1. Drafts: independent modules generated concurrently, then cut down by the selector, so a bad draw is dropped early.
  2. Rewrites: each survivor is rewritten from the photo, a close-up of the object, its own renders at the judge's
     resolution and its code. After each round the selector keeps the best of parents and children; a parent must beat
     a child by a clear margin to stay.
  3. Selection: Sol scores candidates twice, in opposite presentation orders, on the judge's four front views and the
     judge's second-stage grid.
Every module is wrapped (centered on its bounding box, one uniform scale to fill 99% of the unit cube, draw-call merge,
texture shrink) and validated with the renderer; a rejected one gets one repair call. The object is never turned, tilted,
moved or scaled per axis: its orientation is the model's own (the prompts ask for its normal orientation, front +Z).
The prompt never exceeds the call or credit limits: every stage reserves its worst case before dispatching.
A failed model call stops the prompt (see CallFailed).

Determinism: every budget decision is made on the main thread from settled usage before a stage dispatches; calls
inside a stage run concurrently but are gathered in a fixed order; renders run sequentially in candidate order;
random choices are seeded from the round seed and the image hash.
"""

from __future__ import annotations

import difflib
import hashlib
import io
import json
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Protocol, Unpack, cast

import numpy as np
from PIL import Image
from openai import APIConnectionError, APIError, APITimeoutError
from openai.types.responses import Response, ResponseInputParam
from openai.types.responses.response_create_params import ResponseCreateParamsBase
from witness_client import ExchangePending, RenderOptions, RenderRejected, RenderUnavailable, WitnessError

from . import patch, prompts
from .budget import CALL_LIMIT, CREDIT_LIMIT, PRICING, SAFETY, Budget, worst_case
from .fallback import fallback_module
from .images import data_url, object_closeup, png_data_url, to_jpeg, view_sheet, zoomed_views

SOL = "gpt-6.1-sol"
ASTRA = "gpt-6-astra"
GENERATE_EFFORT = "high"
SELECT_EFFORT = "medium"
GENERATE_MAX_OUTPUT = 32768
SELECT_MAX_OUTPUT = 8192
GARBAGE_PENALTY = 2.0  # added when at least three side views look like garbage (the judge's side guard)
ASTRA_MAX_OUTPUT = 22000  # five times Sol per token, and the budget guard reserves the whole cap before each call
EFFORT_MAX_OUTPUT = {"xhigh": 44000, "max": 64000}  # reasoning counts against the cap
GRID_WEIGHT = 0.25  # the grid only decides duels the front views leave close
PARENT_MARGIN = 0.25  # mean penalty points a parent must lead by
JOIN_ATTEMPTS = 6  # a repeated request joins a capture that outlasted the client's wait, without paying again
RENDER_WAITS = (5, 10, 20, 40, 60, 60)  # the Pod has one render slot and a two-minute queue limit
RENDER_TIMEOUT_RETRIES = 2  # the renderer answers HTTP 500 when a module misses its 30-second deadline
# Request ids are fixed per plan step, so a retried prompt reuses its saved calls.
DRAFT_ID = 1
REDRAFT_ID = 50
REWRITE_BASE = 100  # step i, survivor s, rewrite m: 100 * (i + 1) + 10 * s + m
REPAIR_OFFSET = 5000
SELECT_ID = 9000  # plus 10 * (step + 1); the mirrored call takes the next id
FINAL_SELECT_ID = 9800
CHECK_ID = 9950  # the inspector; +10 its rewrite; +20 and +21 the selector's choice
REVIEW_ID = 9600  # the reviewer before a round that feeds fixes: + 10 * (round index + 1) + lineage
CRITIQUE_ID = 9400  # the critique of the drafts; + 1..3 the per-draft notes (draft_notes); + 10 the module merged from them
MERGE_GATE_ID = CRITIQUE_ID + 20  # StagePlan.merge_gate: judge_pick of the merged draft against the pick, ids 9420 and 9421
UNSTRETCH_IDS = (9790, 9791)  # StagePlan.unstretch: rewrites that move a whole-object stretch into the parts' own numbers
TEXT_READ_ID = 9985  # StagePlan.text_readout: the photo's visible text, read once before the drafts
TEXT_READ_MAX_OUTPUT = 16384  # a 2048 cap left no room for the answer after reasoning on text-heavy photos
CALL_RESERVE = 3  # calls the round planner leaves for the final selection and one repair
JUDGE_MAX_OUTPUT = 4096
JUDGE_DRAW = 0.7  # the judge's own first-stage draw threshold, in mean penalty points
CHECK_SEVERITY = 5  # what the inspector must report before the finished module is rewritten
POST_PICK_STEPS = 3  # rewrites of the final pick (steps 7-9: rewrite 700/800/900, selection 9070/9080/9090)
POST_PICK_REWRITE = (SOL, "xhigh")  # the rewrite of the plan's last step
FIT_VIEW_LIMIT = 12.0  # the fit also corrects a wrong plain size, which changes the crops; a broken module differs far more

# The judge's Stage 1 front views and Stage 4 side views (shared/subnet_common/render.py), white, neutral light.
FRONT = RenderOptions(thetas=(30, 330, 0, 0), phis=(0, 0, 15, -30), img_size=384, bg_color="ffffff",
                      lighting="neutral")
SIDES = RenderOptions(thetas=(90, 180, 270, 0), phis=(0, 0, 0, -90), img_size=256, bg_color="ffffff",
                      lighting="neutral")
# The judge's own pixels. A module that renders here within the deadline should also pass the final save's renders.
FRONT_JUDGE = RenderOptions(thetas=(30, 330, 0, 0), phis=(0, 0, 15, -30), img_size=1024, gap=0, bg_color="ffffff",
                            lighting="neutral")
GRID_VIEW = RenderOptions(lighting="neutral")  # pixel-identical to the official grid.png of the judge's stage 2

# Calls the model's function directly: the validator rejects passing THREE through an aliased callee.
# Over the 200 draw-call limit, meshes sharing a material are baked into one mesh (same look, fewer draws);
# over the 4 MB texture-data limit, the largest textures are halved until the module fits.
WRAPPER = """
function __drawCalls404(root) {
  let count = 0;
  root.traverse(function (node) { if (node.isMesh || node.isLine || node.isPoints) count += 1; });
  return count;
}

function __mergeByMaterial404(THREE, root) {
  root.updateMatrixWorld(true);
  const byMaterial = new Map();
  const groups = [];
  root.traverse(function (node) {
    if (!node.isMesh || node.isInstancedMesh || !node.visible || node.children.length || Array.isArray(node.material)) return;
    const geometry = node.geometry;
    if (!geometry || !geometry.attributes.position) return;
    if (geometry.morphAttributes && Object.keys(geometry.morphAttributes).length) return;
    const names = Object.keys(geometry.attributes).sort();
    const key = names.map(function (n) { return n + ':' + geometry.attributes[n].itemSize; }).join(',');
    if (!byMaterial.has(node.material)) byMaterial.set(node.material, new Map());
    const byLayout = byMaterial.get(node.material);
    if (!byLayout.has(key)) { const group = { names: names, meshes: [] }; byLayout.set(key, group); groups.push(group); }
    byLayout.get(key).meshes.push(node);
  });
  const vector = new THREE.Vector3();
  const normalMatrix = new THREE.Matrix3();
  const merged = [];
  for (const group of groups) {
    const meshes = group.meshes;
    if (meshes.length < 2) continue;
    let vertexCount = 0;
    let indexCount = 0;
    for (const mesh of meshes) {
      const geometry = mesh.geometry;
      vertexCount += geometry.attributes.position.count;
      indexCount += geometry.index ? geometry.index.count : geometry.attributes.position.count;
    }
    const arrays = {};
    for (const name of group.names) arrays[name] = new Float32Array(vertexCount * meshes[0].geometry.attributes[name].itemSize);
    const index = vertexCount > 65535 ? new Uint32Array(indexCount) : new Uint16Array(indexCount);
    let vertexOffset = 0;
    let indexOffset = 0;
    for (const mesh of meshes) {
      const geometry = mesh.geometry;
      const matrix = mesh.matrixWorld;
      normalMatrix.getNormalMatrix(matrix);
      const count = geometry.attributes.position.count;
      for (const name of group.names) {
        const attribute = geometry.attributes[name];
        const size = attribute.itemSize;
        const out = arrays[name];
        for (let i = 0; i < count; i++) {
          const base = (vertexOffset + i) * size;
          if (name === 'position' || name === 'normal') {
            vector.fromBufferAttribute(attribute, i);
            if (name === 'position') vector.applyMatrix4(matrix); else vector.applyNormalMatrix(normalMatrix);
            out[base] = vector.x; out[base + 1] = vector.y; out[base + 2] = vector.z;
          } else {
            out[base] = attribute.getX(i);
            if (size > 1) out[base + 1] = attribute.getY(i);
            if (size > 2) out[base + 2] = attribute.getZ(i);
            if (size > 3) out[base + 3] = attribute.getW(i);
          }
        }
      }
      const flip = matrix.determinant() < 0;
      const triangles = geometry.index ? geometry.index.count : count;
      for (let i = 0; i < triangles; i++) {
        const source = flip ? i - (i % 3) + [0, 2, 1][i % 3] : i;
        index[indexOffset + i] = (geometry.index ? geometry.index.getX(source) : source) + vertexOffset;
      }
      vertexOffset += count;
      indexOffset += triangles;
    }
    const combined = new THREE.BufferGeometry();
    for (const name of group.names) {
      combined.setAttribute(name, new THREE.BufferAttribute(arrays[name], meshes[0].geometry.attributes[name].itemSize));
    }
    combined.setIndex(new THREE.BufferAttribute(index, 1));
    for (const mesh of meshes) mesh.parent.remove(mesh);
    merged.push(new THREE.Mesh(combined, meshes[0].material));
  }
  for (const mesh of merged) root.add(mesh);
}

function __textures404(root) {
  const found = new Map();
  root.traverse(function (node) {
    const materials = node.material ? [].concat(node.material) : [];
    for (const material of materials) {
      for (const key of Object.keys(material)) {
        const value = material[key];
        if (value && value.isDataTexture && value.image && value.image.data) {
          if (!found.has(value)) found.set(value, []);
          found.get(value).push([material, key]);
        }
      }
    }
  });
  return found;
}

function __shrinkTextures404(THREE, root, limit) {
  for (let pass = 0; pass < 8; pass++) {
    const found = __textures404(root);
    let total = 0;
    let largest = null;
    for (const texture of found.keys()) {
      total += texture.image.data.byteLength;
      if (!largest || texture.image.data.byteLength > largest.image.data.byteLength) largest = texture;
    }
    if (total <= limit || !largest || largest.image.width < 16 || largest.image.height < 16) return;
    const width = largest.image.width;
    const height = largest.image.height;
    const data = largest.image.data;
    const channels = Math.round(data.length / (width * height));
    const halfWidth = Math.floor(width / 2);
    const halfHeight = Math.floor(height / 2);
    const size = halfWidth * halfHeight * channels;
    const out = data instanceof Float32Array ? new Float32Array(size)
      : data instanceof Uint16Array ? new Uint16Array(size) : new Uint8Array(size);
    for (let y = 0; y < halfHeight; y++) {
      for (let x = 0; x < halfWidth; x++) {
        for (let c = 0; c < channels; c++) {
          const a = ((2 * y) * width + 2 * x) * channels + c;
          const b = a + channels;
          const d = a + width * channels;
          out[(y * halfWidth + x) * channels + c] = (data[a] + data[b] + data[d] + data[d + channels]) / 4;
        }
      }
    }
    const smaller = new THREE.DataTexture(out, halfWidth, halfHeight, largest.format, largest.type);
    smaller.wrapS = largest.wrapS;
    smaller.wrapT = largest.wrapT;
    smaller.magFilter = largest.magFilter;
    smaller.minFilter = largest.minFilter;
    smaller.generateMipmaps = largest.generateMipmaps;
    smaller.colorSpace = largest.colorSpace;
    smaller.flipY = largest.flipY;
    smaller.repeat.copy(largest.repeat);
    smaller.offset.copy(largest.offset);
    smaller.needsUpdate = true;
    for (const [material, key] of found.get(largest)) material[key] = smaller;
  }
}

export default function generate(THREE) {
  const root = new THREE.Group();
  root.add(__asset404(THREE));
  if (__drawCalls404(root) > 200) __mergeByMaterial404(THREE, root);
  __shrinkTextures404(THREE, root, 4100000);
  const box = new THREE.Box3().setFromObject(root);
  const size = box.getSize(new THREE.Vector3());
  const extent = Math.max(size.x, size.y, size.z);
  if (extent > 0 && Number.isFinite(extent)) {
    const center = box.getCenter(new THREE.Vector3());
    const scale = 0.95 / extent;
    root.scale.setScalar(scale);
    root.position.set(-center.x * scale, -center.y * scale, -center.z * scale);
  }
  return root;
}
"""
_FIT = "  const box = new THREE.Box3().setFromObject(root);\n"


_EXPORT_LINE = "export default function generate(THREE) {\n"
# The validator's box is not per-vertex: it wraps each part's own box after rotating it, so a rotated part inflates the box
# and the fit then shrinks the whole object (an apple turned 40 degrees renders at half the area). Moving every transform
# into the vertices makes that box snug, so the same model renders larger and still passes.
_OUTLINE_FUNCTION = """
function __bake404(THREE, root) {
  root.updateMatrixWorld(true);
  let vertices = 0;
  root.traverse(function (node) {
    if (node.geometry && node.geometry.attributes.position && !node.isInstancedMesh) vertices += node.geometry.attributes.position.count;
  });
  if (vertices > 200000) return;
  const instance = new THREE.Matrix4();
  const offset = new THREE.Matrix4();
  const places = new Map();
  // A mirroring matrix moved into the vertices or instances no longer tells three.js to flip the winding.
  const reversed = function (geometry) {
    const count = geometry.index ? geometry.index.count : geometry.attributes.position.count;
    const order = new Uint32Array(count - (count % 3));
    for (let i = 0; i < order.length; i++) {
      const corner = i - (i % 3) + [0, 2, 1][i % 3];
      order[i] = geometry.index ? geometry.index.getX(corner) : corner;
    }
    geometry.setIndex(new THREE.BufferAttribute(order, 1));
    return geometry;
  };
  root.traverse(function (node) {
    const isShape = node.isMesh || node.isLine || node.isPoints;
    if (!isShape || !node.geometry || !node.geometry.attributes.position) return;
    // Each part keeps its own position: three.js sorts transparent parts by it, so glass still draws in the same order.
    const place = new THREE.Vector3().setFromMatrixPosition(node.matrixWorld);
    places.set(node, place);
    offset.makeTranslation(-place.x, -place.y, -place.z);
    if (node.isInstancedMesh) {
      for (let i = 0; i < node.count; i++) {
        node.getMatrixAt(i, instance);
        node.setMatrixAt(i, instance.premultiply(node.matrixWorld).premultiply(offset));
      }
      node.instanceMatrix.needsUpdate = true;
      node.boundingBox = null;
      node.boundingSphere = null;
      if (node.matrixWorld.determinant() < 0) node.geometry = reversed(node.geometry.clone());
      return;
    }
    let geometry = node.geometry.clone();
    geometry.applyMatrix4(node.matrixWorld);
    geometry.applyMatrix4(offset);
    if (node.isMesh && node.matrixWorld.determinant() < 0) geometry = reversed(geometry);
    node.geometry = geometry;
  });
  root.traverse(function (node) {
    const place = places.get(node);
    // A part inside another part keeps its world position: its parent's own position is taken off.
    let up = new THREE.Vector3();
    for (let p = node.parent; p && p !== root.parent; p = p.parent) {
      const q = places.get(p);
      if (q) { up = q; break; }
    }
    if (place) node.position.copy(place).sub(up); else node.position.set(0, 0, 0);
    node.quaternion.identity();
    node.scale.set(1, 1, 1);
  });
  root.updateMatrixWorld(true);
}
"""
# The finished module only: every transform moved into the vertices before the fit (see _OUTLINE_FUNCTION).
_OUTLINE_FIT = """  __bake404(THREE, root);
"""
# With `matrix_reset`, each node's local matrix is rebuilt after its transform is reset. Without it, a node whose module set
# matrixAutoUpdate = false keeps its old matrix, so its baked vertices are moved a second time and the fit box is wrong.
_BAKE_RESET = "    node.scale.set(1, 1, 1);\n  });\n  root.updateMatrixWorld(true);\n}\n"
_BAKE_RESET_MATRIX = "    node.scale.set(1, 1, 1);\n    node.updateMatrix();\n  });\n  root.updateMatrixWorld(true);\n}\n"
assert _OUTLINE_FUNCTION.count(_BAKE_RESET) == 1


def chain_wrapper(fill: float, outline_fit: bool = False, matrix_reset: bool = False) -> str:
    """The fit wrapper: the asset centered on its bounding box and scaled by one factor to `fill` of the unit cube.
    `outline_fit` first moves every transform into the vertices, so the box (and the fit) follows the real outline;
    `matrix_reset` also rebuilds every node's local matrix after the bake (see _BAKE_RESET_MATRIX)."""
    wrapper = WRAPPER.replace("0.95 / extent", f"{fill} / extent", 1)
    if outline_fit:
        bake = _OUTLINE_FUNCTION.replace(_BAKE_RESET, _BAKE_RESET_MATRIX, 1) if matrix_reset else _OUTLINE_FUNCTION
        wrapper = wrapper.replace(_FIT, _OUTLINE_FIT + _FIT, 1).replace(_EXPORT_LINE, bake + "\n" + _EXPORT_LINE, 1)
    return wrapper


_EXPORT = re.compile(r"export\s+default\s+function\s*(?:[A-Za-z_$][\w$]*\s*)?\(")


# A non-uniform scale on the whole object in the model's own module (StagePlan.unstretch). The round-6 source audit removed
# entries for "non-uniform scaling ... in submitted model outputs": a module that stretches the object it returns, or the one
# group it adds to that object. The detector reads the code; it does not run it.
_WS_ARG = r"([^,()]+(?:\([^()]*\))?[^,()]*)"
_WS_FUNC = re.compile(r"function\s+(__asset\w*|generate)\s*\(\s*THREE\s*\)\s*\{")


def _ws_body(text: str, start: int) -> str:
    """The braced body of the function whose header starts at `start`."""
    i = text.index("{", start)
    depth = 0
    for k in range(i, len(text)):
        if text[k] == "{":
            depth += 1
        elif text[k] == "}":
            depth -= 1
            if depth == 0:
                return text[i:k + 1]
    return text[i:]


def _ws_writes(body: str, name: str) -> bool:
    """Whether `body` gives the object `name` a non-uniform scale: scale.set with unequal values, scale.x/y/z set to
    anything but 1, or scale.multiply."""
    for m in re.finditer(r"\b" + re.escape(name) + r"\.scale\.set\(\s*" + _WS_ARG + r"\s*,\s*" + _WS_ARG + r"\s*,\s*" + _WS_ARG + r"\s*\)", body):
        if len({x.strip() for x in m.group(1, 2, 3)}) > 1:
            return True
    for m in re.finditer(r"\b" + re.escape(name) + r"\.scale\.[xyz]\s*\*?=\s*([^;\n]+)", body):
        try:
            if float(m.group(1).strip()) != 1.0:
                return True
        except ValueError:
            return True
    return bool(re.search(r"\b" + re.escape(name) + r"\.scale\.multiply\w*\(", body))


def stretches_whole_object(raw: str) -> bool:
    """Whether the module scales the object it returns (or the single group added to it) non-uniformly."""
    if not raw:
        return False
    funcs = [(m.group(1), m.start()) for m in _WS_FUNC.finditer(raw)]
    at = next((s for n, s in funcs if n.startswith("__asset")), None)
    if at is None:
        at = next((s for n, s in funcs if n == "generate"), None)
    if at is None:
        return False
    body = _ws_body(raw, at)
    returns = re.findall(r"\breturn\s+([A-Za-z_$][\w$]*)\s*;", body)
    if not returns:
        return False
    top = returns[-1]
    if _ws_writes(body, top):
        return True
    adds = re.findall(r"\b" + re.escape(top) + r"\.add\(\s*([A-Za-z_$][\w$]*)\s*\)", body)
    if len(adds) != 1:
        return False
    # Only a group that holds the object counts: a mesh added once in a loop or a helper is one of many parts.
    holder = re.search(r"\b(?:const|let|var)\s+" + re.escape(adds[0]) + r"\s*=\s*new\s+THREE\.(?:Group|Object3D)\s*\(", body)
    return holder is not None and _ws_writes(body, adds[0])


def nonuniform_scales(raw: str) -> int:
    """Calls that scale an object or a geometry by different values along different axes (scale.set, .scale(...),
    scale.x/y/z): a fix of a whole-object stretch must not add any."""
    n = 0
    for m in re.finditer(r"\.scale(?:\.set)?\(\s*" + _WS_ARG + r"\s*,\s*" + _WS_ARG + r"\s*,\s*" + _WS_ARG + r"\s*\)", raw or ""):
        n += len({x.strip() for x in m.group(1, 2, 3)}) > 1
    n += len(re.findall(r"\.scale\.[xyz]\s*\*?=", raw or ""))
    return n



class Renderer(Protocol):
    def render(self, source: str, options: RenderOptions) -> bytes: ...


class ModelCalls(Protocol):
    def create(self, *, request_id: int = 0, **params: Unpack[ResponseCreateParamsBase]) -> Response: ...


class PatientRenderer:
    """Waits out a busy renderer. A module that keeps missing the render deadline counts as a rejected module, so the
    model can make it lighter; otherwise its prompt could never finish, and a missing prompt loses its duels."""

    def __init__(self, renderer: Renderer) -> None:
        self._renderer = renderer

    def render(self, source: str, options: RenderOptions) -> bytes:
        waits = iter(RENDER_WAITS)
        timeouts = 0
        busy = 2  # a full queue (503) is tried again every 2 to 10 seconds until it takes the render
        while True:
            try:
                return self._renderer.render(source, options)
            except RenderRejected as rejection:
                # A module near the 5-second limit can pass on one run and fail on the next; replay must not flip.
                timeouts += 1
                if "TIMEOUT_EXCEEDED" not in rejection.detail_json or timeouts > RENDER_TIMEOUT_RETRIES:
                    raise
            except RenderUnavailable as error:
                response = getattr(error.__cause__, "response", None)
                if getattr(response, "status_code", None) == 500:
                    timeouts += 1
                    if timeouts > RENDER_TIMEOUT_RETRIES:
                        detail = "RENDER_TIMEOUT: the renderer could not finish this module in time. Make it lighter: "
                        raise RenderRejected(json.dumps(
                            {"error": detail + "fewer meshes, fewer vertices, lower segment counts."})) from error
                if getattr(response, "status_code", None) == 503:
                    time.sleep(busy)
                    busy = min(busy * 2, 10)
                    continue
                wait = next(waits, None)
                if wait is None:
                    raise
                time.sleep(wait)


OVERLOAD_WAITS = (5, 15, 30, 60)
OVERLOADED = ("Unusable provider response", "currently overloaded", "server_is_overloaded", "HTTP 429")


class CallFailed(Exception):
    """A model call ended without a saved response: an HTTP or stream error (rate and usage limits included), or a reply
    without usage. Replay returns saved responses only, so code that carried on without this call could not replay.
    The prompt stops here; the runner tries it again, reusing saved calls and retrying this one under the same id."""


@dataclass
class Candidate:
    name: str
    source: str
    front: bytes
    sides: bytes  # in staged plans, the judge's second-stage grid
    raw: str = ""  # the model's own module, before wrapping
    views: list[bytes] = field(default_factory=list)  # close-ups of the four front views
    parent: Candidate | None = None
    fixes: list[str] = field(default_factory=list)  # the selector's fixes from the last selection that scored it
    notes: str = ""  # the model's list of differences, written before its code
    visible_tokens: int = 0  # output tokens of the reply that wrote it, reasoning excluded
    shots: list[bytes] = field(default_factory=list)  # the two level side views as the judge sees them, uncropped (kept for judge_pick)


@dataclass
class Judgement:
    score: float
    fixes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Draft:
    start: str  # "plain" | "proportions"
    model: str
    effort: str


@dataclass(frozen=True)
class Step:
    """One round of rewrites. With no rewrites at all, it only picks among each lineage's last two modules."""

    rewrites: tuple[tuple[str, str], ...] = ()  # (model, effort) of each rewrite of every survivor
    lineage: tuple[tuple[str, str], ...] = ()  # instead: one rewrite per survivor, by survivor position
    keep: int = 0  # survivors the selector keeps of parents and children; 0 = each lineage's newest module, unjudged
    focus: tuple[str, ...] = ()  # keys of prompts.REWRITE_FOCUS, by survivor position
    each_lineage: bool = False  # one selection scores all; every lineage keeps its own child or parent
    fallback: tuple[str, str] | None = None  # (model, effort) to use instead when the budget would refuse this round's model
    tie_parent: bool = False  # an exact tie in the selector's score keeps the parent
    feed_fixes: bool = False  # the rewrite also gets the selector's fixes for its parent
    feed_history: bool = False  # the rewrite also gets earlier rounds' differences and whether each was kept
    feed_diffs: bool = False  # the rewrite also gets earlier rounds' real code changes (old and new lines) and whether each was kept
    patch: bool = False  # the rewrite answers with SEARCH/REPLACE edits applied to the parent's module
    merge: bool = False  # after the rewrite, one call merges parent and child part by part; the selector sees all three
    judge_pick: bool = False  # the child is kept unless a copy of the judge's first stage, on the two level side views, prefers the parent
    nudge: str = ""  # appended to the rewrite text unchanged in meaning, so the round is a fresh draw (a control)
    gate_notes: bool = False  # the rewrite also gets the judge's notes from its lineage's last gate, kept or rejected (prompts.GATE_NOTES_*)
    part_memory: bool = False  # with feed_diffs: the functions earlier rewrites changed (prompts.PARTS_BLOCK), not their first changed lines


@dataclass(frozen=True)
class StagePlan:
    drafts: tuple[Draft, ...]
    steps: tuple[Step, ...]
    draft_keep: int = 0  # survivors of the draft selection; 0 = every valid draft goes on
    draft_each_start: bool = False  # the survivors come from different starts while there are any
    fill: float = 0.99  # the uniform fit: the longest side of the bounding box over the unit cube
    # Fit the object's real outline, so rotated parts do not shrink it.
    outline_fit: bool = False
    check: bool = False  # an inspector lists serious faults of the finished module; a severe list gets one gated rewrite
    budget_plan: bool = False  # after round 1, cheaper models for later rounds when the forecast cost would not fit
    plan_rounds: int = 0  # the planner makes only the first N rounds fit; later rounds run when the guard admits them (0 = all)
    astra_last: bool = False  # the planner lowers Sol xhigh rounds to Sol high first and touches Astra rounds only after them
    replan: bool = False  # the planner runs before every round from round 2 (see fit_rest): merges, some xhigh, then Astra give way
    merge_pick: bool = False  # after the draft pick: a critique of every draft, then one module merged from the best base and two others
    # Before the merge, one call per merged draft (ids CRITIQUE_ID + 1..3) lists its own strengths and weaknesses against the
    # target; they replace that draft's notes from the joint critique.
    draft_notes: bool = False
    matrix_reset: bool = False  # the final bake rebuilds every node's local matrix (see _BAKE_RESET_MATRIX)
    # The merge call also sees the renders of the base and the other drafts, with prompts.MERGE_PICK_SEEN.
    merge_views: bool = False
    # The merged draft replaces the pick only if judge_pick keeps it (ids MERGE_GATE_ID, + 1); the pick is its parent.
    merge_gate: bool = False
    # The shipped module may not stretch the whole object (stretches_whole_object): up to two rewrites (UNSTRETCH_IDS)
    # move the stretch into the parts, else the latest module of its lineage without one is shipped.
    unstretch: bool = False
    # Before the drafts, one Sol high call (TEXT_READ_ID) lists the photo's visible text letter by letter; the list is
    # appended to the system text of every module-writing call (drafts, merge, rewrites, repairs).
    text_readout: bool = False
    # The same fit, applied only to the finished module: the chain runs without it.
    outline_fit_last: bool = False
    post_pick_effort: str = "xhigh"  # effort of the rewrites of the final pick
    post_pick_steps: int = POST_PICK_STEPS  # rewrites of the final pick; 0 ends the chain at the pick


@dataclass
class Call:
    request_id: int
    model: str
    instructions: str
    content: list[dict[str, Any]]
    effort: str
    max_output_tokens: int
    text: dict[str, Any] | None = None
    estimate: float = 0.0


def extract_source(text: str) -> str | None:
    """JavaScript from a model reply: the whole reply, or the last fenced block that exports generate."""
    text = text.strip()
    blocks = [b for b in re.findall(r"```(?:javascript|js|mjs)?[^\n]*\n([\s\S]*?)```", text) if _EXPORT.search(b)]
    if blocks:
        text = blocks[-1].strip()
    return text if _EXPORT.search(text) else None



_EXP_OPERAND = r"(?:\d+(?:\.\d+)?|[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*|\[[^\[\]\n]*\])*(?:\([^()\n]*\))?|\([^()\n]*\))"
_UNARY_POW = re.compile(r"-\s*(" + _EXP_OPERAND + r")\s*\*\*\s*(-?\s*" + _EXP_OPERAND + r")")
_PREFIX_WORDS = ("return", "typeof", "case", "yield", "void", "in", "of", "else", "do")


def exponent_safe(source: str) -> str:
    """-x ** 2 is a syntax error in JavaScript (the models write it as in Python): wrap it as -(x ** 2). Only a minus that is unary
    (after an operator, an opening bracket, a comma, a keyword or the line start) is touched, so valid code never changes."""
    out, last = [], 0
    for m in _UNARY_POW.finditer(source):
        before = source[:m.start()].rstrip()
        prev = before[-1:] if before else ""
        word = re.search(r"[A-Za-z_$][\w$]*$", before)
        if prev and (prev.isalnum() or prev in "_$)]}\"'`") and not (word and word.group(0) in _PREFIX_WORDS):
            continue
        out += [source[last:m.start()], f"-({m.group(1)} ** {m.group(2)})"]
        last = m.end()
    return "".join(out) + source[last:] if out else source

def normalize(source: str, wrapper: str = WRAPPER) -> str:
    """Wrap the module so its asset is centered and scaled to fill the unit cube, whatever its scale."""
    source = exponent_safe(source)
    match = _EXPORT.search(source)
    if match is None:
        return source
    inner = source[: match.start()] + "function __asset404(" + source[match.end():]
    return inner + "\n" + wrapper


def views_match(shown: list[bytes], chosen: list[bytes], limit: float = 8.0) -> bool:
    """The shipped module must still look like the selected one, the fit aside: each view is a crop to the object at one scale."""
    if len(shown) != len(chosen):
        return False
    for one, two in zip(shown, chosen, strict=True):
        a = np.asarray(Image.open(io.BytesIO(one)).convert("RGB").resize((96, 96), Image.Resampling.BILINEAR), dtype=np.int16)
        b = np.asarray(Image.open(io.BytesIO(two)).convert("RGB").resize((96, 96), Image.Resampling.BILINEAR), dtype=np.int16)
        if float(np.abs(a - b).mean()) > limit:
            return False
    return True


class Pipeline:
    def __init__(self, image: bytes, seed: int, calls: ModelCalls, renderer: Renderer) -> None:
        self.image = image
        self.seed = seed
        self.history: list[tuple[int, str, bool]] = []  # (round, the child's notes, kept)
        self.changes: list[tuple[int, str, bool]] = []  # (round, the child's changed code lines against its parent, kept)
        self.part_changes: list[tuple[int, dict[str, int], bool]] = []  # (round, the child's changed lines per function, kept)
        self.gate_notes: dict[int, str] = {}  # lineage position -> the judge's notes from its last gate, roles named (Step.gate_notes)
        self.gate_issues: list[tuple[str, bool]] = []  # the last judge_pick's issues texts, each with whether the parent was shown first
        self.calls = calls
        self.renderer = PatientRenderer(renderer)
        self.budget = Budget()
        self.target = {"type": "input_image", "image_url": png_data_url(image), "detail": "high"}
        self.digest = hashlib.sha256(image).hexdigest()
        self.best_so_far: str | None = None  # returned if a later stage fails unexpectedly
        self.wrapper = WRAPPER
        self.closeup: list[dict[str, Any]] = []
        self.instructions = prompts.GENERATE_CHAIN
        self.astra_cap = ASTRA_MAX_OUTPUT
        self.patch_log: list[dict[str, Any]] = []  # one entry per patch-edit reply
        self.patch_ratios: list[float] = []  # per patch-edit reply: its visible tokens over the module's (1 for a whole module)
        self.keep_shots = False  # candidates keep their uncropped side views for judge_pick
        self.end_reserve = 0.0  # credits the round planner leaves for the selection after the last round
        self.merge_base = ""  # the draft the merged draft was built on
        self.last_gaps: list[float] = []  # the last judge_pick's gaps (parent's penalty minus the child's), one per reply
        self.text_block = ""  # StagePlan.text_readout: the visible-text block appended to self.instructions
        # Development record of the merge gate and the unstretch step (read by local.py); it never reaches a request.
        self.trace: dict[str, Any] = {}

    # ----- model calls -----

    def merge_call(self, request_id: int, parent: Candidate, child: Candidate) -> Call:
        """One module from the parent and its rewrite, keeping each part from whichever matches the target better."""
        image = lambda b: {"type": "input_image", "image_url": data_url(b), "detail": "high"}
        return self.module_call(request_id, SOL, "high", [
            {"type": "input_text", "text": "CURRENT version: close-ups from the judge's four front cameras (30 degrees left, 30 degrees right, from slightly below, from above), then its grid:"},
            *[image(v) for v in parent.views], image(parent.sides),
            {"type": "input_text", "text": "NEW version (its latest rewrite): the same views:"},
            *[image(v) for v in child.views], image(child.sides),
            {"type": "input_text", "text": prompts.MERGE_ROUND.format(current=parent.raw, new=child.raw)}])

    def reviewed(self, pool: ThreadPoolExecutor, module: Candidate, request_id: int) -> list[str]:
        """A reviewer's concrete fixes for one module against the target (the round selector does not write any)."""
        if not module.views:
            return []
        views = [{"type": "input_image", "image_url": data_url(view), "detail": "high"} for view in module.views]
        content = [self.target, *views, {"type": "input_image", "image_url": data_url(module.sides), "detail": "high"},
                   {"type": "input_text", "text": prompts.REVIEW_USER}]
        call = Call(request_id, SOL, prompts.REVIEW_SYSTEM, content, SELECT_EFFORT, SELECT_MAX_OUTPUT, text=prompts.review_schema())
        reply = self.run_stage(pool, [call])[0]
        try:
            return [str(f) for f in json.loads(reply.output_text).get("fixes", [])][:6] if reply is not None else []
        except (ValueError, TypeError, AttributeError):
            return []

    def checked(self, pool: ThreadPoolExecutor, winner: Candidate) -> Candidate:
        """An inspector looks at the finished module from the judge's front cameras; a serious fault gets one rewrite,
        which the selector can refuse."""
        if not winner.raw or not winner.views:
            return winner
        views = [{"type": "input_image", "image_url": data_url(view), "detail": "high"} for view in winner.views]
        call = Call(CHECK_ID, SOL, prompts.CHECK_SYSTEM, [self.target, *views, {"type": "input_text", "text": prompts.CHECK_USER}],
                    SELECT_EFFORT, SELECT_MAX_OUTPUT, text=prompts.check_schema())
        reply = self.run_stage(pool, [call])[0]
        try:
            found = json.loads(reply.output_text) if reply is not None else {}
            faults, severity = [str(f) for f in found.get("faults", [])][:6], int(found.get("severity", 0))
        except (ValueError, TypeError, AttributeError):
            return winner
        if not faults or severity < CHECK_SEVERITY:
            return winner
        note = prompts.CHECK_NOTE.format(faults="\n".join(f"- {fault}" for fault in faults))
        child = self.modules(pool, [self.rewrite_call(CHECK_ID + 10, SOL, "high", winner, "", note)], ["checked"])[0]
        if child is None:
            return winner
        return self.select(pool, [child, winner], {winner.name}, 1, CHECK_ID + 20)[0]

    def fit_plan(self, steps: list[Step], module: Candidate) -> list[Step]:
        """After round 1: if the remaining rounds would not fit the budget at this module's size, use cheaper models, the
        latest Astra rounds first (to Sol xhigh), then the latest Sol xhigh rounds (to Sol high), until the forecast fits."""
        tokens = module.visible_tokens or len(module.raw) / 3.2
        limit = CREDIT_LIMIT * (1 - SAFETY) - GUARD_HEADROOM
        plan = list(steps)

        def forecast() -> float:
            return self.budget.credits + sum(round_cost(s.rewrites[0], tokens) for s in plan[1:self.plan_rounds or None] if s.rewrites)

        astra = [i for i in range(len(plan) - 1, 0, -1) if plan[i].rewrites and plan[i].rewrites[0][0] == ASTRA]
        xhigh = [i for i in range(len(plan) - 1, 0, -1) if plan[i].rewrites and plan[i].rewrites[0] == (SOL, "xhigh")]
        order = xhigh + astra if self.astra_last else astra + xhigh
        for i in order:
            if forecast() <= limit:
                break
            cheaper = (SOL, "xhigh") if plan[i].rewrites[0][0] == ASTRA else (SOL, "high")
            plan[i] = replace(plan[i], rewrites=(cheaper,))
        self.planned = [s.rewrites[0] if s.rewrites else None for s in plan]
        return plan

    def merged_pick(self, pool: ThreadPoolExecutor, drafts: list[Candidate], picked: Candidate,
                    draft_notes: bool = False, merge_views: bool = False) -> Candidate:
        """A critique of every draft against the target, then one module merged from the best base and the two other drafts
        with the most strengths. With `draft_notes`, each of those three drafts first gets its own notes (draft_notes_each);
        with `merge_views`, the merge also sees their front views and grids (prompts.MERGE_PICK_SEEN).
        The pick itself when there is nothing to merge or the merge gives no valid module."""
        if len(drafts) < 2:
            return picked
        labels = [chr(65 + i) for i in range(len(drafts))]
        by = dict(zip(labels, drafts, strict=True))
        image = lambda b: {"type": "input_image", "image_url": data_url(b), "detail": "high"}
        content: list[dict[str, Any]] = [{"type": "input_text", "text": "TARGET:"}, self.target, *self.closeup]
        for label, draft in by.items():
            content += [{"type": "input_text", "text": f"CANDIDATE {label} FRONT VIEWS:"}, image(draft.front),
                        {"type": "input_text", "text": f"CANDIDATE {label} GRID:"}, image(draft.sides)]
        content.append({"type": "input_text", "text": prompts.CRITIQUE_USER})
        reply = self.run_stage(pool, [Call(CRITIQUE_ID, SOL, prompts.CRITIQUE_SYSTEM, content, "medium", SELECT_MAX_OUTPUT,
                                           text=prompts.critique_schema(labels))])[0]
        try:
            critique = json.loads(reply.output_text) if reply is not None else None
            notes = {entry["label"]: entry for entry in critique["candidates"] if entry.get("label") in by}
            base = critique["base"] if critique.get("base") in by else labels[drafts.index(picked)]
        except (ValueError, TypeError, KeyError, AttributeError):
            return picked
        others = sorted((label for label in labels if label != base), key=lambda label: -len(notes.get(label, {}).get("strengths", [])))[:2]
        if draft_notes:
            notes.update(self.draft_notes_each(pool, by, [base, *others]))

        def block(label: str, role: str) -> str:
            note = notes.get(label, {})
            return (f"{role} MODULE (candidate {label})\nStrengths: " + "; ".join(note.get("strengths", [])) + "\nWeaknesses: "
                    + "; ".join(note.get("weaknesses", [])) + f"\n```javascript\n{by[label].raw}\n```")

        intro = prompts.MERGE_PICK_SEEN if merge_views else prompts.MERGE_PICK
        text = intro + "\n\n" + block(base, "BASE") + "".join("\n\n" + block(label, "OTHER") for label in others)
        self.merge_base = by[base].name
        views: list[dict[str, Any]] = []
        if merge_views:  # after the target: each merged draft's front views and grid, base first
            for label, role in ((base, "BASE"), *((label, "OTHER") for label in others)):
                views += [{"type": "input_text", "text": f"{role} MODULE (candidate {label}) FRONT VIEWS:"}, image(by[label].front),
                          {"type": "input_text", "text": f"{role} MODULE (candidate {label}) GRID:"}, image(by[label].sides)]
        call = Call(CRITIQUE_ID + 10, SOL, self.instructions,
                    [{"type": "input_text", "text": text}, self.target, *self.closeup, *views], "high", GENERATE_MAX_OUTPUT)
        merged = self.modules(pool, [call], ["dm"])[0]
        return merged if merged is not None else picked

    def draft_notes_each(self, pool: ThreadPoolExecutor, by: dict[str, Candidate], chosen: list[str]) -> dict[str, dict]:
        """One Sol medium call per chosen draft (ids CRITIQUE_ID + 1, + 2, + 3 in the order base, others): its own strengths
        and weaknesses against the target, up to 6 each. A draft whose call fails keeps its notes from the joint critique."""
        image = lambda b: {"type": "input_image", "image_url": data_url(b), "detail": "high"}
        calls = [Call(CRITIQUE_ID + 1 + k, SOL, prompts.DRAFT_NOTES_SYSTEM,
                      [{"type": "input_text", "text": "TARGET:"}, self.target, *self.closeup,
                       {"type": "input_text", "text": "CANDIDATE FRONT VIEWS:"}, image(by[label].front),
                       {"type": "input_text", "text": "CANDIDATE GRID:"}, image(by[label].sides),
                       {"type": "input_text", "text": prompts.DRAFT_NOTES_USER}],
                      "medium", SELECT_MAX_OUTPUT, text=prompts.DRAFT_NOTES_SCHEMA)
                 for k, label in enumerate(chosen)]
        found: dict[str, dict] = {}
        for label, reply in zip(chosen, self.run_stage(pool, calls), strict=True):
            try:
                answer = json.loads(reply.output_text) if reply is not None else None
                found[label] = {"label": label, "strengths": [str(x) for x in answer["strengths"]][:6],
                                "weaknesses": [str(x) for x in answer["weaknesses"]][:6]}
            except (ValueError, TypeError, KeyError, AttributeError):
                continue
        return found

    def fit_rest(self, base: list[Step], index: int, module: Candidate) -> list[Step]:
        """Before round `index` + 1: the fullest plan for the rounds left that the credits and calls left allow. From the plan
        as written, these give way in order until every remaining call is forecast to pass the budget guard: merge calls
        (latest round first, and never more than the calls left allow), Sol xhigh rounds to Sol high (latest first, down to
        half of them), Astra rounds to Sol xhigh (latest first), then the other xhigh rounds. Rounds are not dropped here:
        the guard refuses what still does not fit. Recomputed every round from the written plan, so room that cheaper
        replies leave is used again."""
        rest = list(base[index:])
        spare = CALL_LIMIT - self.budget.calls - 3 * len(rest) - CALL_RESERVE
        for i, step in enumerate(rest):
            if step.merge:
                if spare > 0:
                    spare -= 1
                else:
                    rest[i] = replace(step, merge=False)
        chars = len(module.raw) * (1 + (MODULE_GROWTH - 1) * len(rest) / 9)
        size = chars / MODULE_CHARS_PER_TOKEN
        ratio = min(1.0, max(PATCH_FLOOR, sum(self.patch_ratios) / len(self.patch_ratios))) if self.patch_ratios else PATCH_PRIOR
        usable = CREDIT_LIMIT * (1 - SAFETY) - self.end_reserve
        text = int(len(self.instructions) + chars + len(prompts.REWRITE_PATCH) + 400)
        judge = worst_case(SOL, 4000, 9, SELECT_MAX_OUTPUT)

        def rewrite_cost(step: Step) -> float:
            model, effort = step.rewrites[0]
            reasoning, other = ROUND_COST.get((model, effort), ROUND_COST[(SOL, "xhigh")])
            weights = PRICING["models"][model]
            return (weights["input_credits_per_token"] * (other + size)
                    + weights["output_credits_per_token"] * (reasoning + size * (ratio if step.patch else 1.0)))

        weights = PRICING["models"][SOL]
        merge_cost = weights["input_credits_per_token"] * (MERGE_COST[1] + 2 * size) + weights["output_credits_per_token"] * (MERGE_COST[0] + size)

        def fits() -> bool:
            spent = self.budget.credits
            for step in rest:
                if not step.rewrites:
                    continue
                model, effort = step.rewrites[0]
                cap = self.astra_cap if model == ASTRA else EFFORT_MAX_OUTPUT.get(effort, GENERATE_MAX_OUTPUT)
                if spent + worst_case(model, text, 7, cap) > usable:
                    return False
                spent += rewrite_cost(step)
                if step.merge:
                    if spent + worst_case(SOL, int(text + chars), 12, GENERATE_MAX_OUTPUT) > usable:
                        return False
                    spent += merge_cost
                if spent + 2 * judge > usable:
                    return False
                spent += 2 * SELECT_CALL_CREDITS + (SELECT_EXTRA_CREDITS if step.merge else 0)
            return True

        merges = [i for i in range(len(rest) - 1, -1, -1) if rest[i].merge]
        xhigh = [i for i in range(len(rest) - 1, -1, -1) if rest[i].rewrites and rest[i].rewrites[0] == (SOL, "xhigh")]
        astra = [i for i in range(len(rest) - 1, -1, -1) if rest[i].rewrites and rest[i].rewrites[0][0] == ASTRA]
        lowered = len(xhigh) // 2
        moves = ([("merge", i) for i in merges] + [("high", i) for i in xhigh[:lowered]]
                 + [("xhigh", i) for i in astra] + [("high", i) for i in xhigh[lowered:]])
        for kind, i in moves:
            if fits():
                break
            if kind == "merge":
                rest[i] = replace(rest[i], merge=False)
            else:
                rest[i] = replace(rest[i], rewrites=((SOL, kind),))
        return rest

    def judge_pick(self, pool: ThreadPoolExecutor, parent: Candidate, child: Candidate, request_id: int) -> bool:
        """Whether the child is kept: the judge's first-stage question on the left view (parent shown first) and on the right
        view (child shown first). The child stays unless the parent's mean penalty is lower by more than the judge's draw
        threshold; with no usable reply the parent stays. The replies' issues texts are left in self.gate_issues."""
        self.gate_issues = []
        self.last_gaps = []
        if len(parent.shots) < 2 or len(child.shots) < 2:
            return False
        image = lambda b: {"type": "input_image", "image_url": data_url(b), "detail": "high"}
        asks = ((parent.shots[0], child.shots[0], "slightly left of the front", True),
                (child.shots[1], parent.shots[1], "slightly right of the front", False))
        calls = [Call(request_id + offset, SOL, prompts.JUDGE_SYSTEM, [
            {"type": "input_text", "text": "Reference image (target object):"}, self.target,
            {"type": "input_text", "text": "3D model 1:"}, image(first),
            {"type": "input_text", "text": "3D model 2:"}, image(second),
            {"type": "input_text", "text": prompts.JUDGE_USER.format(angle_desc=angle)}], SELECT_EFFORT, JUDGE_MAX_OUTPUT,
            text=prompts.judge_schema()) for offset, (first, second, angle, _) in enumerate(asks)]
        gaps = []  # the parent's penalty minus the child's, per reply
        for (_, _, _, parent_first), reply in zip(asks, self.run_stage(pool, calls), strict=True):
            try:
                answer = json.loads(reply.output_text) if reply is not None else None
                one, two = float(answer["penalty_1"]), float(answer["penalty_2"])
            except (ValueError, TypeError, KeyError, AttributeError):
                continue
            gaps.append(one - two if parent_first else two - one)
            self.gate_issues.append((str(answer.get("issues", "")), parent_first))
        self.last_gaps = gaps
        return bool(gaps) and sum(gaps) / len(gaps) >= -JUDGE_DRAW

    def feedback(self, step: Step, parent: Candidate, position: int = 0) -> str:
        """Extra text for a rewrite: the selector's fixes for the parent, the earlier rounds and the lineage's last gate notes,
        when the step asks for them."""
        extra = ""
        if step.feed_fixes and parent.fixes:
            extra += prompts.FIXES_BLOCK.format(fixes="\n".join(f"- {fix}" for fix in parent.fixes))
        if step.feed_diffs and step.part_memory and self.part_changes:
            extra += parts_memory(self.part_changes[-4:], parent.raw)
        elif step.feed_diffs and self.changes:
            lines = []
            for index, change, kept in self.changes[-4:]:
                outcome = "kept" if kept else "rejected, so the module before it was kept"
                lines.append(f"- Round {index + 1}, {outcome}:\n{change}")
            extra += prompts.CHANGES_BLOCK.format(changes="\n".join(lines))
        if step.feed_history and self.history:
            lines = []
            for index, notes, kept in self.history[-4:]:
                bullets = [line.strip(" -*\t") for line in notes.splitlines() if line.strip(" -*\t")][:5]
                outcome = "kept" if kept else "rejected, so the module before it was kept"
                lines.append(f"- Round {index + 1}, {outcome}: " + " / ".join(bullets)[:400])
            extra += prompts.HISTORY_BLOCK.format(history="\n".join(lines))
        if step.gate_notes:
            extra += self.gate_notes.get(position, "")
        return extra

    def fits_keeping(self, call: Call) -> bool:
        """Whether the budget admits this rewrite and still its two gate calls."""
        text_chars = len(call.instructions) + sum(len(c.get("text", "")) for c in call.content)
        images = sum(1 for c in call.content if c["type"] == "input_image")
        return self.budget.allows([worst_case(call.model, text_chars, images, call.max_output_tokens)], keep_calls=2,
                                  keep_credits=2 * SELECT_CALL_CREDITS)

    def fits(self, call: Call) -> bool:
        """Whether the budget would admit this call now."""
        text_chars = len(call.instructions) + sum(len(c.get("text", "")) for c in call.content)
        images = sum(1 for c in call.content if c["type"] == "input_image")
        return self.budget.allows([worst_case(call.model, text_chars, images, call.max_output_tokens)])

    def run_stage(self, pool: ThreadPoolExecutor, calls: list[Call]) -> list[Response | None]:
        """Reserve budget for every call (main thread, fixed order), then dispatch them concurrently."""
        admitted: list[Call | None] = []
        for call in calls:
            text_chars = len(call.instructions) + sum(len(c.get("text", "")) for c in call.content)
            images = sum(1 for c in call.content if c["type"] == "input_image")
            call.estimate = worst_case(call.model, text_chars, images, call.max_output_tokens)
            admitted.append(call if self.budget.reserve(call.estimate) else None)
        futures = [pool.submit(self._dispatch, call) if call is not None else None for call in admitted]
        return [future.result() if future is not None else None for future in futures]

    def _dispatch(self, call: Call) -> Response | None:
        usage = None
        params: dict[str, Any] = {
            "model": call.model,
            "store": False,
            "service_tier": "default",
            "reasoning": {"effort": call.effort},
            "max_output_tokens": call.max_output_tokens,
            "instructions": call.instructions,
            "input": cast(ResponseInputParam, [{"role": "user", "content": call.content}]),
        }
        if call.text is not None:
            params["text"] = call.text
        try:
            result = self._create(call.request_id, params)
            usage = result.usage
            if usage is None:
                raise CallFailed(f"call {call.request_id}: reply without usage")
            # A failed or incomplete reply with usage is a saved response, so replay returns it too.
            return result if result.status == "completed" else None
        except APIConnectionError as error:
            if getattr(error.__cause__, "code", None) == "capture_failed":
                return None  # a recorded failed capture fails the same way on every replay: the call is lost, the prompt goes on
            raise  # the witness reports delivery failures and timeouts this way; the runtime recovers the call
        except APIError as error:
            raise CallFailed(f"call {call.request_id}: {error}") from error
        finally:
            self.budget.settle(call.estimate, call.model, usage)

    def _create(self, request_id: int, params: dict[str, Any]) -> Response:
        """A slow capture can outlast the client's wait; repeating the request joins it without paying again."""
        waits = iter(OVERLOAD_WAITS)
        for attempt in range(JOIN_ATTEMPTS + len(OVERLOAD_WAITS)):
            try:
                return self.calls.create(request_id=request_id, **params)
            except APITimeoutError:
                if attempt == JOIN_ATTEMPTS - 1:
                    raise
            except APIError as error:
                wait = next(waits, None)
                if wait is None or not any(sign in str(error) for sign in OVERLOADED):
                    raise
                time.sleep(wait)
        raise AssertionError("unreachable")

    def module_call(self, request_id: int, model: str, effort: str, extra: list[dict[str, Any]],
                    start: str = "plain") -> Call:
        target = prompts.TARGET_INVENTORY if start == "inventory" else prompts.TARGET_PROPORTIONS if start == "proportions" else prompts.TARGET
        content = [{"type": "input_text", "text": target}, self.target, *self.closeup, *extra]
        cap = self.astra_cap if model == ASTRA else EFFORT_MAX_OUTPUT.get(effort, GENERATE_MAX_OUTPUT)
        return Call(request_id, model, self.instructions, content, effort, cap)

    def rewrite_call(self, request_id: int, model: str, effort: str, parent: Candidate, focus: str = "", extra: str = "",
                     patch_edit: bool = False) -> Call:
        views = [{"type": "input_image", "image_url": data_url(view), "detail": "high"} for view in parent.views]
        call = self.module_call(request_id, model, effort, [
            {"type": "input_text", "text": "Current module, in order: 30 degrees left, 30 degrees right, from slightly below, from above; then the second-stage grid."},
            *views,
            {"type": "input_image", "image_url": data_url(parent.sides), "detail": "high"},
            {"type": "input_text", "text": (
                prompts.REWRITE_PATCH if patch_edit else prompts.REWRITE).format(
                source=parent.raw, focus=prompts.REWRITE_FOCUS[focus] + extra)},
        ])
        if patch_edit and self.instructions == prompts.GENERATE_CHAIN + self.text_block:
            call.instructions = prompts.GENERATE_CHAIN_PATCH + self.text_block
        return call

    # ----- rendering -----

    def render_module(self, name: str, source: str, raw: str = "") -> Candidate | tuple[str, str]:
        """A rendered candidate, or (source, validation errors) when the module is rejected."""
        try:
            front = self.renderer.render(source, FRONT_JUDGE)
            views = zoomed_views(front)
            grid = to_jpeg(self.renderer.render(source, GRID_VIEW))
        except RenderRejected as rejection:
            return source, rejection.detail_json
        candidate = Candidate(name, source, view_sheet(views), grid, raw, views)
        if self.keep_shots:
            candidate.shots = judge_shots(front)[:2]
        return candidate

    def modules(self, pool: ThreadPoolExecutor, calls: list[Call], names: list[str],
                bases: dict[int, str] | None = None) -> list[Candidate | None]:
        """Run calls as one stage and render the replies in order; rejected modules get one repair in a second stage."""
        results: list[Candidate | None] = [None] * len(calls)
        rejected: list[tuple[int, str, str]] = []
        for index, reply in enumerate(self.run_stage(pool, calls)):
            if reply is not None and bases is not None and index in bases:
                applied = patch.apply(bases[index], reply.output_text, extract_source)
                raw = applied.code if applied.code is not None and _EXPORT.search(applied.code) else None
                self.patch_log.append({"name": names[index], "applied": applied.applied, "skipped": len(applied.skipped),
                                       "full": applied.full, "used": raw is not None})
                if raw is not None:
                    self.patch_ratios.append(1.0 if applied.full else _visible_tokens(reply) / max(1.0, len(bases[index]) / MODULE_CHARS_PER_TOKEN))
            else:
                raw = extract_source(reply.output_text) if reply is not None else None
            if raw is None:
                continue
            outcome = self.render_module(names[index], normalize(raw, self.wrapper), raw)
            if isinstance(outcome, Candidate):
                outcome.notes = reply.output_text.split("```")[0].strip()[:2000]
                outcome.visible_tokens = _visible_tokens(reply)
                results[index] = outcome
            else:
                rejected.append((index, raw, outcome[1]))
        repairs = [
            self.module_call(calls[index].request_id + REPAIR_OFFSET, SOL, calls[index].effort, [
                {"type": "input_text", "text": prompts.REPAIR.format(errors=errors, source=raw)}])
            for index, raw, errors in rejected
        ]
        kept_repairs = [(item, call) for item, call in zip(rejected, repairs) if self.fits_keeping(call)]  # never eat the gate reserve
        rejected, repairs = [item for item, _ in kept_repairs], [call for _, call in kept_repairs]
        for (index, _, _), reply in zip(rejected, self.run_stage(pool, repairs), strict=True):
            raw = extract_source(reply.output_text) if reply is not None else None
            if raw is not None:
                outcome = self.render_module(names[index], normalize(raw, self.wrapper), raw)
                if isinstance(outcome, Candidate):
                    results[index] = outcome
        return results

    # ----- selection -----

    @staticmethod
    def parse_judgement(labels: dict[str, Candidate], replies: list[Response | None]) -> dict[str, Judgement]:
        """Average each candidate's score over the replies; lower is better. Unscored candidates are absent."""
        scores: dict[str, list[float]] = {}
        fixes: dict[str, list[str]] = {}
        for reply in replies:
            if reply is None:
                continue
            try:
                entries = json.loads(reply.output_text)["candidates"]
            except (ValueError, KeyError, TypeError):
                continue
            seen = set()
            for entry in entries:
                label = entry.get("label")
                if label not in labels or label in seen:
                    continue
                seen.add(label)
                penalties = [entry[k] for k in ("front_left", "front_right", "front_below", "front_above")]
                score = sum(min(10, max(0, int(p))) for p in penalties) / 4
                if int(entry["garbage_sides"]) >= 3:
                    score += GARBAGE_PENALTY
                if "grid" in entry:
                    score += GRID_WEIGHT * min(10, max(0, int(entry["grid"])))
                scores.setdefault(label, []).append(score)
                fixes.setdefault(label, []).extend(str(f) for f in entry.get("fixes", [])[:6])
        return {
            labels[label].name: Judgement(sum(values) / len(values), list(dict.fromkeys(fixes[label]))[:8])
            for label, values in scores.items()
        }

    def scores(self, pool: ThreadPoolExecutor, candidates: list[Candidate], request_id: int,
               instructions: str = prompts.SELECT_CLOSE) -> dict[str, Judgement]:
        """Score candidates twice in opposite orders on the front views and the grid; lower is better."""
        ordered = candidates.copy()
        random.Random(f"{self.seed}:{self.digest}:{request_id}").shuffle(ordered)
        # the mirrored call lists the candidates in reverse AND relabels them, so no candidate keeps its letter or its place
        maps = [{chr(65 + i): candidate for i, candidate in enumerate(order)} for order in (ordered, ordered[::-1])]
        calls = []
        for offset, labels in enumerate(maps):
            content: list[dict[str, Any]] = [{"type": "input_text", "text": "TARGET:"}, self.target, *self.closeup]
            for label in labels:
                content += [
                    {"type": "input_text", "text": f"CANDIDATE {label} FRONT VIEWS:"},
                    {"type": "input_image", "image_url": data_url(labels[label].front), "detail": "high"},
                    {"type": "input_text", "text": f"CANDIDATE {label} GRID:"},
                    {"type": "input_image", "image_url": data_url(labels[label].sides), "detail": "high"},
                ]
            calls.append(Call(request_id + offset, SOL, instructions, content, SELECT_EFFORT, SELECT_MAX_OUTPUT,
                              text=prompts.select_close_schema(list(labels))))
        parts = [self.parse_judgement(labels, [reply]) for labels, reply in zip(maps, self.run_stage(pool, calls), strict=True)]
        judgements = {}
        for name in dict.fromkeys(name for part in parts for name in part):
            got = [part[name] for part in parts if name in part]
            judgements[name] = Judgement(sum(j.score for j in got) / len(got), list(dict.fromkeys(f for j in got for f in j.fixes))[:8])
        for candidate in candidates:
            if candidate.name in judgements:
                candidate.fixes = judgements[candidate.name].fixes
        return judgements

    def select(self, pool: ThreadPoolExecutor, candidates: list[Candidate], parents: set[str], keep: int,
               request_id: int) -> list[Candidate]:
        """The best `keep` candidates. Ties and unjudged candidates keep list order, so list children before parents."""
        if len(candidates) <= keep:
            return candidates
        judgements = self.scores(pool, candidates, request_id)
        if not judgements and parents:  # no verdict at all: an unjudged child must not replace its parent
            return ([c for c in candidates if c.name in parents] + [c for c in candidates if c.name not in parents])[:keep]

        def rank(item: tuple[int, Candidate]) -> tuple[float, int]:
            index, candidate = item
            judgement = judgements.get(candidate.name)
            score = judgement.score if judgement else 99.0
            return (score + (PARENT_MARGIN if candidate.name in parents else 0.0), index)

        return [candidate for _, candidate in sorted(enumerate(candidates), key=rank)[:keep]]

    # ----- run -----

    def run_stages(self, plan: StagePlan) -> str:
        self.wrapper = chain_wrapper(plan.fill, plan.outline_fit)
        self.keep_shots = any(step.judge_pick for step in plan.steps) or plan.merge_gate
        closeup = object_closeup(self.image)
        if closeup is not None:
            self.closeup = [{"type": "input_image", "image_url": data_url(closeup), "detail": "high"}]
        with ThreadPoolExecutor(max_workers=8, thread_name_prefix="miner404") as pool:
            if plan.text_readout:  # every module-writing call gets the photo's text, letter by letter
                self.text_block = self.read_text(pool)
                self.instructions = self.instructions + self.text_block
            calls = [self.module_call(DRAFT_ID + i, draft.model, draft.effort, [], draft.start)
                     for i, draft in enumerate(plan.drafts)]
            survivors = [c for c in self.modules(pool, calls, [f"d{i}" for i in range(len(calls))]) if c is not None]
            if not survivors:  # one more attempt on the cheaper model before giving up on the prompt
                calls = [self.module_call(REDRAFT_ID + i, SOL, "high", [], draft.start)
                         for i, draft in enumerate(plan.drafts[:3])]
                survivors = [c for c in self.modules(pool, calls, [f"e{i}" for i in range(len(calls))]) if c is not None]
            if not survivors:
                return fallback_module(self.image)
            self.best_so_far = survivors[0].source
            if plan.draft_keep:
                drafts = survivors
                survivors = self.drafts_kept(pool, survivors, plan)
                if plan.merge_pick:
                    picked = survivors[0]
                    merged = self.merged_pick(pool, drafts, picked, plan.draft_notes, plan.merge_views)
                    if merged is not picked and (plan.merge_gate or plan.unstretch):
                        merged.parent = picked  # so a later walk back to a clean ancestor can reach the pick
                    if merged is not picked and plan.merge_gate:
                        kept = self.judge_pick(pool, picked, merged, MERGE_GATE_ID)
                        self.trace["merge_gate"] = {"picked": picked.name, "merged": merged.name, "kept_merged": kept,
                                                    "gaps": list(self.last_gaps), "picked_source": picked.source,
                                                    "merged_source": merged.source}
                        merged = merged if kept else picked
                    survivors = [merged, *survivors[1:]]
                self.best_so_far = survivors[0].source
            steps = list(plan.steps)
            for index in range(len(steps)):
                if plan.replan and index:
                    steps[index:] = self.fit_rest(list(plan.steps), index, survivors[0])
                step = steps[index]
                survivors = self.advance(pool, survivors, step, index)
                if plan.budget_plan and index == 0:
                    self.astra_last = plan.astra_last
                    self.plan_rounds = plan.plan_rounds
                    steps = self.fit_plan(steps, survivors[0])
                self.best_so_far = survivors[0].source
            winner = self.select(pool, survivors, set(), 1, FINAL_SELECT_ID)[0]
            self.best_so_far = winner.source
            for index in range(len(plan.steps), len(plan.steps) + plan.post_pick_steps):
                kept = self.post_pick(pool, winner, index, plan.post_pick_effort)
                if kept is None:  # the budget refused the rewrite or it gave no valid module: nothing is scored, no more steps
                    break
                winner = kept
                self.best_so_far = winner.source
            if plan.check:
                winner = self.checked(pool, winner)
                self.best_so_far = winner.source
            if plan.unstretch:
                winner = self.unstretched(pool, winner)
                self.best_so_far = winner.source
            # Finish: the bake and the uniform fit only; nothing turns, moves, stretches or recolours the object.
            return self.fitted_last(winner, plan) if plan.outline_fit_last else winner.source

    def read_text(self, pool: ThreadPoolExecutor) -> str:
        """StagePlan.text_readout: one Sol high call (TEXT_READ_ID) that transcribes the photo's visible text. Returns the
        block appended to the module-writing system text (prompts.TEXT_BLOCK, up to 12 items), or "" when there is no
        legible text or the reply cannot be read."""
        call = Call(TEXT_READ_ID, SOL, prompts.TEXT_READ_SYSTEM,
                    [{"type": "input_text", "text": prompts.TEXT_READ_USER}, self.target, *self.closeup],
                    "high", TEXT_READ_MAX_OUTPUT, text=prompts.text_read_schema())
        try:
            reply = self.run_stage(pool, [call])[0]
            items = json.loads(reply.output_text)["texts"] if reply is not None else []
        except (ValueError, TypeError, KeyError, AttributeError):
            return ""
        lines = []
        for item in items[:12]:
            text = str(item.get("text", "")).strip()
            if text and "illegible" not in text.lower() and not (text.startswith("[") and text.endswith("]")):
                lines.append(f'- "{text}" on {item.get("where", "")}; colour: {item.get("colour", "")}; style: '
                             f'{item.get("style", "")}; size: {item.get("size", "")}')
        self.trace["text_readout"] = {"items": len(items), "kept": len(lines), "lines": lines}
        return prompts.TEXT_BLOCK + "\n".join(lines) if lines else ""

    def unstretched(self, pool: ThreadPoolExecutor, winner: Candidate) -> Candidate:
        """The chosen module without a non-uniform scale on the whole object (stretches_whole_object). Up to two Sol xhigh
        rewrites (UNSTRETCH_IDS) move the stretch into the numbers that define the parts; a fix counts when it no longer
        stretches the whole object and has no more non-uniform scale calls than before. Otherwise the latest module of the
        lineage without such a scale is shipped, or the module itself when there is none."""
        if not stretches_whole_object(winner.raw):
            return winner
        record: dict[str, Any] = {"stretched": winner.name, "tries": []}
        self.trace["unstretch"] = record
        for request_id, text in zip(UNSTRETCH_IDS, (prompts.UNSTRETCH_FIRST, prompts.UNSTRETCH_SECOND), strict=True):
            call = self.rewrite_call(request_id, SOL, "xhigh", winner, "", " " + text)
            if not self.fits(call):
                record["tries"].append({"id": request_id, "outcome": "refused by the budget"})
                break
            fixed = self.modules(pool, [call], [f"fx{request_id}"])[0]
            if fixed is not None and not stretches_whole_object(fixed.raw) \
                    and nonuniform_scales(fixed.raw) <= nonuniform_scales(winner.raw):
                fixed.parent = winner.parent
                record["tries"].append({"id": request_id, "outcome": "fixed"})
                record["shipped"] = fixed.name
                return fixed
            record["tries"].append({"id": request_id, "outcome": "no module" if fixed is None else "still stretched"})
        clean = winner.parent
        while clean is not None and stretches_whole_object(clean.raw):
            clean = clean.parent
        record["shipped"] = clean.name if clean is not None else winner.name
        return clean if clean is not None else winner

    def fitted_last(self, winner: Candidate, plan: StagePlan) -> str:
        """The finished module with the outline fit, or as it is if the fit is rejected or changes the selected views."""
        if not winner.raw:
            return winner.source
        source = normalize(winner.raw, chain_wrapper(plan.fill, True, plan.matrix_reset))
        try:
            front = self.renderer.render(source, FRONT_JUDGE)
        except RenderRejected:
            return winner.source
        return source if views_match(zoomed_views(front), winner.views, FIT_VIEW_LIMIT) else winner.source

    def drafts_kept(self, pool: ThreadPoolExecutor, drafts: list[Candidate], plan: StagePlan) -> list[Candidate]:
        ordered = self.select(pool, drafts, set(), len(drafts) - 1 if plan.draft_each_start and len(drafts) > plan.draft_keep else plan.draft_keep, SELECT_ID)
        if not plan.draft_each_start or len(drafts) <= plan.draft_keep:
            return ordered
        kept, starts = [], set()
        for draft in ordered:
            start = plan.drafts[int(draft.name[1:])].start
            if start not in starts:
                starts.add(start)
                kept.append(draft)
        kept += [draft for draft in ordered if draft not in kept]
        return kept[:plan.draft_keep]

    def advance(self, pool: ThreadPoolExecutor, survivors: list[Candidate], step: Step, index: int) -> list[Candidate]:
        select_id = SELECT_ID + 10 * (index + 1)
        if not step.rewrites and not step.lineage:
            parents = [c.parent for c in survivors if c.parent is not None]
            return self.select(pool, [*survivors, *parents], {p.name for p in parents}, step.keep or 1, select_id)
        calls, names, owners = [], [], []
        bases: dict[int, str] = {}
        for position, parent in enumerate(survivors):
            rewrites = (step.lineage[position % len(step.lineage)],) if step.lineage else step.rewrites
            focus = step.focus[position % len(step.focus)] if step.focus else ""
            for number, (model, effort) in enumerate(rewrites):
                request_id = REWRITE_BASE * (index + 1) + 10 * position + number
                if step.feed_fixes and not parent.fixes:
                    parent.fixes = self.reviewed(pool, parent, REVIEW_ID + 10 * (index + 1) + position)
                extra = self.feedback(step, parent, position) + step.nudge
                call = self.rewrite_call(request_id, model, effort, parent, focus, extra, step.patch)
                if step.fallback and not self.fits_keeping(call):
                    call = self.rewrite_call(request_id, *step.fallback, parent, focus, extra, step.patch)
                if not self.fits_keeping(call):  # the gate's calls and credits are kept: a late step that would eat them is skipped
                    continue
                if step.patch:
                    bases[len(calls)] = parent.raw
                calls.append(call)
                names.append(f"r{index}.{position}.{number}")
                owners.append(position)
        children = self.modules(pool, calls, names, bases if step.patch else None)
        for owner, child in zip(owners, children, strict=True):
            if child is not None:
                child.parent = survivors[owner]
        if step.each_lineage and step.judge_pick:
            kept = list(survivors)
            for owner, child in zip(owners, children, strict=True):
                if child is not None:
                    if self.judge_pick(pool, survivors[owner], child, select_id + 2 * owner):
                        kept[owner] = child
                    self.gate_notes[owner] = gate_note(self.gate_issues, kept[owner] is child)
                    self.history.append((index, child.notes, kept[owner] is child))
                    self.changes.append((index, code_changes(survivors[owner].raw, child.raw), kept[owner] is child))
                    self.part_changes.append((index, changed_parts(survivors[owner].raw, child.raw), kept[owner] is child))
            return kept
        if step.each_lineage:
            merged: list[Candidate | None] = [None] * len(children)
            if step.merge:
                mcalls, mnames, mslots = [], [], []
                for k, (owner, child) in enumerate(zip(owners, children, strict=True)):
                    if child is not None:
                        mcalls.append(self.merge_call(REWRITE_BASE * (index + 1) + 50 + 10 * owner, survivors[owner], child))
                        mnames.append(f"m{index}.{owner}"); mslots.append(k)
                for k, candidate in zip(mslots, self.modules(pool, mcalls, mnames) if mcalls else [], strict=True):
                    if candidate is not None:
                        candidate.parent = survivors[owners[k]]
                        merged[k] = candidate
            offered = [c for c in children if c is not None] + [m for m in merged if m is not None]
            judgements = self.scores(pool, [*offered, *survivors], select_id)
            kept = list(survivors)
            for k, (owner, child) in enumerate(zip(owners, children, strict=True)):
                offers = [c for c in (child, merged[k]) if c is not None and judgements.get(c.name) is not None]
                if not offers:
                    continue
                best = min(offers, key=lambda c: judgements[c.name].score)
                mine, parent = judgements[best.name], judgements.get(survivors[owner].name)
                if parent is not None and mine.score <= parent.score + PARENT_MARGIN and not (step.tie_parent and mine.score == parent.score):
                    kept[owner] = best
            for owner, child in zip(owners, children, strict=True):
                if child is not None:
                    self.history.append((index, child.notes, kept[owner] is child))
                    self.changes.append((index, code_changes(survivors[owner].raw, child.raw), kept[owner] is child))
                    self.part_changes.append((index, changed_parts(survivors[owner].raw, child.raw), kept[owner] is child))
            return kept
        if step.keep:
            valid = [child for child in children if child is not None]
            return self.select(pool, [*valid, *survivors], {c.name for c in survivors}, step.keep, select_id)
        newest = list(survivors)
        for owner, child in zip(owners, children, strict=True):
            if child is not None:
                newest[owner] = child
        return newest

    def post_pick(self, pool: ThreadPoolExecutor, winner: Candidate, index: int, effort: str = "xhigh") -> Candidate | None:
        """One more rewrite of the final pick, judged against it as in an each_lineage step: the child is kept unless the
        parent leads by PARENT_MARGIN. None when the budget refuses the rewrite or it yields no valid module: nothing is scored."""
        model = POST_PICK_REWRITE[0]
        call = self.rewrite_call(REWRITE_BASE * (index + 1), model, effort, winner)
        child = self.modules(pool, [call], [f"r{index}.0.0"])[0]
        if child is None:
            return None
        child.parent = winner
        judgements = self.scores(pool, [child, winner], SELECT_ID + 10 * (index + 1))
        mine, parent = judgements.get(child.name), judgements.get(winner.name)
        return child if mine is not None and parent is not None and mine.score <= parent.score + PARENT_MARGIN else winner


def run(image: bytes, seed: int, calls: ModelCalls, renderer: Renderer, plan: StagePlan) -> str | None:
    pipeline = Pipeline(image, seed, calls, renderer)
    try:
        return pipeline.run_stages(plan)
    except (APIConnectionError, CallFailed, WitnessError, ExchangePending, RenderUnavailable):
        raise  # the runner tries the prompt again, reusing saved calls
    except Exception:
        # A bug in a later stage must not cost the prompt; the outcome is deterministic, so replay matches.
        return pipeline.best_so_far or fallback_module(image)


# Mean reasoning tokens and input tokens besides the module, per rewrite type.
ROUND_COST = {("gpt-6-astra", "high"): (494, 10313), ("gpt-6.1-sol", "xhigh"): (10712, 9125), ("gpt-6.1-sol", "high"): (748, 9575)}
SELECT_CALL_CREDITS = 15731
MODULE_GROWTH = 1.15
GUARD_HEADROOM = 300_000


def round_cost(rewrite: tuple[str, str], tokens: float) -> float:
    """Expected credits of one rewrite round (the rewrite and its two selection calls) for a module of `tokens` tokens."""
    model, effort = rewrite
    reasoning, base = ROUND_COST.get((model, effort), ROUND_COST[("gpt-6.1-sol", "xhigh")])
    weights = PRICING["models"][model]
    size = tokens * MODULE_GROWTH
    return (weights["input_credits_per_token"] * (base + size) + weights["output_credits_per_token"] * (reasoning + size)
            + 2 * SELECT_CALL_CREDITS)


MODULE_CHARS_PER_TOKEN = 2.85
PATCH_FLOOR = 0.4  # the least a patch-edit reply is taken to cost, as a share of the whole module
PATCH_PRIOR = 0.6  # that share before any patch-edit reply of this prompt has been seen
MERGE_COST = (748, 11000)  # a round's merge call: reasoning tokens, and input tokens besides the two modules
SELECT_EXTRA_CREDITS = 12000  # a third candidate in the round's two selection calls
def judge_shots(front: bytes) -> list[bytes]:
    """The four front views as the judge sees them: the tiles of the gap-free front render, uncropped."""
    image = Image.open(io.BytesIO(front)).convert("RGB")
    width, height = image.size
    shots = []
    for x, y in ((0, 0), (width // 2, 0), (0, height // 2), (width // 2, height // 2)):
        buffer = io.BytesIO()
        image.crop((x, y, x + width // 2, y + height // 2)).save(buffer, "PNG")
        shots.append(buffer.getvalue())
    return shots


def _visible_tokens(reply: object) -> int:
    usage = getattr(reply, "usage", None)
    if usage is None:
        return 0
    get = (lambda obj, key: obj.get(key) if isinstance(obj, dict) else getattr(obj, key, None))
    out = get(usage, "output_tokens") or 0
    details = get(usage, "output_tokens_details")
    reasoning = (get(details, "reasoning_tokens") or 0) if details is not None else 0
    return max(0, int(out) - int(reasoning))


def code_changes(old: str, new: str, limit: int = 10) -> str:
    """The changed code lines from old to new (removed with -, added with +), at most `limit`, each shortened."""
    lines = [line for line in difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=0)
             if line[:1] in "+-" and not line.startswith(("+++", "---")) and line[1:].strip()]
    shown = [f"  {line[0]} {line[1:].strip()[:110]}" for line in lines[:limit]]
    if len(lines) > limit:
        shown.append(f"  ... and {len(lines) - limit} more changed lines")
    return "\n".join(shown) if shown else "  (no code change)"


# A line that opens a named function: `function name(`, `const name = function`, `const name = (...) =>` or `name =>`.
_FUNCTION_START = re.compile(r"^\s*(?:export\s+default\s+)?(?:function\s*\*?\s*([A-Za-z_$][\w$]*)\s*\(|(?:const|let|var)\s+"
                             r"([A-Za-z_$][\w$]*)\s*=\s*(?:function\b|(?:\([^()]*\)|[A-Za-z_$][\w$]*)\s*=>))")
_STRINGS_AND_COMMENTS = re.compile(r"//.*$|/\*.*?\*/|'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"|`(?:\\.|[^`\\])*`")


def function_of_lines(lines: list[str]) -> list[str]:
    """For each line of a module, the innermost named function it sits in, by brace depth with strings and comments left
    out: "main body" inside generate(), "top level" outside every function. Approximate for braces in multi-line strings."""
    names: list[str] = []
    stack: list[tuple[str, int]] = []
    depth, pending = 0, ""
    for line in lines:
        found = _FUNCTION_START.match(line)
        if found:
            pending = found.group(1) or found.group(2)
        names.append(pending or (stack[-1][0] if stack else "top level"))
        for char in _STRINGS_AND_COMMENTS.sub("", line):
            if char == "{":
                depth += 1
                if pending:
                    stack.append((pending, depth))
                    pending = ""
            elif char == "}":
                if stack and stack[-1][1] == depth:
                    stack.pop()
                depth = max(0, depth - 1)
        if pending and line.rstrip().endswith(";"):
            pending = ""  # an arrow function without a block body
    return ["main body" if name == "generate" else name for name in names]


def changed_parts(old: str, new: str) -> dict[str, int]:
    """The non-blank lines changed from old to new, per function of the module (new side for added and replaced lines, old
    side for removed ones), in order of first change."""
    a, b = old.splitlines(), new.splitlines()
    names_a, names_b = function_of_lines(a), function_of_lines(b)
    parts: dict[str, int] = {}
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        side, names, low, high = (a, names_a, i1, i2) if tag == "delete" else (b, names_b, j1, j2)
        for k in range(low, high):
            if side[k].strip():
                parts[names[k]] = parts.get(names[k], 0) + 1
    return parts


def parts_memory(changes: list[tuple[int, dict[str, int], bool]], current: str) -> str:
    """prompts.PARTS_BLOCK for the given rounds: the functions each rewrite changed most, and the parent's named functions
    that none of them changed."""
    rows, touched = [], set()
    for index, parts, kept in changes:
        outcome = "kept" if kept else "rejected, so the module before it was kept"
        top = sorted(parts.items(), key=lambda item: -item[1])[:8]  # a stable sort: ties stay in order of first change
        listed = ", ".join(f"{name} ({count} lines)" for name, count in top)
        if len(parts) > len(top):
            listed += f", and {len(parts) - len(top)} more"
        rows.append(f"- Round {index + 1}, {outcome}: {listed or 'no code change'}")
        touched.update(parts)
    untouched = [name for name in dict.fromkeys(function_of_lines(current.splitlines()))
                 if name not in touched and name not in ("top level", "main body")][:20]
    return prompts.PARTS_BLOCK.format(rows="\n".join(rows), untouched=", ".join(untouched) or "none")


def gate_note(issues: list[tuple[str, bool]], kept: bool) -> str:
    """The judge's notes from one gate for the lineage's next rewrite (prompts.GATE_NOTES_KEPT or _REJECTED), with "Model 1"
    and "Model 2" named by role as each call showed them; "" when the replies carried no notes."""
    parent, child = ("the previous version", "the current module") if kept else ("the current module", "the discarded rewrite")
    notes = []
    for text, parent_first in issues:
        first, second = (parent, child) if parent_first else (child, parent)
        text = re.sub(r"\b(?:3D )?[Mm]odel 1\b", "\x00", text.strip())
        text = re.sub(r"\b(?:3D )?[Mm]odel 2\b", second, text).replace("\x00", first)
        if text:
            notes.append(f"- {text[:1].upper()}{text[1:600]}")
    if not notes:
        return ""
    return (prompts.GATE_NOTES_KEPT if kept else prompts.GATE_NOTES_REJECTED).format(notes="\n".join(notes))
