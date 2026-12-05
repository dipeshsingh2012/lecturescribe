"""
LaTeX-aware JSON parsing and corrupted math formula recovery utilities.

Handles two common failure modes when LLMs emit LaTeX math inside JSON strings:
1. Unescaped backslashes that collide with valid JSON single-character control escapes
   (\\b, \\f, \\n, \\r, \\t), such as "\\theta" -> TAB + "heta", "\\times" -> TAB + "imes",
   "\\text" -> TAB + "ext", "\\frac" -> FORMFEED + "rac", "\\beta" -> BACKSPACE + "eta",
   "\\nabla" -> NEWLINE + "abla", "\\rho" -> CR + "ho".
2. Constrained JSON grammar decoders (response_format=json_object / responseMimeType=application/json)
   dropping the leading backslash on LaTeX commands that begin with non-JSON-escape letters
   inside $...$ math spans (e.g., emitting "eta" instead of "\\eta" in "$\\theta - eta \\times \\text{gradient}$").
"""
from __future__ import annotations

import html as _html
import json
import re
from typing import Any, Dict, List, Optional, Tuple

_ASCII_WORD_RE = re.compile(r"[a-zA-Z]+")

# Tier 1: LaTeX commands starting with b, f, n, r, t that are unambiguous everywhere
# (their suffix after stripping the first letter is never a standalone English prose word
# following \n or \t, and \b / \f / bare \r never legitimately precede letters in JSON prose).
_UNAMBIGUOUS_B_SUFFIXES = (
    "ackepsilon", "ackprime", "acksim", "acksimeq", "ackslash",
    "ar", "arwedge", "ecause", "egin", "eta", "eth", "etween",
    "f", "fseries",
    "ig", "igcap", "igcup", "igg", "iggl", "iggm", "iggr",
    "igl", "igm", "igodot", "igoplus", "igotimes", "igr",
    "igsqcup", "igtriangledown", "igtriangleup", "iguplus", "igvee", "igwedge",
    "inom", "lacklozenge", "lacksquare", "lacktriangle", "lacktriangledown",
    "lacktriangleleft", "lacktriangleright",
    "m", "mod", "old", "oldsymbol", "ot", "owtie",
    "ox", "oxdot", "oxed", "oxminus", "oxplus", "oxtimes",
    "reve", "ullet", "umpeq",
)

_UNAMBIGUOUS_F_SUFFIXES = (
    "allingdotseq", "box", "lat", "orall", "rac", "rown",
)

_UNAMBIGUOUS_N_SUFFIXES = (
    "abla", "atural", "earrow", "eg", "eq", "ewcommand",
    "gtr", "Leftarrow", "leftarrow", "Leftrightarrow", "leftrightarrow",
    "leq", "leqq", "leqslant", "mid", "oindent", "olimits", "onumber",
    "orm", "ot", "otin", "prec", "preceq", "Rightarrow", "rightarrow",
    "shortmid", "shortparallel", "sim", "subseteq", "subseteqq",
    "succ", "succeq", "supseteq", "supseteqq",
    "triangleleft", "trianglelefteq", "triangleright", "trianglerighteq",
    "VDash", "Vdash", "vDash", "vdash", "warrow",
)

_UNAMBIGUOUS_R_SUFFIXES = (
    "aisebox", "angle", "brace", "brack", "ceil", "e", "eal", "estriction",
    "floor", "group", "hd", "ho",
    "ight", "ightarrow", "ightarrowtail", "ightharpoondown", "ightharpoonup",
    "ightleftarrows", "ightleftharpoons", "ightrightarrows", "ightsquigarrow",
    "ightthreetimes", "isingdotseq", "m", "moustache", "times", "ule",
    "Vert", "vert",
)

_UNAMBIGUOUS_T_SUFFIXES = (
    "anh", "au", "binom", "eX",
    "ext", "extbf", "extit", "extmd", "extnormal", "extrm",
    "extsc", "extsf", "extsl", "exttt", "extup",
    "frac", "herefore", "heta", "hickapprox", "hicksim", "hinspace",
    "ilde", "imes", "iny",
    "riangle", "riangledown", "riangleleft", "rianglelefteq",
    "riangleq", "riangleright", "rianglerighteq",
    "woheadleftarrow", "woheadrightarrow",
)

_UNAMBIGUOUS_LATEX_BFNRT_COMMANDS = frozenset(
    [f"b{s}" for s in _UNAMBIGUOUS_B_SUFFIXES]
    + [f"f{s}" for s in _UNAMBIGUOUS_F_SUFFIXES]
    + [f"n{s}" for s in _UNAMBIGUOUS_N_SUFFIXES]
    + [f"r{s}" for s in _UNAMBIGUOUS_R_SUFFIXES]
    + [f"t{s}" for s in _UNAMBIGUOUS_T_SUFFIXES]
)

# Tier 2: Short or potentially ambiguous commands (e.g., \nu vs \n + u, \to vs \t + o,
# \nexists vs \n + exists) that are treated as LaTeX commands ONLY inside math delimiters.
_MATH_ONLY_N_SUFFIXES = ("e", "exists", "i", "less", "parallel", "u")
_MATH_ONLY_T_SUFFIXES = ("ag", "an", "o", "op")

_MATH_ONLY_LATEX_BFNRT_COMMANDS = frozenset(
    [f"n{s}" for s in _MATH_ONLY_N_SUFFIXES]
    + [f"t{s}" for s in _MATH_ONLY_T_SUFFIXES]
)

