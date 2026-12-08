"""Firefox VPN location list (stage 5, part 1): country names, flags, cache-first loading, picker sheet.
Depends only on core, ui_kit (never main.py).

    sheet = FxLocationSheet(parent, current="DE", on_pick=lambda cc: ...)   # cc "" is never returned
    sheet.exec()
The sheet shows the cached list at once (FxLocationCache) and refreshes it from /locations in a worker
thread (Fx.with_api); a fresh list is saved back to the cache. Without any list: fx_locations_failed.
"""
import threading

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget

import core
from ui_kit import Btn, Icon, Sheet, L, flag_pixmap, pal, rtl


def scrolling(w):          # small copies of main.py helpers (main.py must not be imported here)
    sc = QScrollArea()
    sc.setWidgetResizable(True)
    sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    sc.setWidget(w)
    return sc


def dialog_button(text, on_click):
    b = QPushButton(text)
    b.setObjectName("link")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.clicked.connect(on_click)
    return b

# Persian names of every country Mozilla VPN (Mullvad's WireGuard network) can offer; the English name
# comes from the core. Codes without an entry fall back to the core's name.
NAMES_FA = {
    "AL": "آلبانی", "AR": "آرژانتین", "AT": "اتریش", "AU": "استرالیا", "BA": "بوسنی و هرزگوین",
    "BD": "بنگلادش", "BE": "بلژیک", "BG": "بلغارستان", "BR": "برزیل", "CA": "کانادا", "CH": "سوئیس",
    "CL": "شیلی", "CO": "کلمبیا", "CY": "قبرس", "CZ": "چک", "DE": "آلمان", "DK": "دانمارک",
    "EE": "استونی", "EG": "مصر", "ES": "اسپانیا", "FI": "فنلاند", "FR": "فرانسه", "GB": "بریتانیا",
    "GR": "یونان", "HK": "هنگ‌کنگ", "HR": "کرواسی", "HU": "مجارستان", "ID": "اندونزی", "IE": "ایرلند",
    "IL": "اسرائیل", "IN": "هند", "IT": "ایتالیا", "JP": "ژاپن", "KR": "کره‌ی جنوبی", "LT": "لیتوانی",
    "LU": "لوکزامبورگ", "LV": "لتونی", "MD": "مولداوی", "MX": "مکزیک", "MY": "مالزی", "NG": "نیجریه",
    "NL": "هلند", "NO": "نروژ", "NZ": "نیوزیلند", "PE": "پرو", "PH": "فیلیپین", "PL": "لهستان",
    "PT": "پرتغال", "RO": "رومانی", "RS": "صربستان", "SE": "سوئد", "SG": "سنگاپور", "SI": "اسلوونی",
    "SK": "اسلواکی", "TH": "تایلند", "TR": "ترکیه", "UA": "اوکراین", "US": "ایالات متحده",
    "UY": "اروگوئه", "ZA": "آفریقای جنوبی",
}


def location_name(code: str, name: str = "") -> str:
    """'Germany  (DE)' / 'آلمان  (DE)' like the Psiphon region buttons."""
    code = (code or "").upper()
    n = (NAMES_FA.get(code) if rtl() else None) or name or code
    return f"{n}  ({code})" if code and n != code else code


def location_label(l) -> str:
    """Row text: name + city (when the core gives one) + measured delay."""
    t = location_name(l.code, l.name)
    if getattr(l, "city", ""):
        t += f" · {l.city}"
    if getattr(l, "ping_ms", 0) > 0:
        t += f" · {l.ping_ms} ms"
    return t


def sort_locations(locs) -> list:
    """Recommended first, then by name; one entry per code."""
    seen, out = set(), []
    for l in locs:
        if l.code not in seen:
            seen.add(l.code)
            out.append(l)
    return sorted(out, key=lambda l: (not l.recommended, l.name.lower(), l.code))


def cached_locations(path=None) -> list:
    return sort_locations(core.FxLocationCache.load(path))


