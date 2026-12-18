"""stillframe — image specification engine (declaration lint).

Judges an image *specification* before generation, in the Choreo manner:
deterministic checks over declared values only. It does not generate an
image, does not look at pixels, and does not guarantee that any generation
model will follow the spec. The honest ceiling is: "is this spec complete
and internally consistent?" — nothing more.

Layers (see README):
  stillframe  this engine: spec DSL + declaration judgement
  canvaslint  the declaration-lint rules themselves (the lint[] output)
  framecheck  post-generation pixel inspection (NOT in this repo)

DSL, one statement per line. Blank lines and ``#`` comments are ignored.

    frame(width=1024, height=1024)
    field subject: "a single cat" count=1 kind=living motion=static
    field action: "sitting and looking at the camera" motion=static
    field setting: "a quiet studio with a plain backdrop"
    field style: "soft photographic portrait"
    field lighting: "warm key light from the left"
    object cat at(0.5, 0.55, 1.0) size=0.4 depth=mid
    object backdrop at(0.5, 0.5, 3.0) size=1.0 depth=back
    light key_light at(0.2, 0.8) role=key
    light fill_light at(0.8, 0.6) role=fill
    palette warm_gray=#8A7F72:0.6 cream=#F2EAD8:0.3 amber=#D9903A:0.1
    intent exaggeration=none

Palette entries are ``name=share`` (name only, legacy) or
``name=#RRGGBB:share`` (CSS Color 4 hex, sRGB). The canonical export
(:func:`canonical_palette`) is ``[{name, hex?, share, colorspace}]``
with ``colorspace`` defaulting to ``"srgb"``; a non-sRGB space is
declared explicitly as a reserved token, e.g.
``palette colorspace=unknown warm_gray=0.6 cream=0.4`` — colour space
is declared by name, never guessed (unknown stays "unknown").
Name-only entries keep no ``hex`` and draw a ``palette_hex`` warning,
because hex is required to hand the palette to framecheck.

Coordinates: object/light ``at(x, y[, z])`` uses normalised frame
coordinates, x right, y up, frame spanning 0..1 on both axes. ``z`` is a
declared depth distance (larger = farther). ``size`` is the object's
bounding-box width as a fraction of frame width; the box is assumed
square in pixels, so its height fraction is ``size * width / height``.
Occupancy is the resulting box area as a fraction of frame area.
"""

import re

FIELDS = ("subject", "action", "setting", "style", "lighting")
KINDS = ("living", "object")
MOTIONS = ("static", "dynamic")
DEPTHS = ("front", "mid", "back")
ROLES = ("key", "fill", "rim")
EXAGGERATIONS = ("declared", "none")
MEANS = ("lens", "form")

PALETTE_TOLERANCE = 0.001
# A single object whose box covers at least this fraction of the frame is
# treated as a possible undeclared exaggeration when intent says "none".
EXAGGERATION_OCCUPANCY = 0.65

_NAME = r"[A-Za-z_][A-Za-z0-9_-]*"
_NUM = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)"

_FRAME_RE = re.compile(r"^frame\s*\((.*)\)$")
_FIELD_RE = re.compile(
    r'^field\s+(%s)\s*:\s*"([^"]*)"\s*(.*)$' % _NAME)
_OBJECT_RE = re.compile(
    r"^object\s+(%s)\s+at\(\s*(%s)\s*,\s*(%s)\s*,\s*(%s)\s*\)\s*(.*)$"
    % (_NAME, _NUM, _NUM, _NUM))
_LIGHT_RE = re.compile(
    r"^light\s+(%s)\s+at\(\s*(%s)\s*,\s*(%s)\s*\)\s*(.*)$"
    % (_NAME, _NUM, _NUM))
_PALETTE_RE = re.compile(r"^palette\s+(.+)$")
_INTENT_RE = re.compile(r"^intent\s+(.+)$")
_KV_RE = re.compile(r"(%s)=([^\s,]+)" % _NAME)

_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "하나": 1, "한": 1, "둘": 2, "두": 2, "셋": 3, "세": 3,
    "넷": 4, "네": 4, "다섯": 5,
}
_SINGULAR_MARKERS = (
    "a single", "single", "solo", "alone", "only one",
    "한 명", "한 마리", "한 개", "혼자", "단독",
)
_PLURAL_MARKERS = (
    "many", "several", "multiple", "a group", "group of", "crowd",
    "여러", "다수", "무리", "군중", "떼",
)