# Compiled post-decode control-character recovery regexes (Tier 1: safe anywhere)
_CTRL_B_RE = re.compile("\x08(" + "|".join(sorted(_UNAMBIGUOUS_B_SUFFIXES, key=len, reverse=True)) + r")(?![a-zA-Z])")
_CTRL_F_RE = re.compile("\x0c(" + "|".join(sorted(_UNAMBIGUOUS_F_SUFFIXES, key=len, reverse=True)) + r")(?![a-zA-Z])")
_CTRL_N_RE = re.compile("\x0a(" + "|".join(sorted(_UNAMBIGUOUS_N_SUFFIXES, key=len, reverse=True)) + r")(?![a-zA-Z])")
_CTRL_R_RE = re.compile("\x0d(" + "|".join(sorted(_UNAMBIGUOUS_R_SUFFIXES, key=len, reverse=True)) + r")(?![a-zA-Z])")
_CTRL_T_RE = re.compile("\x09(" + "|".join(sorted(_UNAMBIGUOUS_T_SUFFIXES, key=len, reverse=True)) + r")(?![a-zA-Z])")

# Compiled post-decode control-character recovery regexes (Tier 2: inside math spans only)
_MATH_CTRL_N_RE = re.compile("\x0a(" + "|".join(sorted(_MATH_ONLY_N_SUFFIXES, key=len, reverse=True)) + r")(?![a-zA-Z])")
_MATH_CTRL_T_RE = re.compile("\x09(" + "|".join(sorted(_MATH_ONLY_T_SUFFIXES, key=len, reverse=True)) + r")(?![a-zA-Z])")

# Brace-taking LaTeX macros that may lose their leading backslash in constrained JSON mode
_BARE_BRACE_MACROS = (
    "text", "textbf", "textit", "textrm", "texttt", "textsf", "textnormal",
    "textup", "textmd", "textsc", "textsl",
    "frac", "dfrac", "tfrac", "sqrt",
    "mathcal", "mathbb", "mathbf", "mathrm", "mathit", "mathsf", "mathtt",
    "hat", "widehat", "bar", "overline", "underline", "vec", "tilde", "widetilde",
    "dot", "ddot", "binom", "boxed", "operatorname",
)
_BARE_BRACE_MACRO_RE = re.compile(
    r"(?<![\\a-zA-Z])(" + "|".join(sorted(_BARE_BRACE_MACROS, key=len, reverse=True)) + r")(?=\s*\{)"
)

# Protected text-mode / roman-word macros whose inner { ... } content should NOT undergo bare Greek replacement
_PROTECTED_TEXT_MACRO_RE = re.compile(
    r"(\\(?:text|textbf|textit|textrm|texttt|textsf|textnormal|textup|textmd|textsc|textsl|mathrm|mathit|mathsf|mathtt|operatorname)\s*\{[^{}]*\})"
)

# Standalone Greek letters and unambiguous LaTeX math symbols that lose their backslash in constrained JSON mode
_BARE_MATH_SYMBOLS = (
    # Lowercase Greek
    "alpha", "beta", "gamma", "delta", "epsilon", "varepsilon", "zeta", "eta",
    "theta", "vartheta", "iota", "kappa", "lambda", "mu", "nu", "xi",
    "pi", "rho", "varrho", "sigma", "varsigma", "tau", "upsilon",
    "phi", "varphi", "chi", "psi", "omega",
    # Uppercase Greek (non-ASCII-identical)
    "Gamma", "Delta", "Theta", "Lambda", "Xi", "Pi", "Sigma", "Upsilon", "Phi", "Psi", "Omega",
    # Unambiguous multi-letter math operators / symbols
    "nabla", "partial", "infty", "approx", "equiv", "propto", "simeq",
    "cdot", "cdots", "ldots", "times", "leq", "geq", "neq",
    "subseteq", "supseteq", "forall", "exists", "implies", "iff",
    "rightarrow", "leftarrow", "Rightarrow", "Leftarrow",
)
_BARE_MATH_SYMBOL_RE = re.compile(
    r"(?<![\\a-zA-Z])(" + "|".join(sorted(_BARE_MATH_SYMBOLS, key=len, reverse=True)) + r")(?![a-zA-Z])"
)

# Unified single-pass math span matcher:
# 1. $$ ... $$ display math
# 2. $ ... $ inline math (allowing \x0a only when followed by a Tier-2 math suffix like \x0au -> \nu;
#    closing $ must not be followed by a digit so "$100 and $200" currency pairs are not misread as math)
# 3. \[ ... \] display math
# 4. \( ... \) inline math
_UNIFIED_MATH_SPAN_RE = re.compile(
    r"(\$\$([\s\S]+?)\$\$"
    r"|(?<!\\|\$)\$(?!\$)((?:\\.|(?:\x0a(?:e|exists|i|less|parallel|u)(?![a-zA-Z]))|[^\n$])+?)(?<!\\)\$(?!\$|\d)"
    r"|\\\[([\s\S]+?)\\\]"
    r"|\\\(([\s\S]+?)\\\))"
)


def _has_closing_dollar_in_json_string(s: str, start_idx: int) -> bool:
    """Return True if an unescaped '$' appears before the closing unescaped '"' of the current JSON string."""
    i = start_idx
    n = len(s)
    while i < n:
        c = s[i]
        if c == "\\":
            i += 2
            continue
        if c == '"':
            return False
        if c == "$":
            return True
        i += 1
    return False


