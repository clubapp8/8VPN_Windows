"""i18n consistency check (stage 6).

Checks:
  1. every key present in only one of en/fa            -> ERROR
  2. every fx_*/sec_firefox/core_firefox string literal used in code
     that has no translation                          -> ERROR
  3. {placeholders} differ between en and fa           -> ERROR
  4. '%s' / '%d' style placeholders (we use str.format) -> ERROR
  5. non-fx keys never referenced in code                -> WARNING (exit 0)
     unused fx_* keys (UI pending)                    -> INFO only
Run:  python tools/check_i18n.py [--strict]   (--strict: unused keys fail too)
"""
import ast, os, re, string, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import i18n  # noqa: E402

KEY_RE = re.compile(r"^[a-z][a-z0-9_]*$")
FX_RE = re.compile(r"^(fx_[a-z0-9_]+|sec_firefox|core_firefox)$")
# config keys (core.Settings), not UI strings
SETTINGS_KEYS = {"fx_mode", "fx_country", "fx_transport", "fx_ip_version", "fx_fallback",
                 "fx_ping_fails", "fx_alert_percent"}
SKIP_DIRS = {"__pycache__", ".git", "build", "dist", "assets", "screenshots", "fxcore"}


def fields(s):
    try:
        return sorted({f[1] for f in string.Formatter().parse(s) if f[1] is not None})
    except ValueError as e:
        return ["<bad format: %s>" % e]


def py_files():
    for d, dirs, files in os.walk(ROOT):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        for f in files:
            if f.endswith(".py"):
                p = os.path.join(d, f)
                if os.path.abspath(p) in (os.path.abspath(i18n.__file__), os.path.abspath(__file__)):
                    continue
                yield p


def main():
    strict = "--strict" in sys.argv
    en, fa = i18n.T["en"], i18n.T["fa"]
    keys = set(en) | set(fa)
    errors, warns = [], []

    for k in sorted(set(en) ^ set(fa)):
        errors.append("key only in %s: %s" % ("en" if k in en else "fa", k))

    for k in sorted(set(en) & set(fa)):
        a, b = fields(en[k]), fields(fa[k])
        if a != b:
            errors.append("placeholder mismatch %s: en=%s fa=%s" % (k, a, b))
        for lang, s in (("en", en[k]), ("fa", fa[k])):
            if re.search(r"%[sd]", s):
                errors.append("%%s/%%d placeholder in %s.%s (use {name})" % (lang, k))
        if not en[k].strip() or not fa[k].strip():
            errors.append("empty text: %s" % k)

    used, dyn = set(), set()
    for p in py_files():
        try:
            tree = ast.parse(open(p, encoding="utf-8").read(), p)
        except SyntaxError as e:
            errors.append("syntax error %s: %s" % (p, e)); continue
        rel = os.path.relpath(p, ROOT)
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                v = n.value
                if KEY_RE.match(v) and v in keys:
                    used.add(v)
                elif FX_RE.match(v) and v not in keys and v not in SETTINGS_KEYS and not rel.startswith("tools" + os.sep + "test_"):
                    errors.append("%s:%d uses missing key %s" % (rel, n.lineno, v))
            elif isinstance(n, ast.JoinedStr):  # f"fx_err_{x}" -> dynamic prefix
                head = n.values[0] if n.values else None
                if isinstance(head, ast.Constant) and isinstance(head.value, str) and re.match(r"^(fx_|sec_)[a-z0-9_]*_$", head.value):
                    dyn.add(head.value)

    unused = sorted(k for k in keys if k not in used and not any(k.startswith(d) for d in dyn))
    # fx_* ported from Android for UI that is not wired yet -> INFO (not a warning)
    pending = [k for k in unused if k.startswith("fx_")]
    legacy = [k for k in unused if not k.startswith("fx_")]
    for k in legacy:
        warns.append("unused legacy key: " + k)

    print("keys: en=%d fa=%d  fx_*=%d  used=%d  dynamic prefixes=%s" % (
        len(en), len(fa), sum(k.startswith("fx_") for k in keys), len(used), sorted(dyn) or "-"))
    print("INFO  %d fx_* keys ported but UI not wired yet: %s" % (len(pending), " ".join(pending)))
    for w in warns: print("WARN ", w)
    for e in errors: print("ERROR", e)
    bad = errors or (strict and warns)
    print("RESULT:", "FAIL" if bad else "OK")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