class Spec:
    """Parsed declaration. ``errors`` are line-level grammar/semantic
    errors; ``unsupported`` lines matched no known statement."""

    def __init__(self):
        self.frame = None            # dict(width, height, line)
        self.fields = []             # dicts in declaration order
        self.objects = []            # dicts in declaration order
        self.lights = []
        self.palette = None          # dict(color -> weight) + line
        self.palette_hex = {}        # dict(color -> "#RRGGBB") subset
        self.palette_colorspace = "srgb"
        self.palette_line = None
        self.intent = None           # dict(exaggeration, means, line)
        self.errors = []             # {line, text, reason}
        self.unsupported = []        # raw line texts
        self.unsupported_detail = []  # {line, text, reason}


def _parse_kv(rest, spec, line, text, allowed):
    """Parse trailing key=value pairs. Returns dict; records errors for
    unknown keys, duplicates, and leftover non-kv tokens."""
    out = {}
    rest = rest.strip()
    if not rest:
        return out
    pos = 0
    for m in _KV_RE.finditer(rest):
        gap = rest[pos:m.start()].strip(" ,")
        if gap:
            spec.errors.append(dict(
                line=line, text=text,
                reason="unparseable token %r" % gap))
        pos = m.end()
        key, value = m.group(1), m.group(2)
        if key not in allowed:
            spec.errors.append(dict(
                line=line, text=text,
                reason="unknown key %r; allowed=%s" % (key, sorted(allowed))))
        elif key in out:
            spec.errors.append(dict(
                line=line, text=text, reason="duplicate key %r" % key))
        else:
            out[key] = value
    tail = rest[pos:].strip(" ,")
    if tail:
        spec.errors.append(dict(
            line=line, text=text, reason="unparseable token %r" % tail))
    return out


def _as_float(spec, line, text, key, value):
    try:
        return float(value)
    except (TypeError, ValueError):
        spec.errors.append(dict(
            line=line, text=text,
            reason="%s must be a number, got %r" % (key, value)))
        return None


def _check_enum(spec, line, text, key, value, allowed):
    if value is not None and value not in allowed:
        spec.errors.append(dict(
            line=line, text=text,
            reason="%s must be one of %s, got %r"
                   % (key, "|".join(allowed), value)))
        return None
    return value