def repair_json_latex_escapes(raw_json: str) -> str:
    """
    Repair unescaped LaTeX backslashes inside JSON string literals BEFORE calling json.loads().
    Preserves valid JSON escapes (\\", \\\\, \\/, \\uXXXX, and genuine \\n / \\t / \\r whitespace)
    while doubling backslashes that belong to LaTeX commands (including \\theta, \\times, \\text,
    \\frac, \\beta, \\nabla, \\rho, \\alpha, \\eta, etc.).
    """
    if not raw_json:
        return raw_json

    out = []
    in_string = False
    in_math = False
    math_is_display = False
    i = 0
    n = len(raw_json)

    while i < n:
        c = raw_json[i]
        if not in_string:
            if c == '"':
                in_string = True
                in_math = False
                math_is_display = False
            out.append(c)
            i += 1
            continue

        # Inside a JSON string literal
        if c == '"':
            in_string = False
            in_math = False
            math_is_display = False
            out.append(c)
            i += 1
        elif c == "$":
            if i + 1 < n and raw_json[i + 1] == "$":
                if not in_math:
                    if _has_closing_dollar_in_json_string(raw_json, i + 2):
                        in_math = True
                        math_is_display = True
                elif math_is_display:
                    in_math = False
                    math_is_display = False
                out.append("$$")
                i += 2
            else:
                if not in_math:
                    if _has_closing_dollar_in_json_string(raw_json, i + 1):
                        in_math = True
                        math_is_display = False
                elif not math_is_display:
                    in_math = False
                out.append("$")
                i += 1
        elif c == "\\":
            if i + 1 >= n:
                out.append("\\\\")
                i += 1
                continue

            nxt = raw_json[i + 1]
            if nxt == "\\":
                # Already double-escaped backslash in JSON. Track \( \[ \) \] math state if applicable.
                after = raw_json[i + 2] if i + 2 < n else ""
                if after in ("(", "["):
                    in_math = True
                    math_is_display = (after == "[")
                elif after in (")", "]"):
                    in_math = False
                    math_is_display = False
                out.append("\\\\")
                i += 2
            elif nxt in ('"', "/"):
                out.append("\\" + nxt)
                i += 2
            elif (
                nxt == "u"
                and i + 5 < n
                and all(ch in "0123456789abcdefABCDEF" for ch in raw_json[i + 2 : i + 6])
            ):
                out.append(raw_json[i : i + 6])
                i += 6
            elif nxt in ("b", "f", "n", "r", "t"):
                m = _ASCII_WORD_RE.match(raw_json, i + 1)
                cmd = m.group(0) if m else nxt
                if cmd in _UNAMBIGUOUS_LATEX_BFNRT_COMMANDS or (
                    in_math and cmd in _MATH_ONLY_LATEX_BFNRT_COMMANDS
                ):
                    out.append("\\\\" + nxt)
                else:
                    out.append("\\" + nxt)
                i += 2
            else:
                # Non-JSON escape (e.g. \alpha, \eta, \sigma, \(, \[, \{, \|)
                if nxt in ("(", "["):
                    in_math = True
                    math_is_display = (nxt == "[")
                elif nxt in (")", "]"):
                    in_math = False
                    math_is_display = False
                out.append("\\\\" + nxt)
                i += 2
        else:
            out.append(c)
            i += 1

    return "".join(out)


def _repair_math_inner(math_body: str) -> str:
    """Repair Tier-2 control-char corruptions and bare LaTeX commands/symbols inside a single math span."""
    if not math_body:
        return math_body

    # 1. Recover Tier-2 control-char-mangled LaTeX commands (\to, \top, \tan, \tag, \nu, \ne, \ni, ...)
    fixed = _MATH_CTRL_T_RE.sub(lambda m: "\\t" + m.group(1), math_body)
    fixed = _MATH_CTRL_N_RE.sub(lambda m: "\\n" + m.group(1), fixed)

    # 2. Recover bare brace-taking macros outside existing protected text macros
    # First split by already-escaped protected text macros so we don't touch text inside \text{...}
    parts = _PROTECTED_TEXT_MACRO_RE.split(fixed)
    rebuilt = []
    for idx, part in enumerate(parts):
        if idx % 2 == 1:
            # Already an escaped \text{...} / \mathrm{...} / \operatorname{...} block
            rebuilt.append(part)
        else:
            rebuilt.append(_BARE_BRACE_MACRO_RE.sub(lambda m: "\\" + m.group(1), part))
    fixed = "".join(rebuilt)

    # 3. Re-split after restoring \text{...} so newly restored \text{gradient} is ALSO protected!
    parts = _PROTECTED_TEXT_MACRO_RE.split(fixed)
    final_parts = []
    for idx, part in enumerate(parts):
        if idx % 2 == 1:
            final_parts.append(part)
        else:
            final_parts.append(_BARE_MATH_SYMBOL_RE.sub(lambda m: "\\" + m.group(1), part))

    return "".join(final_parts)


def repair_corrupted_latex_text(text: str) -> str:
    """
    Heal LaTeX math formulas in an already-decoded string:
    1. Restores control characters (\\x08, \\x0c, \\x0a, \\x0d, \\x09) that resulted from
       unescaped \\beta, \\frac, \\nabla, \\rho, \\theta, \\times, \\text, etc.
    2. Inside math spans ($...$, $$...$$, \\(...\\), \\[...\\]), restores Tier-2 commands
       (\\to, \\nu, \\ne, etc.) and missing backslashes on Greek letters / operators / brace macros
       (such as "eta" -> "\\eta" and "text{gradient}" -> "\\text{gradient}").
    """
    if not text or not isinstance(text, str):
        return text

    # Step 1: Restore unambiguous control-character-mangled LaTeX commands anywhere in text
    repaired = _CTRL_B_RE.sub(lambda m: "\\b" + m.group(1), text)
    repaired = _CTRL_F_RE.sub(lambda m: "\\f" + m.group(1), repaired)
    repaired = _CTRL_N_RE.sub(lambda m: "\\n" + m.group(1), repaired)
    repaired = _CTRL_R_RE.sub(lambda m: "\\r" + m.group(1), repaired)
    repaired = _CTRL_T_RE.sub(lambda m: "\\t" + m.group(1), repaired)

    # Step 2: Inside math delimiters, restore Tier-2 commands and bare Greek / math symbols
    if "$" in repaired or "\\(" in repaired or "\\[" in repaired:
        def _replace_span(match: re.Match) -> str:
            if match.group(2) is not None:
                return f"$${_repair_math_inner(match.group(2))}$$"
            if match.group(3) is not None:
                inner = _repair_math_inner(match.group(3)).lstrip()
                inner = re.sub(r"(?<!\\)[ \t]+$", "", inner)
                return f"${inner}$"
            if match.group(4) is not None:
                return f"\\[{_repair_math_inner(match.group(4))}\\]"
            if match.group(5) is not None:
                return f"\\({_repair_math_inner(match.group(5))}\\)"
            return match.group(0)

        repaired = _UNIFIED_MATH_SPAN_RE.sub(_replace_span, repaired)

    return repaired


