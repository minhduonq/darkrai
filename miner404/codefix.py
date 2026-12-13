"""Mechanical fixes of a module the renderer rejected, for model slips that are errors as written (valid code never has
them) and need no model call to mend.

1. Garbled numbers. A number whose digits are not ASCII (`.২৬`, `1.１７５`) gets ASCII digits. A number word right after a
   decimal point that ends a number (`0. sixty`, `0.five`) or starts one where no member access can be (`: . forty`,
   `-. seventy`), on the same line, becomes its digits (`0.60`, `0.5`, `: .40`, `-.70`); a tens word may carry a unit
   (`sixty-five`). A hex number split by one space into six digits is joined (`0xbdbe be` -> `0xbdbebe`).
2. Forbidden names the module declares itself. A name the validator forbids everywhere (`window`, `self`, `module`, ...)
   that the module declares (`const window = ...`, `function self(`, a parameter) is renamed to `<name>_` (or the first
   free `<name>_<n>`) wherever it is a name; property names (`a.window`) and object keys (`{ window: 1 }`) stay. Nothing
   is renamed when a use is ambiguous (a shorthand property, a method, a getter or setter) or when the module only reads
   the global.

The work is token-level (powfix's scanner): strings, template text, comments and regular expressions are never changed.
A module none of the fixes applies to comes back byte-identical, and so does one whose result no longer scans.
"""
from __future__ import annotations

import re
import unicodedata

from .powfix import _KEYWORDS_BEFORE_EXPR, _tokens

# the validator's FORBIDDEN_IDENTIFIERS (checker identifiers.js): rejected as a binding or a reference
FORBIDDEN = frozenset({
    "eval", "Function", "setTimeout", "setInterval", "setImmediate", "queueMicrotask", "fetch", "XMLHttpRequest",
    "WebSocket", "document", "window", "navigator", "localStorage", "sessionStorage", "indexedDB", "OffscreenCanvas",
    "HTMLCanvasElement", "crypto", "Date", "performance", "Proxy", "Reflect", "WeakRef", "FinalizationRegistry",
    "SharedArrayBuffer", "Atomics", "Worker", "process", "module", "global", "globalThis", "self", "require",
})
_UNITS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
          "seventeen eighteen nineteen").split()
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_NUMBER_WORDS = {**{word: value for value, word in enumerate(_UNITS)}, **_TENS}
_DECLARE = {"const", "let", "var", "function", "class"}
_HEX = re.compile(r"0[xX]([0-9a-fA-F]+)")
_HEX_DIGITS = re.compile(r"[0-9a-fA-F]+")
_GAP = re.compile(r"[ \t]*")


def fix(source: str) -> str:
    """The source with the fixes above, or the source unchanged when none applies or the result does not scan."""
    try:
        fixed = _rename_forbidden(_fix_numbers(source))
    except Exception:  # noqa: BLE001  a fix must never cost a module
        return source
    if fixed == source or _tokens(fixed) is None:
        return source
    return fixed


def _ends_operand(source: str, token: tuple[str, int, int] | None) -> bool:
    if token is None:
        return False
    kind, start, end = token
    text = source[start:end]
    if kind in ("num", "str", "tmpl", "re"):
        return True
    if kind == "word":
        return text not in _KEYWORDS_BEFORE_EXPR
    return text in (")", "]", "}")


def _number_word(source: str, tokens: list[tuple[str, int, int]], k: int) -> tuple[int, int] | None:
    """(value, end) of the number word at token k, with a joined unit after a tens word (`sixty-five`)."""
    kind, start, end = tokens[k]
    word = source[start:end].lower()
    if kind != "word" or word not in _NUMBER_WORDS:
        return None
    value = _NUMBER_WORDS[word]
    if word in _TENS and k + 2 < len(tokens):
        dash, unit = tokens[k + 1], tokens[k + 2]
        unit_word = source[unit[1]:unit[2]].lower()
        if source[dash[1]:dash[2]] == "-" and dash[1] == end and unit[1] == dash[2] and unit_word in _UNITS[1:10]:
            return value + _UNITS.index(unit_word), unit[2]
    return value, end


def _fix_numbers(source: str) -> str:
    tokens = _tokens(source)
    if tokens is None:
        return source
    edits: list[tuple[int, int, str]] = []
    for k, (kind, start, end) in enumerate(tokens):
        text = source[start:end]
        if kind == "num" and any(ch.isdigit() and not ch.isascii() for ch in text):
            edits.append((start, end, "".join(str(unicodedata.digit(ch)) if ch.isdigit() and not ch.isascii() else ch
                                              for ch in text)))
            continue
        if k + 1 >= len(tokens):
            continue
        nxt = tokens[k + 1]
        between = source[end:nxt[1]]
        if _GAP.fullmatch(between) is None:
            continue  # a line break (or anything else) between the two tokens: leave it
        decimal_point = (kind == "num" and text.endswith(".") and not text.startswith("0x")) or (
            kind == "p" and text == "." and not _ends_operand(source, tokens[k - 1] if k else None))
        if decimal_point:
            number = _number_word(source, tokens, k + 1)
            if number is not None:
                value, word_end = number
                edits.append((start, word_end, text + str(value)))
            continue
        hexa = _HEX.fullmatch(text) if kind == "num" else None
        if hexa and between == " " and nxt[0] in ("word", "num"):
            tail = source[nxt[1]:nxt[2]]
            if _HEX_DIGITS.fullmatch(tail) and len(hexa.group(1)) + len(tail) == 6:
                edits.append((start, nxt[2], text + tail))
    return _apply(source, edits)


