"""Pure geometry of the usage bars (no Qt). Run: python tools/test_fx_usage_ui.py"""
import os, sys, types
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    import PyQt6  # noqa: F401
    import fx_usage_ui as U
except ImportError:   # load only the pure functions from source when Qt is missing
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fx_usage_ui.py"), encoding="utf-8").read()
    head = src.split("class UsageBars")[0]
    head = "\n".join(l for l in head.splitlines() if not l.startswith(("from PyQt6", "from ui_kit", "import fx_usage")))
    U = types.SimpleNamespace(); exec(head, U.__dict__)
g = U.bar_geometry
assert g([], 100, 50) == [] and g([1], 0, 50) == [] and g([1], 100, 0) == []
b = g([0, 5, 10], 90, 40)
assert len(b) == 3 and b[2][3] == 40 and b[1][3] == 20 and b[0][3] == 2 and all(x[1] + x[3] == 40 for x in b)
assert b[0][0] < b[1][0] < b[2][0] and b[2][0] + b[2][2] <= 90
assert all(x[3] == 2 for x in g([0, 0, 0], 90, 40))                 # all zero: hairlines
assert g([1, 1000000], 100, 50)[0][3] == 2                          # tiny value still visible (min_h)
assert g([7], 100, 1)[0][3] == 1                                    # never taller than the area
assert U.day_label("20270131") == "31/1" and U.day_label("xx") == "xx"
print("fx_usage_ui geometry: OK")
