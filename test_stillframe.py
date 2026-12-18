"""stillframe tests. Run: python3 test_stillframe.py

Each case asserts on the declaration judgement only. A passing spec is
complete/self-consistent; nothing here claims a generation model obeys it.
"""

from engine import canonical_palette, check, evaluate

PASSING = """\
frame(width=1024, height=1024)
field subject: "a single cat" count=1 kind=living motion=static
field action: "sitting and looking at the camera" motion=static
field setting: "a quiet studio with a plain backdrop"
field style: "soft photographic portrait"
field lighting: "warm key light from the left, gentle fill, rim edge"
object cat at(0.5, 0.55, 1.0) size=0.4 depth=mid
object rug at(0.5, 0.15, 2.0) size=0.3 depth=back
light key_light at(0.2, 0.8) role=key
light fill_light at(0.8, 0.6) role=fill
light rim_light at(0.5, 0.95) role=rim
palette warm_gray=#8A7F72:0.6 cream=#F2EAD8:0.3 amber=#D9903A:0.1
intent exaggeration=none
"""

results = []


def case(name, condition, detail=""):
    results.append((name, bool(condition), detail))
    print("%s %s%s" % ("PASS" if condition else "FAIL", name,
                       (" — " + detail) if detail and not condition else ""))


def failed_rules(result):
    return {item["rule"] for item in result["lint"]
            if not item["ok"] and item["severity"] == "error"}


# 1. Passing spec: complete, consistent, no errors and no warnings.
r = evaluate(PASSING)
case("passing spec passes", r["passed"], str(r["lint"]))
case("passing spec has no warnings", r["summary"]["warnings"] == 0,
     str([i for i in r["lint"] if not i["ok"]]))
case("passing spec palette sum is 1",
     abs(r["summary"]["palette_sum"] - 1.0) < 1e-9)
case("result shape", set(r) >= {"passed", "lint", "unsupported", "summary"}
     and all(set(i) == {"rule", "ok", "severity", "detail"}
             for i in r["lint"]))

# 2. Missing field fails.
r = evaluate(PASSING.replace(
    'field style: "soft photographic portrait"\n', ""))
case("missing field fails",
     not r["passed"] and "fields_present" in failed_rules(r))

# 3. Fields out of order fail.
lines = PASSING.splitlines()
style_i = next(i for i, l in enumerate(lines) if l.startswith("field style"))
setting_i = next(i for i, l in enumerate(lines)
                 if l.startswith("field setting"))
lines[style_i], lines[setting_i] = lines[setting_i], lines[style_i]
r = evaluate("\n".join(lines))
case("fields out of order fail",
     not r["passed"] and "fields_order" in failed_rules(r))

# 4. Object centre outside the frame fails.
r = evaluate(PASSING.replace("object cat at(0.5, 0.55, 1.0)",
                              "object cat at(1.2, 0.55, 1.0)"))
case("object outside frame fails",
     not r["passed"] and "object_in_frame" in failed_rules(r))

# 5. Palette weights not summing to 1 fail.
r = evaluate(PASSING.replace("palette warm_gray=#8A7F72:0.6 cream=#F2EAD8:0.3 amber=#D9903A:0.1",
                              "palette warm_gray=0.6 cream=0.3"))
case("palette sum error fails",
     not r["passed"] and "palette_sum" in failed_rules(r)
     and abs(r["summary"]["palette_sum"] - 0.9) < 1e-9)

# 6. Missing key light role fails; a light with no role at all fails.
r = evaluate(PASSING.replace("role=key", "role=fill"))
case("missing key light fails",
     not r["passed"] and "light_key" in failed_rules(r))
r = evaluate(PASSING.replace("light key_light at(0.2, 0.8) role=key",
                              "light key_light at(0.2, 0.8)"))
case("light without role fails",
     not r["passed"] and "light_role" in failed_rules(r))

# 7. Count notation inconsistent with the text fails.
r = evaluate(PASSING.replace('field subject: "a single cat" count=1',
                              'field subject: "a single cat" count=3'))
case("count vs singular text fails",
     not r["passed"] and "count_consistency" in failed_rules(r))
