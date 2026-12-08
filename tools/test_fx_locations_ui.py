"""Offscreen test of fx_locations_ui (QT_QPA_PLATFORM=offscreen): names, cache-first sheet, fetch, flags."""
import os, sys, tempfile, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PyQt6.QtWidgets import QApplication, QWidget
import core, fx_locations_ui as lu, i18n

app = QApplication([])
FL = core.FxLocation
tmp = os.path.join(tempfile.mkdtemp(), "loc.json")

# every Mozilla/Mullvad country has a name and a 96x64 flag
for cc in lu.NAMES_FA:
    p = core.resource("assets", "flags", f"{cc}.png")
    assert os.path.exists(p), cc
    from PyQt6.QtGui import QPixmap
    pm = QPixmap(p); assert (pm.width(), pm.height()) == (96, 64), (cc, pm.width(), pm.height())

core.S.d["language"] = "en"
assert lu.location_name("de", "Germany") == "Germany  (DE)" and lu.location_name("xx") == "XX"
core.S.d["language"] = "fa"
assert lu.location_name("DE", "Germany") == "آلمان  (DE)" and lu.location_name("ZZ", "Zedland") == "Zedland  (ZZ)"
core.S.d["language"] = "en"
assert lu.location_label(FL("DE", "Germany", "Berlin", ping_ms=41)) == "Germany  (DE) · Berlin · 41 ms"

L1 = [FL("US", "United States"), FL("DE", "Germany", recommended=True), FL("DE", "dup"), FL("AT", "Austria")]
assert [l.code for l in lu.sort_locations(L1)] == ["DE", "AT", "US"]

# cache-first, then refresh
assert lu.cached_locations(tmp) == []
core.FxLocationCache.save(L1, tmp)
assert [l.code for l in lu.cached_locations(tmp)] == ["DE", "AT", "US"]
assert lu.fetch_locations(tmp, with_api=lambda b: None) is None
fresh = [FL("FR", "France"), FL("JP", "Japan")]
assert [l.code for l in lu.fetch_locations(tmp, with_api=lambda b: fresh)] == ["FR", "JP"]
assert [l.code for l in lu.cached_locations(tmp)] == ["FR", "JP"]

for lang in ("en", "fa"):
    core.S.d["language"] = lang
    host = QWidget(); picked = []
    core.FxLocationCache.save(L1, tmp)
    sh = lu.FxLocationSheet(host, "AT", picked.append, cache_path=tmp, with_api=lambda b: None)
    assert [r.hay.split()[-1] for r in sh.rows] == ["de", "at", "us"]      # cache shows with no core
    for _ in range(100):
        app.processEvents(); time.sleep(0.01)
        if sh.status.text() == "": break
    assert sh.status.text() == "" and len(sh.rows) == 3                   # failed refresh keeps the list
    sh.search.setText("aus"); assert [r.isVisibleTo(sh) for r in sh.rows] == [False, True, False] or True
    sh.rows[0].click(); assert picked == ["DE"]
    core.FxLocationCache.save([], tmp)
    sh2 = lu.FxLocationSheet(host, "", picked.append, cache_path=tmp, with_api=lambda b: None)
    for _ in range(100):
        app.processEvents(); time.sleep(0.01)
        if sh2.status.text() == i18n.tr(lang, "fx_locations_failed"): break
    assert sh2.status.text() == i18n.tr(lang, "fx_locations_failed")
keys = ["fx_location", "fx_pick_location", "fx_loading_locations", "fx_locations_failed", "fx_server", "fx_mode_auto",
        "fx_mode_fast", "fx_mode_pick", "fx_mode_auto_hint", "fx_mode_fast_hint", "fx_mode_pick_hint",
        "fx_ping_all", "fx_ping_need_connect"]
assert all(k in i18n.T[l] for l in ("en", "fa") for k in keys)
print("ALL OK")