def safe_json_loads_with_latex(raw_text: str) -> Any:
    """
    Strip markdown code fences, repair unescaped LaTeX backslashes BEFORE json.loads,
    and parse JSON resiliently.
    """
    if not raw_text:
        raise ValueError("Empty JSON input")

    t = raw_text.strip()
    if t.startswith("```"):
        t = re.sub(r"^```(?:json)?\s*", "", t)
        t = re.sub(r"\s*```$", "", t).strip()

    repaired = repair_json_latex_escapes(t)
    try:
        return json.loads(repaired, strict=False)
    except Exception:
        pass

    # Fallback: try raw directly in case input had unusual quoting
    try:
        return json.loads(t, strict=False)
    except Exception:
        pass

    # Fallback: extract outermost JSON object or array from repaired text
    obj_match = re.search(r"\{[\s\S]*\}", repaired)
    arr_match = re.search(r"\[[\s\S]*\]", repaired)
    candidate = None
    if obj_match and arr_match:
        candidate = obj_match.group(0) if obj_match.start() <= arr_match.start() else arr_match.group(0)
    elif obj_match:
        candidate = obj_match.group(0)
    elif arr_match:
        candidate = arr_match.group(0)

    if candidate:
        return json.loads(candidate, strict=False)

    # Final fallback: aggressive non-JSON escape doubling
    fallback = re.sub(r'\\(?![/"\\bfnrt]|u[0-9a-fA-F]{4})', r"\\\\", repaired)
    return json.loads(fallback, strict=False)


def repair_latex_in_structure(obj: Any) -> Any:
    """Recursively apply repair_corrupted_latex_text to all strings in a dict/list structure."""
    if isinstance(obj, str):
        return repair_corrupted_latex_text(obj)
    if isinstance(obj, list):
        return [repair_latex_in_structure(item) for item in obj]
    if isinstance(obj, dict):
        return {k: repair_latex_in_structure(v) for k, v in obj.items()}
    return obj


# ==============================================================================
# Pure-Python LaTeX-to-HTML Renderer (for WeasyPrint Academic PDFs)
# ==============================================================================

_LATEX_SYMBOL_MAP: Dict[str, str] = {
    # Lowercase Greek
    "alpha": "&alpha;",
    "beta": "&beta;",
    "gamma": "&gamma;",
    "delta": "&delta;",
    "epsilon": "&epsilon;",
    "varepsilon": "&#603;",
    "zeta": "&zeta;",
    "eta": "&eta;",
    "theta": "&theta;",
    "vartheta": "&thetasym;",
    "iota": "&iota;",
    "kappa": "&kappa;",
    "lambda": "&lambda;",
    "mu": "&mu;",
    "nu": "&nu;",
    "xi": "&xi;",
    "pi": "&pi;",
    "varpi": "&piv;",
    "rho": "&rho;",
    "varrho": "&#1009;",
    "sigma": "&sigma;",
    "varsigma": "&sigmaf;",
    "tau": "&tau;",
    "upsilon": "&upsilon;",
    "phi": "&phi;",
    "varphi": "&#981;",
    "chi": "&chi;",
    "psi": "&psi;",
    "omega": "&omega;",
    # Uppercase Greek
    "Gamma": "&Gamma;",
    "Delta": "&Delta;",
    "Theta": "&Theta;",
    "Lambda": "&Lambda;",
    "Xi": "&Xi;",
    "Pi": "&Pi;",
    "Sigma": "&Sigma;",
    "Upsilon": "&Upsilon;",
    "Phi": "&Phi;",
    "Psi": "&Psi;",
    "Omega": "&Omega;",
    # Binary operators & relations
    "cdot": "&middot;",
    "cdots": "&#8943;",
    "ldots": "&hellip;",
    "dots": "&hellip;",
    "vdots": "&#8942;",
    "ddots": "&#8945;",
    "times": "&times;",
    "div": "&divide;",
    "pm": "&plusmn;",
    "mp": "&#8723;",
    "ast": "&#8727;",
    "star": "&#8902;",
    "circ": "&#8728;",
    "bullet": "&bull;",
    "oplus": "&oplus;",
    "otimes": "&otimes;",
    "odot": "&#8857;",
    "le": "&le;",
    "leq": "&le;",
    "leqslant": "&le;",
    "ge": "&ge;",
    "geq": "&ge;",
    "geqslant": "&ge;",
    "ne": "&ne;",
    "neq": "&ne;",
    "approx": "&asymp;",
    "thickapprox": "&asymp;",
    "equiv": "&equiv;",
    "sim": "&sim;",
    "simeq": "&#8771;",
    "cong": "&cong;",
    "propto": "&prop;",
    "ll": "&#8810;",
    "gg": "&#8811;",
    "prec": "&#8826;",
    "preceq": "&#10927;",
    "succ": "&#8827;",
    "succeq": "&#10928;",
    "mid": "&#8739;",
    "nmid": "&#8740;",
    "parallel": "&#8741;",
    "perp": "&perp;",
    # Arrows
    "to": "&rarr;",
    "rightarrow": "&rarr;",
    "gets": "&larr;",
    "leftarrow": "&larr;",
    "leftrightarrow": "&harr;",
    "longrightarrow": "&xrarr;",
    "longleftarrow": "&xlarr;",
    "Rightarrow": "&rArr;",
    "implies": "&rArr;",
    "Leftarrow": "&lArr;",
    "Leftrightarrow": "&hArr;",
    "iff": "&hArr;",
    "mapsto": "&#8614;",
    "uparrow": "&uarr;",
    "downarrow": "&darr;",
    "nearrow": "&#8599;",
    "searrow": "&#8600;",
    # Set theory & logic
    "in": "&isin;",
    "notin": "&notin;",
    "ni": "&ni;",
    "subset": "&sub;",
    "subseteq": "&sube;",
    "supset": "&sup;",
    "supseteq": "&supe;",
    "cup": "&cup;",
    "cap": "&cap;",
    "bigcup": "&#8899;",
    "bigcap": "&#8898;",
    "setminus": "&#8726;",
    "emptyset": "&empty;",
    "varnothing": "&empty;",
    "forall": "&forall;",
    "exists": "&exist;",
    "nexists": "&#8708;",
    "neg": "&not;",
    "lnot": "&not;",
    "land": "&and;",
    "wedge": "&and;",
    "lor": "&or;",
    "vee": "&or;",
    "top": "&#8868;",
    "bot": "&perp;",
    "vdash": "&#8866;",
    "models": "&#8872;",
    "therefore": "&there4;",
    "because": "&#8757;",
    # Calculus & big operators
    "infty": "&infin;",
    "nabla": "&nabla;",
    "partial": "&part;",
    "sum": "&sum;",
    "prod": "&prod;",
    "coprod": "&#8720;",
    "int": "&int;",
    "iint": "&#8748;",
    "iiint": "&#8749;",
    "oint": "&#8750;",
    # Misc letters & delimiters
    "ell": "&#8467;",
    "hbar": "&#8463;",
    "Re": "&real;",
    "Im": "&image;",
    "aleph": "&alefsym;",
    "angle": "&ang;",
    "triangle": "&#9651;",
    "prime": "&prime;",
    "dagger": "&dagger;",
    "ddagger": "&Dagger;",
    "langle": "&lang;",
    "rangle": "&rang;",
    "lfloor": "&lfloor;",
    "rfloor": "&rfloor;",
    "lceil": "&lceil;",
    "rceil": "&rceil;",
    "lbrace": "{",
    "rbrace": "}",
    "vert": "|",
    "Vert": "&#8214;",
    "quad": "&emsp;",
    "qquad": "&emsp;&emsp;",
    "enspace": "&ensp;",
    "thinspace": "&thinsp;",
}