r = evaluate(PASSING.replace('field subject: "a single cat" count=1',
                              'field subject: "3 cats" count=1'))
case("count vs explicit numeral fails",
     not r["passed"] and "count_consistency" in failed_rules(r))

# 8. Depth label contradicting z order fails (overlapping boxes).
depth_bad = PASSING.replace(
    "object rug at(0.5, 0.15, 2.0) size=0.3 depth=back",
    "object rug at(0.5, 0.5, 2.0) size=0.3 depth=front")
r = evaluate(depth_bad)
case("depth label vs z order fails",
     not r["passed"] and "depth_order" in failed_rules(r))

# 9. Declared exaggeration without means fails; with means passes.
r = evaluate(PASSING.replace("intent exaggeration=none",
                              "intent exaggeration=declared"))
case("declared exaggeration without means fails",
     not r["passed"] and "intent_declared" in failed_rules(r))
r = evaluate(PASSING.replace("intent exaggeration=none",
                              "intent exaggeration=declared means=lens"))
case("declared exaggeration with means passes", r["passed"], str(r["lint"]))

# 10. Unsupported lines are collected and block passing.
r = evaluate(PASSING + "sparkle everything maximally\n")
case("unsupported line collected and fails",
     not r["passed"] and r["unsupported"] == ["sparkle everything maximally"]
     and "unsupported" in failed_rules(r))

# 11. check(): grammar/semantic errors carry line numbers, no judgement.
c = check(PASSING)
case("check passes clean spec", c["ok"] and c["errors"] == [], str(c))
bad = PASSING.replace("kind=living", "kind=undead") + "bogus statement\n"
c = check(bad)
case("check reports bad enum with line number",
     not c["ok"] and any(e["line"] == 2 and "kind" in e["reason"]
                         for e in c["errors"]), str(c))
case("check reports unsupported line with line number",
     any(e["reason"] == "unrecognized statement"
         and e["line"] == len(bad.splitlines()) for e in c["errors"]),
     str(c))
# check() is syntax/semantics only: a palette-sum error is lint, not check.
c = check(PASSING.replace("amber=#D9903A:0.1", "amber=#D9903A:0.2"))
case("check does not judge palette sum", c["ok"], str(c))

# 12. verdict/1 shape + canonical palette (hex, colorspace default srgb).
r = evaluate(PASSING)
case("verdict/1 shape", r["schema"] == "verdict/1"
     and r["tool"] == "stillframe" and r["errors"] == []
     and r["warnings"] == []
     and all(i["severity"] in ("error", "warning", "note", "none")
             for i in r["lint"]))
case("canonical palette export",
     r["palette"] == canonical_palette(PASSING)
     and r["palette"][0] == {"name": "warm_gray", "hex": "#8A7F72",
                             "share": 0.6, "colorspace": "srgb"},
     str(r["palette"]))
# Legacy name-only palette still parses/passes, hex omitted, warning raised.
legacy = PASSING.replace(
    "palette warm_gray=#8A7F72:0.6 cream=#F2EAD8:0.3 amber=#D9903A:0.1",
    "palette warm_gray=0.6 cream=0.3 amber=0.1")
r = evaluate(legacy)
case("name-only palette backward compatible + palette_hex warning",
     r["passed"] and all("hex" not in e for e in r["palette"])
     and [w["rule"] for w in r["warnings"]] == ["palette_hex"]
     and "framecheck" in r["warnings"][0]["detail"], str(r["lint"]))
case("invalid hex is a syntax error",
     not check("palette warm=#xyz:0.5 cream=0.5\n")["ok"]
     and not check("palette warm=#8A7F72 cream=0.5\n")["ok"])
case("colorspace declared by name, unknown preserved",
     canonical_palette("palette colorspace=unknown warm=1.0\n")
     == [{"name": "warm", "share": 1.0, "colorspace": "unknown"}])


passed = sum(1 for _, ok, _ in results if ok)
print("\n%d/%d passed" % (passed, len(results)))
if passed == len(results):
    print("ALL PASS")
else:
    raise SystemExit(1)