def _contexts(source: str, tokens: list[tuple[str, int, int]]) -> list[str]:
    """The innermost open bracket ("(", "[", "{", "${" or "" at top level) at each token."""
    stack: list[str] = []
    out: list[str] = []
    for kind, start, end in tokens:
        text = source[start:end]
        if kind in ("tmpl", "tmplh") and text.startswith("}") and stack:
            stack.pop()
        if kind == "p" and text in (")", "]", "}") and stack:
            stack.pop()
        out.append(stack[-1] if stack else "")
        if kind == "tmplh":
            stack.append("${")
        elif kind == "p" and text in ("(", "[", "{", "?.(", "?.["):
            stack.append(text[-1])
    return out


def _rename_forbidden(source: str) -> str:
    tokens = _tokens(source)
    if tokens is None:
        return source
    words = {source[s:e] for kind, s, e in tokens if kind == "word"}
    targets = sorted(words & FORBIDDEN)
    if not targets:
        return source
    contexts = _contexts(source, tokens)
    text = lambda k: source[tokens[k][1]:tokens[k][2]] if 0 <= k < len(tokens) else ""  # noqa: E731
    edits: list[tuple[int, int, str]] = []
    for name in targets:
        uses: list[int] = []
        declared = False
        ambiguous = False
        for k, (kind, start, end) in enumerate(tokens):
            if kind != "word" or source[start:end] != name:
                continue
            before, after, context = text(k - 1), text(k + 1), contexts[k]
            if before in (".", "?."):
                continue  # a property name
            if context == "{" and before in ("{", ",") and after == ":":
                continue  # an object key
            if context == "{" and (before in ("{", ",") and after in (",", "}", "(")
                                   or before in ("get", "set", "static", "async")):
                ambiguous = True  # shorthand property, destructured key, method or accessor
            if before in _DECLARE or after == "=>" or _is_parameter(tokens, contexts, source, k):
                declared = True
            uses.append(k)
        if ambiguous or not declared or not uses:
            continue
        new = f"{name}_"
        n = 1
        while new in words or new in FORBIDDEN:
            new = f"{name}_{n}"
            n += 1
        words.add(new)
        edits += [(tokens[k][1], tokens[k][2], new) for k in uses]
    return _apply(source, edits)


def _is_parameter(tokens: list[tuple[str, int, int]], contexts: list[str], source: str, k: int) -> bool:
    """Whether token k sits directly in a parameter list: `function f(a, k)`, `function (k)`, `(a, k) =>`."""
    if contexts[k] != "(":
        return False
    depth = 0
    open_at = None
    for j in range(k - 1, -1, -1):  # the "(" that opens the list holding k
        t = source[tokens[j][1]:tokens[j][2]]
        if t in (")", "]", "}"):
            depth += 1
        elif t in ("(", "[", "{", "?.(", "?.[") or tokens[j][0] == "tmplh":
            if depth == 0:
                open_at = j
                break
            depth -= 1
    if open_at is None:
        return False
    before = source[tokens[open_at - 1][1]:tokens[open_at - 1][2]] if open_at > 0 else ""
    before2 = source[tokens[open_at - 2][1]:tokens[open_at - 2][2]] if open_at > 1 else ""
    if before == "function" or before2 == "function":
        return True
    depth = 0
    for j in range(open_at + 1, len(tokens)):  # the matching ")" followed by =>
        t = source[tokens[j][1]:tokens[j][2]]
        if t in ("(", "[", "{", "?.(", "?.[") or tokens[j][0] == "tmplh":
            depth += 1
        elif t in (")", "]", "}") or (tokens[j][0] in ("tmpl", "tmplh") and t.startswith("}")):
            if depth == 0:
                return j + 1 < len(tokens) and source[tokens[j + 1][1]:tokens[j + 1][2]] == "=>"
            depth -= 1
    return False


def _apply(source: str, edits: list[tuple[int, int, str]]) -> str:
    out, last = [], 0
    for start, end, text in sorted(edits):
        if start < last:
            continue  # overlapping edits: keep the first
        out += [source[last:start], text]
        last = end
    return "".join(out) + source[last:] if out else source