_LATEX_ESCAPED_CHARS: Dict[str, str] = {
    "|": "&#8214;",
    "{": "{",
    "}": "}",
    "&": "&amp;",
    "%": "%",
    "$": "$",
    "_": "_",
    "#": "#",
    ",": "&thinsp;",
    ":": "&thinsp;",
    ";": "&nbsp;",
    "!": "",
    " ": "&nbsp;",
}

_LATEX_TEXT_FUNCTIONS = frozenset({
    "lim", "limsup", "liminf", "max", "min", "sup", "inf",
    "arg", "argmax", "argmin", "log", "ln", "lg", "exp",
    "sin", "cos", "tan", "cot", "sec", "csc",
    "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh",
    "det", "dim", "ker", "rank", "tr", "Pr", "deg", "gcd",
    "mod", "bmod", "pmod", "hom", "var", "cov", "corr",
    "softmax", "sigmoid", "relu", "tanh",
})

_MATHBB_MAP: Dict[str, str] = {
    "R": "&#8477;",
    "N": "&#8469;",
    "Z": "&#8484;",
    "Q": "&#8474;",
    "C": "&#8450;",
    "H": "&#8461;",
    "P": "&#8473;",
    "E": "&#120124;",
    "F": "&#120125;",
    "I": "&#120128;",
    "1": "&#120793;",
}

_MATHCAL_MAP: Dict[str, str] = {
    "A": "&#119964;", "B": "&#8492;", "C": "&#119966;", "D": "&#119967;",
    "E": "&#8496;", "F": "&#8497;", "G": "&#119970;", "H": "&#8459;",
    "I": "&#8464;", "J": "&#119973;", "K": "&#119974;", "L": "&#8466;",
    "M": "&#8499;", "N": "&#119977;", "O": "&#119978;", "P": "&#119979;",
    "Q": "&#119980;", "R": "&#8475;", "S": "&#119982;", "T": "&#119983;",
    "U": "&#119984;", "V": "&#119985;", "W": "&#119986;", "X": "&#119987;",
    "Y": "&#119988;", "Z": "&#119989;",
}

_ACCENT_MARKS: Dict[str, str] = {
    "vec": "&rarr;",
    "overrightarrow": "&rarr;",
    "overleftarrow": "&larr;",
    "hat": "&#770;",
    "widehat": "^",
    "bar": "&#772;",
    "overline": "&macr;",
    "tilde": "~",
    "widetilde": "~",
    "dot": "&middot;",
    "ddot": "&uml;",
}

_SIZING_COMMANDS = frozenset({"left", "right", "big", "Big", "bigg", "Bigg", "bigl", "bigr", "Bigl", "Bigr", "biggl", "biggr", "Biggl", "Biggr", "middle"})


def _skip_ws(s: str, i: int) -> int:
    n = len(s)
    while i < n and s[i].isspace():
        i += 1
    return i


