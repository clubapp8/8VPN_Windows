"""Daily data-use card for the Firefox accounts page (stage 7). QPainter only (no QtCharts).

    card = FxUsageCard(usage, accounts=lambda: core.Fx.cached_accounts)   # usage: fx_usage.FxUsage
    card.refresh()                                                        # call when the page is shown / accounts change
`bar_geometry` is pure (tested without Qt in tools/test_fx_usage_ui.py).
"""
from datetime import datetime

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QPainter
from PyQt6.QtWidgets import QLabel, QVBoxLayout, QWidget

import fx_usage
from ui_kit import Card, Chips, L, SectionTitle, alpha, pal, rtl


def bar_geometry(values, width: float, height: float, gap_ratio: float = 0.25, min_h: float = 2.0):
    """[(x, y, w, h)] bars, left to right, for `values` (bytes) inside width x height. Zero days get a
    hairline of min_h so the axis stays readable; a bar never exceeds `height`. All-zero => all hairlines."""
    n = len(values)
    if n == 0 or width <= 0 or height <= 0:
        return []
    slot = width / n
    bw = max(1.0, slot * (1 - gap_ratio))
    peak = max(values)
    out = []
    for i, v in enumerate(values):
        h = min(height, max(min_h, height * v / peak)) if peak > 0 and v > 0 else min(min_h, height)
        out.append((i * slot + (slot - bw) / 2, height - h, bw, h))
    return out


def day_label(key: str) -> str:
    """'20270131' -> '31/1' (short, language-neutral)."""
    try:
        d = datetime.strptime(key, "%Y%m%d")
        return f"{d.day}/{d.month}"
    except ValueError:
        return key


class UsageBars(QWidget):
    def __init__(self, days=()):
        super().__init__()
        self.days = list(days)
        self.setMinimumHeight(120)

    def set_days(self, days):
        self.days = list(days)
        self.update()

    def paintEvent(self, _):
        if not self.days:
            return
        c = pal()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        label_h = 16
        ch = max(10, h - label_h)
        vals = [d.bytes for d in self.days]
        keys = [d.key for d in self.days]
        geo = bar_geometry(vals, w, ch)
        if rtl():                     # time runs right-to-left in Persian: newest bar on the left
            geo = [(w - x - bw, y, bw, bh) for x, y, bw, bh in geo]
        peak = max(vals)
        for i, (x, y, bw, bh) in enumerate(geo):
            col = c["primary"] if vals[i] > 0 else c["border"]
            if vals[i] > 0 and vals[i] == peak:
                col = c["teal"]
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(alpha(col, 1.0))
            p.drawRoundedRect(QRectF(x, y, bw, bh), min(3.0, bw / 2), min(3.0, bw / 2))
        # first / middle / last day under the bars
        p.setPen(alpha(c["sub"], 1.0))
        f = p.font(); f.setPixelSize(10); p.setFont(f)
        n = len(keys)
        for i in sorted({0, n // 2, n - 1}):
            x, _y, bw, _h = geo[i]
            p.drawText(QRectF(x - 24 + bw / 2, ch + 2, 48, label_h - 2), Qt.AlignmentFlag.AlignCenter, day_label(keys[i]))
        p.end()


class FxUsageCard(Card):
    """Range chips (7 / 30 days), account chips (all / each), totals line and the bars."""

    def __init__(self, usage, accounts=lambda: []):
        super().__init__("card")
        self.usage, self.accounts = usage, accounts
        self.range, self.acc_id = 7, None
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(16, 14, 16, 14)
        self.root.setSpacing(10)
        self.refresh()

    def _clear(self):
        while self.root.count():
            it = self.root.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def pick_range(self, v):
        self.range = v
        self.refresh()

    def pick_account(self, v):
        self.acc_id = v
        self.refresh()

    def refresh(self):
        self._clear()
        accs = list(self.accounts() or [])
        if self.acc_id is not None and self.acc_id not in {a.id for a in accs}:
            self.acc_id = None
        self.root.addWidget(SectionTitle(L("fx_usage_title")))
        self.root.addWidget(Chips([(7, L("fx_usage_7")), (30, L("fx_usage_30"))], self.range, self.pick_range))
        if len(accs) > 1:
            self.root.addWidget(Chips([(None, L("fx_usage_all"))] + [(a.id, fx_usage.short_name(a.email)) for a in accs],
                                      self.acc_id, self.pick_account))
        days = self.usage.daily(self.acc_id, self.range)
        if not any(d.bytes for d in days):
            lab = QLabel(L("fx_usage_empty"))
            lab.setWordWrap(True)
            lab.setObjectName("sub")
            self.root.addWidget(lab)
        else:
            total, peak = sum(d.bytes for d in days), max(d.bytes for d in days)
            line = QLabel("  ·  ".join((L("fx_usage_total", size=fx_usage.size(total)),
                                        L("fx_usage_today", size=fx_usage.size(days[-1].bytes)),
                                        L("fx_usage_peak", size=fx_usage.size(peak)))))
            line.setObjectName("sub")
            line.setWordWrap(True)
            self.root.addWidget(line)
            self.root.addWidget(UsageBars(days))
            if self.acc_id is None and len(accs) > 1:       # per-account totals for the range
                self.root.addWidget(SectionTitle(L("fx_usage_by_account")))
                for a in accs:
                    s = sum(d.bytes for d in self.usage.daily(a.id, self.range))
                    r = QLabel(f"{fx_usage.short_name(a.email)}   {fx_usage.size(s)}")
                    r.setObjectName("sub")
                    self.root.addWidget(r)
        note = QLabel(L("fx_usage_note"))
        note.setWordWrap(True)
        note.setObjectName("sub")
        self.root.addWidget(note)