def parse(dsl):
    """Parse the line DSL into a Spec. Never raises on bad input:
    grammar/semantic problems land in spec.errors with 1-based line
    numbers, unrecognised lines in spec.unsupported."""
    spec = Spec()
    seen_fields, seen_objects, seen_lights = set(), set(), set()

    for lineno, raw in enumerate(str(dsl).splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        # Trailing comment outside quotes.
        if " #" in line and line.count('"') % 2 == 0:
            line = line.split(" #", 1)[0].rstrip()

        m = _FRAME_RE.match(line)
        if m:
            kv = _parse_kv(m.group(1), spec, lineno, line,
                           {"width", "height"})
            width = _as_float(spec, lineno, line, "width", kv.get("width"))
            height = _as_float(spec, lineno, line, "height",
                               kv.get("height"))
            for key in ("width", "height"):
                if key not in kv:
                    spec.errors.append(dict(
                        line=lineno, text=line,
                        reason="frame requires %s=" % key))
            for key, val in (("width", width), ("height", height)):
                if val is not None and val <= 0:
                    spec.errors.append(dict(
                        line=lineno, text=line,
                        reason="frame %s must be > 0, got %s" % (key, val)))
            if spec.frame is not None:
                spec.errors.append(dict(
                    line=lineno, text=line, reason="duplicate frame"))
            else:
                spec.frame = dict(width=width, height=height, line=lineno)
            continue

        m = _FIELD_RE.match(line)
        if m:
            name, text, rest = m.group(1), m.group(2), m.group(3)
            kv = _parse_kv(rest, spec, lineno, line,
                           {"count", "kind", "motion"})
            if name not in FIELDS:
                spec.errors.append(dict(
                    line=lineno, text=line,
                    reason="unknown field %r; known=%s"
                           % (name, list(FIELDS))))
            if name in seen_fields:
                spec.errors.append(dict(
                    line=lineno, text=line,
                    reason="duplicate field %r" % name))
            seen_fields.add(name)
            if not text.strip():
                spec.errors.append(dict(
                    line=lineno, text=line,
                    reason="field %s text is empty" % name))
            count = None
            if "count" in kv:
                try:
                    count = int(kv["count"])
                    if str(count) != kv["count"].lstrip("+"):
                        raise ValueError
                except ValueError:
                    spec.errors.append(dict(
                        line=lineno, text=line,
                        reason="count must be an integer, got %r"
                               % kv["count"]))
                    count = None
                if count is not None and count < 1:
                    spec.errors.append(dict(
                        line=lineno, text=line,
                        reason="count must be >= 1, got %d" % count))
            kind = _check_enum(spec, lineno, line, "kind",
                               kv.get("kind"), KINDS)
            motion = _check_enum(spec, lineno, line, "motion",
                                 kv.get("motion"), MOTIONS)
            spec.fields.append(dict(
                name=name, text=text, count=count, kind=kind,
                motion=motion, line=lineno))
            continue

        m = _OBJECT_RE.match(line)
        if m:
            name = m.group(1)
            x, y, z = (float(m.group(i)) for i in (2, 3, 4))
            kv = _parse_kv(m.group(5), spec, lineno, line,
                           {"size", "depth"})
            if name in seen_objects:
                spec.errors.append(dict(
                    line=lineno, text=line,
                    reason="duplicate object %r" % name))
            seen_objects.add(name)
            size = None
            if "size" in kv:
                size = _as_float(spec, lineno, line, "size", kv["size"])
                if size is not None and not (0 < size <= 1):
                    spec.errors.append(dict(
                        line=lineno, text=line,
                        reason="size must be in (0, 1] as a fraction of "
                               "frame width, got %s" % size))
            depth = _check_enum(spec, lineno, line, "depth",
                                kv.get("depth"), DEPTHS)
            if z < 0:
                spec.errors.append(dict(
                    line=lineno, text=line,
                    reason="object z (depth distance) must be >= 0, got %s"
                           % z))
            spec.objects.append(dict(
                name=name, x=x, y=y, z=z, size=size, depth=depth,
                line=lineno))
            continue

        m = _LIGHT_RE.match(line)
        if m:
            name = m.group(1)
            x, y = float(m.group(2)), float(m.group(3))
            kv = _parse_kv(m.group(4), spec, lineno, line, {"role"})
            if name in seen_lights:
                spec.errors.append(dict(
                    line=lineno, text=line,
                    reason="duplicate light %r" % name))
            seen_lights.add(name)
            role = _check_enum(spec, lineno, line, "role",
                               kv.get("role"), ROLES)
            spec.lights.append(dict(
                name=name, x=x, y=y, role=role, line=lineno))
            continue

        m = _PALETTE_RE.match(line)
        if m:
            kv = _parse_kv(m.group(1), spec, lineno, line,
                           set(re.findall(r"(%s)=" % _NAME, m.group(1))))
            palette, palette_hex = {}, {}
            colorspace = "srgb"
            for color, raw in kv.items():
                if color == "colorspace":
                    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", raw):
                        spec.errors.append(dict(
                            line=lineno, text=line,
                            reason="colorspace must be a name string "
                                   "(e.g. srgb, unknown), got %r" % raw))
                    else:
                        colorspace = raw.lower()
                    continue
                raw_weight = raw
                if raw.startswith("#"):
                    hexpart, sep, raw_weight = raw.partition(":")
                    if not sep or not re.fullmatch(
                            r"#[0-9A-Fa-f]{6}", hexpart):
                        spec.errors.append(dict(
                            line=lineno, text=line,
                            reason="palette %s must be name=share or "
                                   "name=#RRGGBB:share, got %r"
                                   % (color, raw)))
                        continue
                    palette_hex[color] = hexpart.upper()
                weight = _as_float(spec, lineno, line, color, raw_weight)
                if weight is None:
                    continue
                if not (0 < weight <= 1):
                    spec.errors.append(dict(
                        line=lineno, text=line,
                        reason="palette weight for %s must be in (0, 1], "
                               "got %s" % (color, weight)))
                palette[color] = weight
            if spec.palette is not None:
                spec.errors.append(dict(
                    line=lineno, text=line, reason="duplicate palette"))
            else:
                spec.palette = palette
                spec.palette_hex = palette_hex
                spec.palette_colorspace = colorspace
                spec.palette_line = lineno
            continue

        m = _INTENT_RE.match(line)
        if m:
            kv = _parse_kv(m.group(1), spec, lineno, line,
                           {"exaggeration", "means"})
            exaggeration = _check_enum(
                spec, lineno, line, "exaggeration",
                kv.get("exaggeration"), EXAGGERATIONS)
            means = _check_enum(spec, lineno, line, "means",
                                kv.get("means"), MEANS)
            if "exaggeration" not in kv:
                spec.errors.append(dict(
                    line=lineno, text=line,
                    reason="intent requires exaggeration=declared|none"))
            if spec.intent is not None:
                spec.errors.append(dict(
                    line=lineno, text=line, reason="duplicate intent"))
            else:
                spec.intent = dict(exaggeration=exaggeration, means=means,
                                   line=lineno)
            continue

        spec.unsupported.append(line)
        spec.unsupported_detail.append(dict(
            line=lineno, text=line, reason="unrecognized statement"))

    return spec


def canonical_palette(dsl_or_spec):
    """Canonical palette export: ``[{name, hex?, share, colorspace}]``.

    Accepts a DSL string or a parsed Spec. ``hex`` is "#RRGGBB"
    (CSS Color 4 hex, sRGB) and is omitted for name-only declarations;
    hex is required to hand the palette to framecheck. ``colorspace``
    is a declared name string, default "srgb", never guessed — an
    undeclared/unknown space stays "unknown" when so declared.
    Returns [] when no palette is declared."""
    spec = dsl_or_spec if isinstance(dsl_or_spec, Spec) else parse(dsl_or_spec)
    if not spec.palette:
        return []
    out = []
    for name, share in spec.palette.items():
        entry = dict(name=name)
        if name in spec.palette_hex:
            entry["hex"] = spec.palette_hex[name]
        entry["share"] = share
        entry["colorspace"] = spec.palette_colorspace
        out.append(entry)
    return out


def check(dsl):
    """Grammar/semantic check only — no geometry, palette arithmetic, or
    completeness judgement. Returns a JSON-able dict:
    {ok, errors: [{line, text, reason}], unsupported: [line, ...]}.
    Unsupported lines are also reported in errors, with line numbers."""
    spec = parse(dsl)
    errors = list(spec.errors) + [dict(d) for d in spec.unsupported_detail]
    errors.sort(key=lambda e: (e["line"] is None, e["line"] or 0))
    return dict(ok=not errors, errors=errors,
                unsupported=list(spec.unsupported))


def _count_conflicts(field):
    """Conservative singular/plural consistency between count= and the
    field text. Only explicit numerals / number words / unambiguous
    singular or plural markers are judged; ordinary English plural
    morphology is deliberately not guessed at."""
    count, text = field["count"], field["text"]
    if count is None:
        return []
    conflicts = []
    lowered = text.lower()
    for token in re.findall(r"\d+", text):
        if int(token) != count:
            conflicts.append(
                "text says %s but count=%d" % (token, count))
    for word, value in _NUMBER_WORDS.items():
        # Korean number words need a following counter-ish context to
        # avoid matching inside unrelated words; English needs word
        # boundaries. "a"/"an" are too weak to judge and are skipped.
        if re.search(r"[가-힣]", word):
            hit = re.search(re.escape(word) + r"\s*(명|마리|개|사람|동물)",
                            text)
        else:
            hit = re.search(r"\b%s\b" % word, lowered)
        if hit and value != count:
            conflicts.append(
                "text says %r (%d) but count=%d" % (word, value, count))
    if count != 1:
        for marker in _SINGULAR_MARKERS:
            if marker in lowered or marker in text:
                conflicts.append(
                    "singular marker %r but count=%d" % (marker, count))
    if count == 1:
        for marker in _PLURAL_MARKERS:
            if marker in lowered or marker in text:
                conflicts.append(
                    "plural marker %r but count=1" % marker)
    return conflicts


def _box(obj, frame):
    """(x0, y0, x1, y1, occupancy) for an object's declared box, or
    None when size/frame is missing or invalid."""
    if obj["size"] is None or not frame or not frame["width"] \
            or not frame["height"]:
        return None
    w = obj["size"]
    h = obj["size"] * frame["width"] / frame["height"]
    return (obj["x"] - w / 2, obj["y"] - h / 2,
            obj["x"] + w / 2, obj["y"] + h / 2, w * h)


def evaluate(dsl):
    """Parse + declaration judgement (canvaslint rules).

    Returns the common verdict/1 shape {schema: "verdict/1",
    tool: "stillframe", passed, lint: [{rule, ok, severity, detail}],
    errors: [failed error lint], warnings: [failed warning lint]}
    plus tool-specific fields {palette (canonical), unsupported,
    summary}. Severity values follow SARIF 2.1.0 level
    (error|warning|note|none); "warn" is never emitted.
    ``passed`` is True iff no error-severity lint failed; warnings do
    not block. This judges the declaration only — a passing spec is
    complete and self-consistent, not a promise about generated pixels.
    """
    spec = parse(dsl)
    lint = []

    def add(rule, ok, severity, detail):
        lint.append(dict(rule=rule, ok=bool(ok), severity=severity,
                         detail=detail))

    # --- grammar / unsupported -------------------------------------------
    if spec.errors:
        add("syntax", False, "error",
            "; ".join("line %s: %s" % (e["line"], e["reason"])
                      for e in spec.errors))
    else:
        add("syntax", True, "error", "all lines parse")
    if spec.unsupported:
        add("unsupported", False, "error",
            "%d line(s) not judged: %s"
            % (len(spec.unsupported),
               "; ".join("line %d: %s" % (d["line"], d["text"])
                         for d in spec.unsupported_detail)))
    else:
        add("unsupported", True, "error", "no unsupported lines")

    # --- frame ------------------------------------------------------------
    if spec.frame is None:
        add("frame", False, "error", "no frame(width=, height=) declared")
    elif spec.frame["width"] and spec.frame["height"]:
        add("frame", True, "error",
            "frame %gx%g, aspect %.3f"
            % (spec.frame["width"], spec.frame["height"],
               spec.frame["width"] / spec.frame["height"]))
    else:
        add("frame", False, "error", "frame dimensions missing/invalid")

    # --- 5 fields: presence and order -------------------------------------
    present = [f["name"] for f in spec.fields if f["name"] in FIELDS]
    missing = [name for name in FIELDS if name not in present]
    if missing:
        add("fields_present", False, "error",
            "missing field(s): %s" % ", ".join(missing))
    else:
        add("fields_present", True, "error",
            "all 5 fields declared: %s" % ", ".join(FIELDS))
    order_index = [FIELDS.index(name) for name in present]
    if order_index != sorted(order_index):
        add("fields_order", False, "error",
            "fields out of order: %s (expected %s)"
            % (" -> ".join(present), " -> ".join(FIELDS)))
    else:
        add("fields_order", True, "error",
            "field order %s" % (" -> ".join(present) or "(none)"))

    # --- count / kind / motion declarations --------------------------------
    for field in spec.fields:
        conflicts = _count_conflicts(field)
        if conflicts:
            add("count_consistency", False, "error",
                "field %s (line %d): %s"
                % (field["name"], field["line"], "; ".join(conflicts)))
        elif field["count"] is not None:
            add("count_consistency", True, "error",
                "field %s count=%d consistent with text (explicit "
                "numerals/markers only)" % (field["name"], field["count"]))
    subject = next((f for f in spec.fields if f["name"] == "subject"), None)
    if subject is not None:
        undeclared = [k for k in ("count", "kind") if subject[k] is None]
        if undeclared:
            add("subject_declaration", False, "warning",
                "subject does not declare %s"
                % ", ".join(k + "=" for k in undeclared))
        else:
            add("subject_declaration", True, "warning",
                "subject count=%d kind=%s"
                % (subject["count"], subject["kind"]))
    action = next((f for f in spec.fields if f["name"] == "action"), None)
    if action is not None and action["motion"] is None:
        add("action_declaration", False, "warning",
            "action does not declare motion=static|dynamic")

    # --- objects: frame bounds, occupancy, overlap, depth order ------------
    boxes = {}
    total_occupancy = 0.0
    for obj in spec.objects:
        box = _box(obj, spec.frame)
        boxes[obj["name"]] = box
        if obj["size"] is None:
            add("object_size", False, "warning",
                "object %s declares no size=; occupancy not judged"
                % obj["name"])
        if obj["depth"] is None:
            add("object_depth", False, "warning",
                "object %s declares no depth=front|mid|back" % obj["name"])
        if not (0 <= obj["x"] <= 1 and 0 <= obj["y"] <= 1):
            add("object_in_frame", False, "error",
                "object %s centre (%.3f, %.3f) is outside the frame"
                % (obj["name"], obj["x"], obj["y"]))
        elif box and (box[0] < 0 or box[1] < 0 or box[2] > 1 or box[3] > 1):
            add("object_in_frame", False, "warning",
                "object %s box (%.3f, %.3f)-(%.3f, %.3f) crosses the "
                "frame edge (intentional crop? declare it in setting)"
                % (obj["name"], box[0], box[1], box[2], box[3]))
        else:
            add("object_in_frame", True, "error",
                "object %s centre (%.3f, %.3f) inside frame"
                % (obj["name"], obj["x"], obj["y"]))
        if box:
            total_occupancy += box[4]
            add("object_occupancy", box[4] <= 1.0, "error",
                "object %s occupies %.1f%% of frame area"
                % (obj["name"], box[4] * 100))
    if spec.objects:
        add("total_occupancy", total_occupancy <= 1.0, "warning",
            "declared boxes cover %.1f%% of frame area in total "
            "(>100%% means boxes necessarily overlap)"
            % (total_occupancy * 100))

    for i, a in enumerate(spec.objects):
        for b in spec.objects[i + 1:]:
            ba, bb = boxes[a["name"]], boxes[b["name"]]
            if not ba or not bb:
                continue
            ox = min(ba[2], bb[2]) - max(ba[0], bb[0])
            oy = min(ba[3], bb[3]) - max(ba[1], bb[1])
            if ox <= 0 or oy <= 0:
                continue
            overlap = ox * oy
            if a["z"] == b["z"]:
                add("object_overlap", False, "warning",
                    "objects %s and %s overlap %.1f%% of frame at equal "
                    "z=%.3f; occlusion order is ambiguous"
                    % (a["name"], b["name"], overlap * 100, a["z"]))
            else:
                front, back = (a, b) if a["z"] < b["z"] else (b, a)
                add("object_overlap", True, "warning",
                    "objects %s/%s overlap %.1f%% of frame; %s (z=%.3f) "
                    "occludes %s (z=%.3f)"
                    % (a["name"], b["name"], overlap * 100,
                       front["name"], front["z"], back["name"], back["z"]))
            # depth label must not contradict z ordering
            if a["depth"] and b["depth"] and a["z"] != b["z"]:
                nearer, farther = (a, b) if a["z"] < b["z"] else (b, a)
                if DEPTHS.index(nearer["depth"]) > DEPTHS.index(
                        farther["depth"]):
                    add("depth_order", False, "error",
                        "%s is nearer (z=%.3f) but labelled depth=%s, "
                        "behind %s depth=%s (z=%.3f)"
                        % (nearer["name"], nearer["z"], nearer["depth"],
                           farther["name"], farther["depth"], farther["z"]))

    # --- lights: count, roles ----------------------------------------------
    roles = [light["role"] for light in spec.lights if light["role"]]
    if not spec.lights:
        add("lights_present", False, "warning",
            "no light declared; lighting field has no geometry")
    else:
        add("lights_present", True, "warning",
            "%d light(s) declared" % len(spec.lights))
        for light in spec.lights:
            if light["role"] is None:
                add("light_role", False, "error",
                    "light %s declares no role=key|fill|rim"
                    % light["name"])
            if not (-1 <= light["x"] <= 2 and -1 <= light["y"] <= 2):
                add("light_position", False, "warning",
                    "light %s at (%.3f, %.3f) is far outside the frame; "
                    "check coordinates" % (light["name"], light["x"],
                                           light["y"]))
        if "key" not in roles:
            add("light_key", False, "error",
                "no key light declared (roles present: %s)"
                % (", ".join(roles) or "none"))
        else:
            add("light_key", True, "error", "key light declared")
        for role in ROLES:
            n = roles.count(role)
            if n > 1:
                add("light_role_duplicate", role != "key", "error"
                    if role == "key" else "warning",
                    "%d lights declare role=%s%s"
                    % (n, role,
                       "; main light is ambiguous" if role == "key" else ""))
            elif n == 0 and role != "key":
                add("light_role_missing", False, "warning",
                    "no %s light declared (allowed, but undeclared "
                    "absence vs forgotten?)" % role)

    # --- palette -------------------------------------------------------------
    palette_sum = None
    if spec.palette is None:
        add("palette_present", False, "warning", "no palette declared")
    else:
        palette_sum = sum(spec.palette.values())
        ok = abs(palette_sum - 1.0) <= PALETTE_TOLERANCE
        add("palette_sum", ok, "error",
            "palette weights sum to %.4f (must be 1.0 ± %g): %s"
            % (palette_sum, PALETTE_TOLERANCE,
               ", ".join("%s=%g" % kv for kv in spec.palette.items())))
        missing_hex = [c for c in spec.palette
                       if c not in spec.palette_hex]
        if missing_hex:
            add("palette_hex", False, "warning",
                "palette entr%s %s declared by name only (no hex); "
                "hex=#RRGGBB is required to hand the palette to "
                "framecheck" % ("y" if len(missing_hex) == 1 else "ies",
                                ", ".join(missing_hex)))
        else:
            add("palette_hex", True, "warning",
                "all palette entries carry hex")
        if spec.palette_colorspace != "srgb":
            add("palette_colorspace", False, "warning",
                "palette colorspace declared as %r, not srgb; hex "
                "values are not converted and framecheck measures "
                "sRGB pixels" % spec.palette_colorspace)

    # --- intent: declared exaggeration vs undeclared mismatch ----------------
    if spec.intent is None:
        add("intent_declared", False, "warning",
            "no intent line; intended exaggeration/mismatch is "
            "undeclared, so it cannot be told apart from an error")
    else:
        exaggeration, means = (spec.intent["exaggeration"],
                               spec.intent["means"])
        if exaggeration == "declared" and means is None:
            add("intent_declared", False, "error",
                "exaggeration=declared but no means=lens|form; declare "
                "how the mismatch is produced")
        elif exaggeration == "none" and means is not None:
            add("intent_declared", False, "error",
                "exaggeration=none contradicts means=%s" % means)
        elif exaggeration is not None:
            add("intent_declared", True, "error",
                "exaggeration=%s%s" % (exaggeration,
                                       " means=" + means if means else ""))
        if exaggeration == "none":
            for obj in spec.objects:
                box = boxes[obj["name"]]
                if box and box[4] >= EXAGGERATION_OCCUPANCY:
                    add("intent_consistency", False, "warning",
                        "object %s occupies %.1f%% of frame but intent "
                        "says exaggeration=none; declare it or shrink it"
                        % (obj["name"], box[4] * 100))

    passed = all(item["ok"] or item["severity"] != "error" for item in lint)
    summary = dict(
        passed=passed,
        errors=sum(1 for i in lint
                   if not i["ok"] and i["severity"] == "error"),
        warnings=sum(1 for i in lint
                     if not i["ok"] and i["severity"] == "warning"),
        fields=present,
        objects=[o["name"] for o in spec.objects],
        lights=[light["name"] for light in spec.lights],
        palette_sum=palette_sum,
        total_occupancy=round(total_occupancy, 4) if spec.objects else None,
        unsupported=len(spec.unsupported),
        ceiling="declaration completeness/consistency only; generation "
                "model compliance is not judged",
    )
    return dict(schema="verdict/1", tool="stillframe",
                passed=passed, lint=lint,
                errors=[i for i in lint
                        if not i["ok"] and i["severity"] == "error"],
                warnings=[i for i in lint
                          if not i["ok"] and i["severity"] == "warning"],
                palette=canonical_palette(spec),
                unsupported=list(spec.unsupported), summary=summary)


# Aliases matching the canvaslint naming.
lint_dsl = evaluate
eval_dsl = evaluate

__all__ = ["parse", "check", "evaluate", "lint_dsl", "eval_dsl",
           "canonical_palette",
           "FIELDS", "KINDS", "MOTIONS", "DEPTHS", "ROLES"]