def _read_braced_or_token(s: str, i: int) -> Tuple[str, int]:
    """Read a {...} group (stripping outer braces) or a single LaTeX token/character."""
    i = _skip_ws(s, i)
    n = len(s)
    if i >= n:
        return "", i
    if s[i] == "{":
        depth = 1
        j = i + 1
        while j < n and depth > 0:
            if s[j] == "\\" and j + 1 < n:
                j += 2
                continue
            if s[j] == "{":
                depth += 1
            elif s[j] == "}":
                depth -= 1
                if depth == 0:
                    return s[i + 1:j], j + 1
            j += 1
        return s[i + 1:], n
    if s[i] == "\\":
        j = i + 1
        if j < n and s[j].isalpha():
            while j < n and s[j].isalpha():
                j += 1
            return s[i:j], j
        if j < n:
            return s[i:j + 1], j + 1
        return "\\", j
    return s[i], i + 1


def _read_opt_bracket(s: str, i: int) -> Tuple[Optional[str], int]:
    """Read an optional [...] group if present."""
    j = _skip_ws(s, i)
    n = len(s)
    if j >= n or s[j] != "[":
        return None, i
    depth = 1
    k = j + 1
    while k < n and depth > 0:
        if s[k] == "\\" and k + 1 < n:
            k += 2
            continue
        if s[k] == "[":
            depth += 1
        elif s[k] == "]":
            depth -= 1
            if depth == 0:
                return s[j + 1:k], k + 1
        k += 1
    return None, i


def _render_latex_text_arg(raw: str) -> str:
    """Render text-mode content inside \\text{...} / \\mathrm{...} while handling inline $...$ if present."""
    if "$" in raw:
        return format_markdown_inline_with_math(raw)
    out: List[str] = []
    i = 0
    n = len(raw)
    while i < n:
        if raw[i] == "\\" and i + 1 < n:
            nxt = raw[i + 1]
            if nxt in _LATEX_ESCAPED_CHARS:
                out.append(_LATEX_ESCAPED_CHARS[nxt])
                i += 2
                continue
            j = i + 1
            if nxt.isalpha():
                while j < n and raw[j].isalpha():
                    j += 1
                cmd = raw[i + 1:j]
                if cmd in _LATEX_SYMBOL_MAP:
                    out.append(_LATEX_SYMBOL_MAP[cmd])
                    i = j
                    continue
        out.append(_html.escape(raw[i]))
        i += 1
    return "".join(out)


def _split_env_rows_and_cols(body: str) -> List[List[str]]:
    """Split a LaTeX matrix/cases/aligned environment body into rows and '&'-separated cells."""
    rows: List[List[str]] = []
    current_row: List[str] = []
    buf: List[str] = []
    depth = 0
    i = 0
    n = len(body)
    while i < n:
        ch = body[i]
        if ch == "{":
            depth += 1
            buf.append(ch)
            i += 1
        elif ch == "}":
            depth = max(0, depth - 1)
            buf.append(ch)
            i += 1
        elif depth == 0 and ch == "\\" and i + 1 < n and body[i + 1] == "\\":
            current_row.append("".join(buf).strip())
            rows.append(current_row)
            current_row = []
            buf = []
            i += 2
            # Skip optional [6pt] line spacing
            _, i = _read_opt_bracket(body, i)
        elif depth == 0 and ch == "&":
            current_row.append("".join(buf).strip())
            buf = []
            i += 1
        else:
            buf.append(ch)
            i += 1
    tail = "".join(buf).strip()
    if tail or current_row:
        current_row.append(tail)
        rows.append(current_row)
    return rows