def fetch_locations(path=None, with_api=None):
    """Blocking (worker thread): list from the core, saved to the cache; None when no core answered."""
    with_api = with_api or core.Fx.with_api
    r = with_api(lambda c: c.locations())
    if not r:
        return None
    core.FxLocationCache.save(r, path)
    return sort_locations(r)


class _Loader(QObject):
    done = pyqtSignal(object)   # list or None


class FxLocationSheet(Sheet):
    def __init__(self, parent, current, on_pick, cache_path=None, with_api=None):
        super().__init__(parent, L("fx_location"), 380)
        self._pick, self._cache_path, self._with_api = on_pick, cache_path, with_api
        self.current = (current or "").upper()
        self.search = QLineEdit()
        self.search.setPlaceholderText(L("search"))
        self.v.addWidget(self.search)
        self.status = QLabel()
        self.status.setObjectName("hint")
        self.status.setWordWrap(True)
        self.v.addWidget(self.status)
        self.body = QWidget()
        self.bl = QVBoxLayout(self.body)
        self.bl.setContentsMargins(0, 0, 6, 0)
        self.bl.setSpacing(2)
        self.rows = []
        sc = scrolling(self.body)
        sc.setFixedHeight(320)
        self.v.addWidget(sc)
        self.search.textChanged.connect(self.filter)
        h = QHBoxLayout()
        h.addStretch()
        h.addWidget(dialog_button(L("cancel"), self.reject))
        self.v.addLayout(h)
        self.locations = cached_locations(cache_path)
        self._render()
        self.loader = _Loader()
        self.loader.done.connect(self._loaded)
        self.status.setText(L("fx_loading_locations"))
        threading.Thread(target=self._work, daemon=True).start()

    def _work(self):
        try:
            r = fetch_locations(self._cache_path, self._with_api)
        except Exception:
            r = None
        try:
            self.loader.done.emit(r)
        except RuntimeError:     # sheet closed before the worker finished
            pass

    def _loaded(self, r):
        if r:
            self.locations = r
            self._render()
            self.status.setText("")
        else:
            self.status.setText("" if self.locations else L("fx_locations_failed"))
            self.status.setObjectName("err" if not self.locations else "hint")
            self.status.setStyleSheet(self.styleSheet())   # re-polish after the objectName change

    def _render(self):
        while self.bl.count():
            it = self.bl.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self.rows = []
        for l in self.locations:
            row = _LocRow(location_label(l), l.code, l.code == self.current,
                          lambda _=False, c=l.code: self.picked(c))
            row.hay = f"{l.name} {NAMES_FA.get(l.code, '')} {l.city} {l.code}".lower()
            self.bl.addWidget(row)
            self.rows.append(row)
        self.bl.addStretch()
        self.filter(self.search.text())

    def filter(self, q):
        q = q.strip().lower()
        for row in self.rows:
            row.setVisible(not q or q in row.hay)

    def picked(self, cc):
        self._pick(cc)
        self.accept()


class _LocRow(Btn):
    """Same look as main.PickRow (flag, text, check mark)."""

    def __init__(self, text, cc, on, on_click):
        super().__init__("", "pick", on)
        self.hay = ""
        self.setStyleSheet("QPushButton#pick { padding: 0; }")
        self.setMinimumHeight(44)
        self.clicked.connect(on_click)
        h = QHBoxLayout(self)
        h.setContentsMargins(12, 6, 12, 6)
        h.setSpacing(12)
        flag = QLabel()
        flag.setPixmap(flag_pixmap(cc, 30))
        name = QLabel(text)
        if on:
            name.setStyleSheet(f"color:{pal()['primary']};")
        parts = [flag, name]
        h.addWidget(flag)
        h.addWidget(name, 1)
        if on:
            ck = Icon("check", 18, "primary", 2.6)
            parts.append(ck)
            h.addWidget(ck)
        for w in parts:
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