def render_latex_math_to_html(expr: str) -> str:
    """
    Convert a LaTeX math expression (without outer $ delimiters) into clean HTML+CSS.
    Supports fractions, extensible arrows (\\xrightarrow), accents (\\vec, \\hat, \\bar),
    roots, sub/superscripts, Greek letters, operators, text macros, and environments.
    """
    s = (expr or "").strip()
    if not s:
        return ""

    atoms: List[str] = []
    i = 0
    n = len(s)

    while i < n:
        ch = s[i]

        if ch.isspace():
            # Preserve a single space if between two non-empty atoms
            if atoms and not atoms[-1].endswith(" "):
                atoms.append(" ")
            i = _skip_ws(s, i)
            continue

        if ch == "{":
            inner, i = _read_braced_or_token(s, i)
            atoms.append(render_latex_math_to_html(inner))
            continue

        if ch in ("_", "^"):
            sub_html = None
            sup_html = None
            while i < n and s[i] in ("_", "^"):
                kind = s[i]
                arg, i = _read_braced_or_token(s, i + 1)
                rendered_arg = render_latex_math_to_html(arg)
                m_rm = re.fullmatch(r"<span class='math-rm'>([^<]+)</span>", rendered_arg)
                if m_rm:
                    rendered_arg = m_rm.group(1)
                if kind == "_":
                    sub_html = rendered_arg
                else:
                    sup_html = rendered_arg
                i = _skip_ws(s, i)

            # Pop trailing whitespace before attaching script
            if atoms and atoms[-1] == " ":
                atoms.pop()
            base = atoms.pop() if atoms else ""
            if sub_html is not None and sup_html is not None:
                atoms.append(
                    f"{base}"
                    f"<span class='math-subsup'><span class='math-sup'>{sup_html}</span>"
                    f"<span class='math-sub'>{sub_html}</span></span>"
                )
            elif sub_html is not None:
                atoms.append(f"{base}<sub>{sub_html}</sub>")
            elif sup_html is not None:
                atoms.append(f"{base}<sup>{sup_html}</sup>")
            continue

        if ch == "\\":
            if i + 1 >= n:
                i += 1
                continue
            nxt = s[i + 1]
            if not nxt.isalpha():
                if nxt == "\\":
                    atoms.append("<br/>")
                elif nxt in _LATEX_ESCAPED_CHARS:
                    atoms.append(_LATEX_ESCAPED_CHARS[nxt])
                else:
                    atoms.append(_html.escape(nxt))
                i += 2
                continue

            j = i + 1
            while j < n and s[j].isalpha():
                j += 1
            cmd = s[i + 1:j]
            i = j

            # Skip optional trailing '*' on environments/commands like \operatorname*
            if cmd in _SIZING_COMMANDS:
                k = _skip_ws(s, i)
                if k < n and s[k] == ".":
                    i = k + 1
                continue

            if cmd in ("frac", "dfrac", "tfrac", "cfrac"):
                num, i = _read_braced_or_token(s, i)
                den, i = _read_braced_or_token(s, i)
                atoms.append(
                    "<span class='math-frac'>"
                    f"<span class='math-frac-row'><span class='math-frac-num'>{render_latex_math_to_html(num)}</span></span>"
                    f"<span class='math-frac-row'><span class='math-frac-den'>{render_latex_math_to_html(den)}</span></span>"
                    "</span>"
                )
                continue

            if cmd in ("binom", "dbinom", "tbinom"):
                top, i = _read_braced_or_token(s, i)
                bot, i = _read_braced_or_token(s, i)
                atoms.append(
                    "<span class='math-paren'>(</span>"
                    "<span class='math-binom'>"
                    f"<span class='math-frac-row'><span class='math-binom-num'>{render_latex_math_to_html(top)}</span></span>"
                    f"<span class='math-frac-row'><span class='math-binom-den'>{render_latex_math_to_html(bot)}</span></span>"
                    "</span>"
                    "<span class='math-paren'>)</span>"
                )
                continue

            if cmd in ("xrightarrow", "xleftarrow"):
                below, i = _read_opt_bracket(s, i)
                above, i = _read_braced_or_token(s, i)
                arrow_cls = "math-xarrow-right" if cmd == "xrightarrow" else "math-xarrow-left"
                arrow_char = "&#10230;" if cmd == "xrightarrow" else "&#10229;"
                top_html = render_latex_math_to_html(above) if above else "&nbsp;"
                bot_html = f"<span class='math-xarrow-bot'>{render_latex_math_to_html(below)}</span>" if below else ""
                atoms.append(
                    f"<span class='math-xarrow {arrow_cls}'>"
                    f"<span class='math-xarrow-top'>{top_html}</span>"
                    f"<span class='math-xarrow-line'>{arrow_char}</span>"
                    f"{bot_html}"
                    "</span>"
                )
                continue

            if cmd == "sqrt":
                deg, i = _read_opt_bracket(s, i)
                radicand, i = _read_braced_or_token(s, i)
                deg_html = f"<sup class='math-sqrt-deg'>{render_latex_math_to_html(deg)}</sup>" if deg else ""
                atoms.append(
                    f"<span class='math-atom'>{deg_html}&radic;"
                    f"<span class='math-sqrt'>{render_latex_math_to_html(radicand)}</span></span>"
                )
                continue

            if cmd in _ACCENT_MARKS:
                arg, i = _read_braced_or_token(s, i)
                base_html = render_latex_math_to_html(arg)
                if cmd in ("overline", "bar"):
                    atoms.append(f"<span class='math-overline'>{base_html}</span>")
                elif cmd == "vec" or cmd == "overrightarrow":
                    atoms.append(
                        "<span class='math-accent math-accent-vec'>"
                        "<span class='math-accent-mark'>&rarr;</span>"
                        f"<span class='math-accent-base'>{base_html}</span>"
                        "</span>"
                    )
                else:
                    mark = _ACCENT_MARKS[cmd]
                    atoms.append(
                        "<span class='math-accent'>"
                        f"<span class='math-accent-mark'>{mark}</span>"
                        f"<span class='math-accent-base'>{base_html}</span>"
                        "</span>"
                    )
                continue

            if cmd == "underline":
                arg, i = _read_braced_or_token(s, i)
                atoms.append(f"<span class='math-underline'>{render_latex_math_to_html(arg)}</span>")
                continue

            if cmd in ("text", "textrm", "textnormal", "textup", "textmd", "mathrm", "mathsf", "operatorname"):
                if i < n and s[i] == "*":
                    i += 1
                arg, i = _read_braced_or_token(s, i)
                # Strip redundant math-rm wrapper if used directly as a standalone word inside sub/sup
                atoms.append(f"<span class='math-rm'>{_render_latex_text_arg(arg)}</span>")
                continue

            if cmd in ("textbf", "mathbf", "boldsymbol", "bm"):
                arg, i = _read_braced_or_token(s, i)
                atoms.append(f"<strong class='math-bf'>{render_latex_math_to_html(arg)}</strong>")
                continue

            if cmd in ("textit", "mathit"):
                arg, i = _read_braced_or_token(s, i)
                atoms.append(f"<em class='math-it'>{render_latex_math_to_html(arg)}</em>")
                continue

            if cmd in ("texttt", "mathtt"):
                arg, i = _read_braced_or_token(s, i)
                atoms.append(f"<code class='math-tt'>{_html.escape(arg)}</code>")
                continue

            if cmd == "mathbb":
                arg, i = _read_braced_or_token(s, i)
                mapped = "".join(_MATHBB_MAP.get(c, _html.escape(c)) for c in arg)
                atoms.append(f"<span class='math-bb'>{mapped}</span>")
                continue

            if cmd == "mathcal":
                arg, i = _read_braced_or_token(s, i)
                mapped = "".join(_MATHCAL_MAP.get(c, _html.escape(c)) for c in arg)
                atoms.append(f"<span class='math-cal'>{mapped}</span>")
                continue

            if cmd == "boxed":
                arg, i = _read_braced_or_token(s, i)
                atoms.append(f"<span class='math-boxed'>{render_latex_math_to_html(arg)}</span>")
                continue

            if cmd == "begin":
                env, i = _read_braced_or_token(s, i)
                end_token = f"\\end{{{env}}}"
                end_idx = s.find(end_token, i)
                if end_idx == -1:
                    env_body = s[i:]
                    i = n
                else:
                    env_body = s[i:end_idx]
                    i = end_idx + len(end_token)
                rows = _split_env_rows_and_cols(env_body)
                row_html = "".join(
                    "<tr>" + "".join(f"<td>{render_latex_math_to_html(cell)}</td>" for cell in r) + "</tr>"
                    for r in rows
                )
                env_clean = env.rstrip("*")
                if env_clean in ("bmatrix", "pmatrix", "vmatrix", "Vmatrix", "matrix"):
                    atoms.append(f"<table class='math-matrix math-matrix-{env_clean}'>{row_html}</table>")
                elif env_clean == "cases":
                    atoms.append(f"<span class='math-cases'><table class='math-matrix'>{row_html}</table></span>")
                else:
                    atoms.append(f"<table class='math-aligned'>{row_html}</table>")
                continue

            if cmd in _LATEX_SYMBOL_MAP:
                atoms.append(_LATEX_SYMBOL_MAP[cmd])
                continue

            if cmd in _LATEX_TEXT_FUNCTIONS:
                atoms.append(f"<span class='math-fn'>{_html.escape(cmd)}</span>")
                continue

            # Fallback for unknown text-like commands
            atoms.append(f"<span class='math-fn'>{_html.escape(cmd)}</span>")
            continue

        # Ordinary character
        if ch in ("=", "+", "-", "<", ">", ","):
            if atoms and atoms[-1] != " " and ch != ",":
                atoms.append(f" {_html.escape(ch)} ")
            else:
                atoms.append(_html.escape(ch))
        elif ch.isdigit() or ch in ("(", ")", "[", "]", "|", "/", ".", ":", ";", "!", "'"):
            atoms.append(f"<span class='math-rm'>{_html.escape(ch)}</span>" if ch.isdigit() else _html.escape(ch))
        else:
            atoms.append(_html.escape(ch))
        i += 1

    result = "".join(atoms)
    result = re.sub(r" {2,}", " ", result).strip()
    return result


_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_NESTED_BRACE_ARG = r"\{(?:[^{}]|\{[^{}]*\})*\}"
_BARE_LATEX_FALLBACK_RE = re.compile(
    r"((?:\\Delta|\\alpha|\\beta|\\gamma|\\sigma|\\mu|\\theta|\\lambda|\\omega)"
    rf"(?:_(?:{_NESTED_BRACE_ARG}|[a-zA-Z0-9])|\^(?:{_NESTED_BRACE_ARG}|[a-zA-Z0-9]))*)"
)


def format_markdown_inline_with_math(text: str) -> str:
    """
    Format inline Markdown (code, bold, italic, links) and LaTeX math ($...$, $$...$$,
    \\(...\\), \\[...\\]) cleanly into HTML without corrupting '*' inside math or HTML tags.
    """
    if not text:
        return ""

    # First protect inline code spans
    code_placeholders: List[str] = []

    def _stash_code(m: re.Match) -> str:
        idx = len(code_placeholders)
        code_placeholders.append(f"<code class='inline-code'>{_html.escape(m.group(1))}</code>")
        return f"\x00CODE{idx}\x00"

    working = _INLINE_CODE_RE.sub(_stash_code, text.strip())

    # Next extract and render math spans BEFORE HTML escaping & bold/italic matching
    math_placeholders: List[str] = []

    def _stash_math(m: re.Match) -> str:
        idx = len(math_placeholders)
        if m.group(2) is not None:
            inner = render_latex_math_to_html(m.group(2))
            math_placeholders.append(f"<div class='math-display'>{inner}</div>")
        elif m.group(4) is not None:
            inner = render_latex_math_to_html(m.group(4))
            math_placeholders.append(f"<div class='math-display'>{inner}</div>")
        elif m.group(3) is not None:
            inner = render_latex_math_to_html(m.group(3))
            math_placeholders.append(f"<span class='math-inline'>{inner}</span>")
        elif m.group(5) is not None:
            inner = render_latex_math_to_html(m.group(5))
            math_placeholders.append(f"<span class='math-inline'>{inner}</span>")
        else:
            math_placeholders.append(_html.escape(m.group(0)))
        return f"\x00MATH{idx}\x00"

    working = _UNIFIED_MATH_SPAN_RE.sub(_stash_math, working)

    # Also handle bare LaTeX symbols/scripts left outside $...$ (e.g. (\Delta_{\text{lead}}))
    def _stash_bare_latex(m: re.Match) -> str:
        idx = len(math_placeholders)
        math_placeholders.append(render_latex_math_to_html(m.group(1)))
        return f"\x00MATH{idx}\x00"

    working = _BARE_LATEX_FALLBACK_RE.sub(_stash_bare_latex, working)

    # Handle bare Unicode Greek + LaTeX sub/superscripts like Δ_{\text{lead}}
    def _stash_unicode_script(m: re.Match) -> str:
        idx = len(math_placeholders)
        sym = "&Delta;" if m.group(1) == "Δ" else _html.escape(m.group(1))
        sub = m.group(2)
        sub_clean = re.sub(r"^\\text\{([^}]+)\}$", r"\1", sub)
        math_placeholders.append(f"{sym}<sub>{_html.escape(sub_clean)}</sub>")
        return f"\x00MATH{idx}\x00"

    working = re.sub(r"(Δ)_\{((?:[^{}]|\{[^{}]*\})*)\}", _stash_unicode_script, working)

    # Escape remaining prose HTML and format markdown links/bold/italic
    escaped = _html.escape(working)
    escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", escaped)
    escaped = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r"<a href='\2'>\1</a>", escaped)

    # Restore math and code placeholders
    for idx, val in enumerate(math_placeholders):
        escaped = escaped.replace(f"\x00MATH{idx}\x00", val)
    for idx, val in enumerate(code_placeholders):
        escaped = escaped.replace(f"\x00CODE{idx}\x00", val)

    return escaped
