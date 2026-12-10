import ctypes
import html
import os
import re
import shutil
import sys
import threading
import time

from PyQt6.QtCore import QPoint, QRectF, QSize, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QDesktopServices, QFont, QIcon, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QPlainTextEdit, QPushButton,
                             QScrollArea, QSizePolicy, QSpinBox, QStackedWidget, QSystemTrayIcon, QTextEdit, QVBoxLayout, QWidget)

from fx_signin_ui import FxBridge
from fx_summary_ui import FxPoller, FxSummaryChip, tray_tooltip
import fx_usage
import core
from core import S, TELEGRAM, VERSION, Controller
from ui_kit import (L, Btn, Card, Chips, ClickCard, ConnectButton, Dot, Icon, IconButton, LogoMark, SectionTitle,
                    Segmented, Sheet, SwitchRow, Tile, flag_pixmap, fmt_rate, paint_icon, pal, qss, rtl)

GITHUB = "https://github.com/clubapp8/8VPN_Windows_linux"
GITHUB_ANDROID = "https://github.com/clubapp8/8vpn"

REGIONS = {
    "AT": ("Austria", "اتریش"), "AU": ("Australia", "استرالیا"), "BE": ("Belgium", "بلژیک"),
    "BG": ("Bulgaria", "بلغارستان"), "BR": ("Brazil", "برزیل"), "CA": ("Canada", "کانادا"),
    "CH": ("Switzerland", "سوئیس"), "CZ": ("Czechia", "چک"), "DE": ("Germany", "آلمان"),
    "DK": ("Denmark", "دانمارک"), "EE": ("Estonia", "استونی"), "ES": ("Spain", "اسپانیا"),
    "FI": ("Finland", "فنلاند"), "FR": ("France", "فرانسه"), "GB": ("United Kingdom", "بریتانیا"),
    "HR": ("Croatia", "کرواسی"), "HU": ("Hungary", "مجارستان"), "IE": ("Ireland", "ایرلند"),
    "ID": ("Indonesia", "اندونزی"), "IN": ("India", "هند"), "IT": ("Italy", "ایتالیا"), "JP": ("Japan", "ژاپن"), "LT": ("Lithuania", "لیتوانی"), "LV": ("Latvia", "لتونی"),
    "NL": ("Netherlands", "هلند"), "NO": ("Norway", "نروژ"), "PL": ("Poland", "لهستان"),
    "RO": ("Romania", "رومانی"), "RS": ("Serbia", "صربستان"), "SE": ("Sweden", "سوئد"),
    "SG": ("Singapore", "سنگاپور"), "SK": ("Slovakia", "اسلواکی"), "UA": ("Ukraine", "اوکراین"),
    "US": ("United States", "ایالات متحده"),
}
ROUTE_LABEL = {k: r.label for k, r in core.ROUTES.items()}


def region_name(cc):
    n = REGIONS.get(cc.upper())
    return f"{n[1] if rtl() else n[0]}  ({cc.upper()})" if n else cc.upper()


def active_label():
    return core.active_label(core.cfg())   # the running connection's route, or the saved one when idle


# ------------------------------------------------------------------ small builders
def card(margins=(16, 14, 16, 14), spacing=12):
    f = Card("card")
    v = QVBoxLayout(f)
    v.setContentsMargins(*margins)
    v.setSpacing(spacing)
    return f, v


def label(text, name=None, wrap=False):
    lab = QLabel(text)
    if name:
        lab.setObjectName(name)
    lab.setWordWrap(wrap)
    return lab


def field(title, widget):
    box = QWidget()
    v = QVBoxLayout(box)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(8)
    v.addWidget(label(title, "sub"))
    v.addWidget(widget)
    return box


def banner(text):
    """Soft tinted note with an info icon (Android Banner)."""
    f = Card("banner")
    h = QHBoxLayout(f)
    h.setContentsMargins(14, 12, 14, 12)
    h.setSpacing(10)
    h.addWidget(Icon("info", 20, "primary"))
    h.addWidget(label(text, None, True), 1)
    return f


def page_header(title, back, actions=()):
    """Round back button, bold title, optional round action buttons (Android Page)."""
    h = QHBoxLayout()
    h.setContentsMargins(0, 8, 0, 12)
    h.setSpacing(8)
    b = IconButton("back", 42, 2.0)
    b.clicked.connect(back)
    h.addWidget(b)
    h.addSpacing(4)
    h.addWidget(label(title, "page"), 1)
    for a in actions:
        h.addWidget(a)
    return h


def scrolling(widget_layout_owner):
    sc = QScrollArea()
    sc.setWidgetResizable(True)
    sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    sc.setWidget(widget_layout_owner)
    return sc


def clear_layout(layout, keep=()):
    """Remove everything from a layout (nested layouts too) and delete the widgets, except those in keep."""
    while layout.count():
        it = layout.takeAt(0)
        sub = it.layout()
        if sub is not None:
            clear_layout(sub, keep)
        w = it.widget()
        if w is not None and w not in keep:
            w.deleteLater()


def dialog_button(text, on_click):
    b = QPushButton(text)
    b.setObjectName("link")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.clicked.connect(on_click)
    return b


FX_SAMPLE_MIN_SECONDS = 120   # minimum gap between Firefox usage samples

class ConfirmSheet(Sheet):
    def __init__(self, parent, title, text, ok_text, on_ok):
        super().__init__(parent, title)
        self.v.addWidget(label(text, "sub", True))
        h = QHBoxLayout()
        h.addStretch()
        h.addWidget(dialog_button(L("cancel"), self.reject))
        h.addWidget(dialog_button(ok_text, lambda: (on_ok(), self.accept())))
        self.v.addLayout(h)


class PickRow(Btn):
    """One row of a picker dialog: flag, name and a check mark on the current choice."""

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


class RegionSheet(Sheet):
    def __init__(self, parent, current, on_pick):
        super().__init__(parent, L("region"), 380)
        self._pick = on_pick
        self.search = QLineEdit()
        self.search.setPlaceholderText(L("search"))
        self.v.addWidget(self.search)
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 6, 0)
        bl.setSpacing(2)
        self.rows = []
        cur = current.upper()
        entries = [("", L("region_auto"), "auto")] + [(cc, region_name(cc), " ".join(REGIONS[cc]).lower() + cc.lower()) for cc in REGIONS]
        for cc, text, hay in entries:
            row = PickRow(text, cc, cc == cur, lambda _=False, c=cc: self.picked(c))
            row.hay = hay
            bl.addWidget(row)
            self.rows.append(row)
        bl.addStretch()
        sc = scrolling(body)
        sc.setFixedHeight(320)
        self.v.addWidget(sc)
        self.search.textChanged.connect(self.filter)
        h = QHBoxLayout()
        h.addStretch()
        h.addWidget(dialog_button(L("cancel"), self.reject))
        self.v.addLayout(h)

    def filter(self, q):
        q = q.strip().lower()
        for row in self.rows:
            row.setVisible(not q or q in row.hay)

    def picked(self, cc):
        self._pick(cc)
        self.accept()


class RegionRow(Btn):
    """Flag + country name + chevron, used on Home and in Settings (Android RegionButton)."""

    def __init__(self, on_click, enabled=True):
        super().__init__("", "row")
        self.setStyleSheet("QPushButton#row { padding: 0; }")
        self.setMinimumHeight(48)
        self.setEnabled(enabled)
        self.clicked.connect(on_click)
        h = QHBoxLayout(self)
        h.setContentsMargins(14, 8, 14, 8)
        h.setSpacing(12)
        cc = S.psiphon_region
        flag = QLabel()
        flag.setPixmap(flag_pixmap(cc, 30))
        text = QLabel(region_name(cc) if cc else L("region_auto"))
        chev = Icon("chev_left" if rtl() else "chev_right", 20)
        for w in (flag, text, chev):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        h.addWidget(flag)
        h.addWidget(text, 1)
        h.addWidget(chev)

class FxCountryRow(Btn):
    """Flag + Firefox location name + chevron (Home and Settings)."""

    def __init__(self, on_click, enabled=True):
        super().__init__("", "row")
        self.setStyleSheet("QPushButton#row { padding: 0; }")
        self.setMinimumHeight(48)
        self.setEnabled(enabled)
        self.clicked.connect(on_click)
        from fx_locations_ui import location_name
        cc = S.fx_country if S.fx_mode == "pick" else ""   # like the Psiphon region row: empty until a location is chosen
        h = QHBoxLayout(self)
        h.setContentsMargins(14, 8, 14, 8)
        h.setSpacing(12)
        flag = QLabel()
        flag.setPixmap(flag_pixmap(cc, 30))
        text = QLabel(location_name(cc, "") if cc else L("fx_pick_location"))
        chev = Icon("chev_left" if rtl() else "chev_right", 20)
        for w in (flag, text, chev):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        h.addWidget(flag)
        h.addWidget(text, 1)
        h.addWidget(chev)


class SummaryRow(Btn):
    """'VPN · route' line that opens the options; shows a lock while connected."""

    def __init__(self, on_click):
        super().__init__("", "row")
        self.clicked.connect(on_click)
        self.kind = "chevron"
        self.restyle()

    def restyle(self):
        self.setStyleSheet("QPushButton#row { padding: 13px 16px 13px 46px; text-align: right; }" if rtl() else
                           "QPushButton#row { padding: 13px 46px 13px 16px; text-align: left; }")

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        x = 14 if rtl() else self.width() - 34
        paint_icon(p, self.kind, QRectF(x, (self.height() - 20) / 2, 20, 20), QColor(pal()["sub"]), 2.0)


# ------------------------------------------------------------------ pages
TELEGRAM_BRIDGE_BOT = "https://t.me/GetBridgesBot"


def entry_label(kind, where):
    """Name of one row of the address box: SOCKS5 / HTTP / both, for this PC or for other devices."""
    k = {"all": "addr_all", "socks": "addr_socks", "http": "addr_http"}[kind]
    return L(k + "_local") if where == "local" else L(k + "_lan", n=where)


class AddrBox(Card):
    """One eye-catching coloured box with every address and port you can connect to (live)."""

    def __init__(self):
        super().__init__("box")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(6)
        self.title = QLabel()
        self.title.setWordWrap(True)
        self.title.setStyleSheet(f"color:{pal()['primary']};font-size:13px;font-weight:700;")
        self.state = label("", "hint", True)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(4)
        v.addWidget(self.title)
        v.addLayout(self.rows)
        v.addWidget(self.state)

    def update_rows(self, cf, active):
        self.title.setText(L("share_current_title"))
        clear_layout(self.rows)
        rows = core.share_entries(cf)
        for kind, where, addr in rows:
            w = QWidget()
            w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            h = QVBoxLayout(w)           # name above, address below: nothing here is wider than the box
            h.setContentsMargins(0, 2, 0, 2)
            h.setSpacing(0)
            name = label(entry_label(kind, where), "sub", True)
            name.setMinimumWidth(0)
            name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            val = QLabel(addr)
            val.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
            val.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            val.setMinimumWidth(0)
            val.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            val.setStyleSheet(f"font-family:Consolas,monospace;font-size:13px;font-weight:600;color:{pal()['text']};")
            h.addWidget(name)
            h.addWidget(val)
            self.rows.addWidget(w)
        sharing = cf.socks_share or cf.http_share or cf.share_all
        lan_missing = sharing and not any(w != "local" for _, w, _ in rows)
        self.state.setText((L("lan_none") if lan_missing else L("share_active") if active else L("share_inactive")))


class BridgeEditor(QWidget):
    """Custom Tor bridges: a fixed-size scrollable box (so the options below stay reachable), a button that opens the
    Telegram bot that hands out bridges, and a button that pastes what you copied there."""

    def __init__(self, enabled=True):
        super().__init__()
        self._enabled = enabled
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        v.addWidget(label(L("bridges_custom_title"), "sub"))
        self.edit = QPlainTextEdit()
        self.edit.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.edit.setPlaceholderText(L("bridges_custom_hint"))
        self.edit.setFixedHeight(150)
        self.edit.setPlainText(S.tor_custom_bridges)
        self.edit.setEnabled(enabled)
        self.edit.textChanged.connect(self.changed)
        v.addWidget(self.edit)
        row = QHBoxLayout()
        row.setSpacing(8)
        bot = Btn(L("bridge_get_bot"), "tonal", icon="send")
        paste = Btn(L("bridge_paste"), "tonal", icon="copy")
        paste.setEnabled(enabled)
        bot.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(TELEGRAM_BRIDGE_BOT)))
        paste.clicked.connect(self.paste)
        row.addWidget(bot)
        row.addWidget(paste)
        row.addStretch()
        v.addLayout(row)
        self.info = label("", "hint", True)
        v.addWidget(self.info)
        v.addWidget(label(L("bridges_custom_note"), "hint", True))
        self.show_info()

    def show_info(self, note=""):
        lines = core.tor_lines(self.edit.toPlainText())
        bad = [x for x in lines if not core.tor_usable(x)]
        self.edit.setProperty("bad", "true" if (bad or not lines) else "false")
        self.edit.style().unpolish(self.edit)
        self.edit.style().polish(self.edit)
        if note:
            txt, err = note, False
        elif not lines:
            txt, err = L("bridges_custom_empty"), True
        elif bad:
            txt, err = L("bridges_custom_unsupported", n=len(bad), t=", ".join(sorted({core.tor_transport(x) for x in bad}))), True
        else:
            txt, err = L("bridges_custom_count", n=len(lines)), False
        self.info.setObjectName("err" if err else "hint")
        self.info.style().unpolish(self.info)
        self.info.style().polish(self.info)
        self.info.setText(txt)

    def changed(self):
        if self._enabled:
            S.set(tor_custom_bridges=self.edit.toPlainText())
        self.show_info()

    def paste(self):
        add = core.tor_lines(QApplication.clipboard().text())
        if not add:
            self.show_info(L("bridge_paste_empty"))
            return
        merged = list(dict.fromkeys(core.tor_lines(self.edit.toPlainText()) + add))
        self.edit.setPlainText("\n".join(merged))
        self.show_info(L("bridge_pasted", n=len(add)))


class SniEditor(QWidget):
    """Custom SNI names for the MASQUE handshake: one box, one name per line (or comma separated), with a live check."""

    def __init__(self, enabled=True):
        super().__init__()
        self._enabled = enabled
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        v.addWidget(label(L("sni_list"), "sub"))
        self.edit = QPlainTextEdit()
        self.edit.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.edit.setPlaceholderText(L("sni_list_hint"))
        self.edit.setFixedHeight(110)
        self.edit.setPlainText(S.sni_list)
        self.edit.setEnabled(enabled)
        self.edit.textChanged.connect(self.changed)
        v.addWidget(self.edit)
        self.info = label("", "hint", True)
        v.addWidget(self.info)
        self.show_info()

    def show_info(self):
        text = self.edit.toPlainText()
        good, bad = core.sni_names(text), core.sni_invalid(text)
        if not good:
            msg, err = L("sni_empty"), True
        elif bad:
            msg, err = L("sni_invalid", t=", ".join(bad)), True
        elif len(good) == 1:
            msg, err = L("sni_one_note"), False
        else:
            msg, err = L("sni_many_note", n=len(good)), False
        self.edit.setProperty("bad", "true" if (bad or not good) else "false")
        self.edit.style().unpolish(self.edit)
        self.edit.style().polish(self.edit)
        self.info.setObjectName("err" if err else "hint")
        self.info.style().unpolish(self.info)
        self.info.style().polish(self.info)
        self.info.setText(msg)

    def changed(self):
        if self._enabled:
            S.set(sni_list=self.edit.toPlainText())
        self.show_info()


class HomePage(QWidget):
    pinged = pyqtSignal(object)

    def __init__(self, win):
        super().__init__()
        self.win, self.ctl = win, win.ctl
        self._err = self._reason = ""
        self._attempt, self._tries = 0, 3
        self._ping, self._rx, self._tx, self._speed, self._exit = -1, 0.0, 0.0, -1.0, ""
        self._since, self._panel_open, self._testing = None, False, False

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 0, 4, 10)
        root.setSpacing(4)

        top = QHBoxLayout()
        top.setContentsMargins(0, 8, 12, 0)
        top.setSpacing(8)
        self.logo = LogoMark(36)
        title = QLabel("8 VPN")
        title.setObjectName("title")
        top.addWidget(self.logo)
        top.addSpacing(2)
        top.addWidget(title)
        top.addStretch()
        self.b_logs = IconButton("logs", 42, 2.0)
        self.b_logs.clicked.connect(win.open_logs)
        self.b_set = IconButton("settings", 42, 2.0)
        self.b_set.clicked.connect(win.open_settings)
        top.addWidget(self.b_logs)
        top.addWidget(self.b_set)
        root.addLayout(top)

        inner = QWidget()
        inner.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)   # content never widens the page
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sc.setWidget(inner)
        root.addWidget(sc)
        v = QVBoxLayout(inner)
        v.setContentsMargins(0, 4, 12, 8)
        v.setSpacing(10)

        # hero: connect button + status
        self.btn = ConnectButton(win.toggle)
        v.addWidget(self.btn, 0, Qt.AlignmentFlag.AlignHCenter)

        self.pill = Card("pill")
        pl = QHBoxLayout(self.pill)
        pl.setContentsMargins(14, 6, 14, 6)
        pl.setSpacing(8)
        self.dot, self.status = Dot(8), QLabel()
        self.flag = QLabel()
        self.flag.hide()
        pl.addWidget(self.dot)
        pl.addWidget(self.status)
        pl.addWidget(self.flag)
        v.addWidget(self.pill, 0, Qt.AlignmentFlag.AlignHCenter)
        self.sub = label("", wrap=True)
        self.sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.drop = label("", "hint", True)
        self.drop.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(self.sub)
        v.addWidget(self.drop)
        v.addSpacing(6)

        # stats: icon, value, label (same order as the Android card)
        self.stats, sl = card((6, 16, 6, 16), 0)
        row = QHBoxLayout()
        row.setSpacing(0)
        sl.addLayout(row)
        self.st = {}
        for key, ico in (("ping", "bolt"), ("download", "down"), ("upload", "up"), ("link_speed", "globe")):
            col = QVBoxLayout()
            col.setSpacing(0)
            lab, val = QLabel(), QLabel("—")
            for w in (lab, val):
                w.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lab.setObjectName("hint")
            val.setStyleSheet("font-size:14px;font-weight:600;")
            col.addWidget(Icon(ico, 18, "teal"), 0, Qt.AlignmentFlag.AlignHCenter)
            col.addSpacing(8)
            col.addWidget(val)
            col.addSpacing(2)
            col.addWidget(lab)
            row.addLayout(col, 1)
            self.st[key] = (lab, val)
        v.addWidget(self.stats)

        self.proxy_card = AddrBox()   # added at the bottom of the page, under the log preview

        # actions (only while connected)
        self.actions = QWidget()
        al = QHBoxLayout(self.actions)
        al.setContentsMargins(0, 2, 0, 0)
        al.setSpacing(8)
        self.b_test, self.b_rescan = Btn("", "tonal", icon="bolt"), Btn("", "tonal", icon="refresh")
        for b in (self.b_test, self.b_rescan):
            al.addWidget(b)
        self.test_lbl = label("", "hint")
        al.addWidget(self.test_lbl)
        al.addStretch()
        self.b_test.clicked.connect(self.run_ping)
        self.b_rescan.clicked.connect(self.ctl.rescan)
        self.pinged.connect(self.on_pinged)
        v.addWidget(self.actions)

        # connection setup card: mode, core family, collapsible options
        self.seg_fam = Segmented(self.set_family)
        self.setup, sv = card((12, 12, 12, 12), 10)
        self.summary = SummaryRow(self.toggle_panel)
        self.hint = label("", "hint", True)
        self.sni_box = QWidget()           # "SNI custom" switch under the options button (Android 8.10)
        self.sni_l = QVBoxLayout(self.sni_box)
        self.sni_l.setContentsMargins(2, 0, 2, 0)
        self.sni_l.setSpacing(8)
        self.panel = QWidget()
        self.panel_l = QVBoxLayout(self.panel)
        self.panel_l.setContentsMargins(2, 0, 2, 0)
        self.panel_l.setSpacing(12)
        for w in (self.seg_fam, self.summary, self.hint, self.sni_box, self.panel):
            sv.addWidget(w)
        self.fx_chip = FxSummaryChip()      # email + data left of the active Firefox account (hidden on other routes)
        v.addWidget(self.fx_chip)
        v.addSpacing(4)
        v.addWidget(self.setup)

        # last two log lines; click opens the Logs page
        self.logbtn = ClickCard(win.open_logs)
        ll = QVBoxLayout(self.logbtn)
        ll.setContentsMargins(14, 12, 14, 12)
        ll.setSpacing(0)
        self.loglbl = QLabel()
        self.loglbl.setObjectName("mono")
        self.loglbl.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        ll.addWidget(self.loglbl)
        v.addWidget(self.logbtn)
        v.addWidget(self.proxy_card)
        v.addStretch()

        ctl = self.ctl
        ctl.status.connect(self.on_status)
        ctl.message.connect(self.on_message)
        ctl.ping.connect(self.on_ping)
        ctl.traffic.connect(self.on_traffic)
        ctl.exit_info.connect(self.on_exit)
        ctl.speed.connect(self.on_speed)
        ctl.log.connect(self.on_log)

        self.clock = QTimer(self)
        self.clock.timeout.connect(self.update_status_line)
        self.clock.start(1000)
        self._log_timer = QTimer(self)
        self._log_timer.setSingleShot(True)
        self._log_timer.timeout.connect(self.update_logs)

    # ---- helpers
    @property
    def idle(self):
        return self.ctl.phase == "idle"

    def set_state(self, **kw):
        for k, val in kw.items():
            setattr(self, "_" + k, val)
        self.update_stats()
        self.update_status_line()

    # ---- full render
    def refresh(self):
        self._built_idle = self.idle
        self.b_logs.setToolTip(L("logs"))
        self.b_set.setToolTip(L("settings"))
        self.b_test.setText(L("ping_testing") if self._testing else L("ping_test"))
        self.b_rescan.setText(L("rescan"))
        for key, (lab, _) in self.st.items():
            lab.setText(L(key))
        fam = core.route_of(S).family
        self.seg_fam.set_items([("aether", L("core_aether")), ("psiphon", L("core_psiphon")), ("tor", L("core_tor")), ("firefox", L("core_firefox"))], fam, self.idle)
        self.build_panel()
        self.update_all()

    def on_fx_summary(self, sm):
        self.fx_chip.set_summary(sm)
        self.update_fx_chip()

    def update_fx_chip(self):
        if not core.uses_firefox(core.cfg()):
            self.fx_chip.hide()

    def update_all(self):
        self.update_fx_chip()
        ph, idle = self.ctl.phase, self.idle
        live = ph == "connected"
        c = pal()
        color = c["teal"] if live else c["sub"] if idle else c["amber"]
        qc = QColor(color)
        self.pill.tint = qc
        self.pill.update()
        self.dot.set_color(qc)
        if getattr(self, "_st_col", None) != color:
            self._st_col = color
            self.status.setStyleSheet(f"color:{color};font-size:15px;font-weight:600;")
        self.status.setText(L(ph))
        self.btn.set_phase(ph)
        cf = core.cfg()
        show_proxy = cf.mode == "proxy" or cf.socks_share or cf.http_enabled or cf.http_share or cf.share_all
        self.proxy_card.setVisible(show_proxy)
        if show_proxy:
            self.proxy_card.update_rows(cf, live)
        self.actions.setVisible(live)
        self.b_rescan.setVisible(core.route_of(cf).family == "aether")
        self.hint.setVisible(not idle)
        self.hint.setText(L("locked_hint"))
        self.panel.setVisible(self._panel_open and idle)
        mode = L("vpn") if cf.mode == "vpn" else L("proxy")
        self.summary.setText(f"{mode}  ·  {active_label()}")
        self.summary.kind = "lock" if not idle else ("chev_up" if self._panel_open else "chevron")
        self.summary.setEnabled(idle)
        self.summary.restyle()
        self.summary.update()
        self.drop.setText(L("last_drop", r=self._reason) if self._reason else "")
        self.update_stats()
        self.update_status_line()
        self.update_logs()

    def update_stats(self):
        live = self.ctl.phase == "connected"
        vpn = core.cfg().mode == "vpn"
        vals = {
            "ping": L("ms", v=self._ping) if live and self._ping >= 0 else "—",
            "download": fmt_rate(self._rx) if live and vpn else "—",
            "upload": fmt_rate(self._tx) if live and vpn else "—",
            "link_speed": (fmt_rate(self._speed) if self._speed >= 0 else "…") if live else "—",
        }
        for k, t in vals.items():
            self.st[k][1].setText(t)

    def update_flag(self):
        """Flag of the exit country next to the status while connected; Tor shows the 'auto' globe."""
        cf = core.cfg()
        r = core.route_of(cf)
        pm, key, tip = None, "", ""
        if self.ctl.phase == "connected":
            if r.family == "tor":
                pm, key = flag_pixmap("", 26), "tor"
            else:
                m = re.search(r"\(([A-Za-z]{2})\)\s*$", self._exit or "")
                cc = m.group(1).upper() if m else ""
                if not cc and r.psiphon and len(cf.psiphon_region) == 2:
                    cc = cf.psiphon_region.upper()
                if cc:
                    pm, key, tip = flag_pixmap(cc, 26), cc, region_name(cc)
        if pm is None or pm.isNull():
            self.flag.hide()
            return
        if self.flag.property("cc") != key:
            self.flag.setPixmap(pm)
            self.flag.setToolTip(tip)
            self.flag.setProperty("cc", key)
        self.flag.show()

    def update_status_line(self):
        self.update_flag()
        ph, c = self.ctl.phase, pal()
        if ph == "reconnecting" or (ph == "connecting" and self._attempt > 1):
            txt, col = L("attempt", a=self._attempt, t=self._tries), c["amber"]
        elif ph == "idle" and self._err:
            txt, col = self._err, c["danger"]
        elif ph == "idle":
            txt, col = L("tap"), c["sub"]
        elif ph == "connected":
            t = int(time.time() - self._since) if self._since else 0
            parts = [active_label()] + ([self._exit] if self._exit else [])
            parts.append(f"{t // 3600:02d}:{t % 3600 // 60:02d}:{t % 60:02d}")
            txt, col = "  ·  ".join(parts), c["sub"]
        else:
            txt, col = "", c["sub"]
        self.sub.setText(txt)
        if getattr(self, "_sub_col", None) != col:
            self._sub_col = col
            self.sub.setStyleSheet(f"color:{col};")

    def update_logs(self):
        lines = list(self.ctl.logs)[-2:]
        self.logbtn.setVisible(bool(lines))
        fm = self.loglbl.fontMetrics()
        self.loglbl.setText("\n".join(fm.elidedText(l, Qt.TextElideMode.ElideRight, 340) for l in lines))

    # ---- panel
    def build_panel(self):
        self.build_sni()
        while self.panel_l.count():
            it = self.panel_l.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        r, add = core.route_of(S), self.panel_l.addWidget
        pick_route = lambda x: self.put(route=x)
        route = lambda keys: field(L("route"), Chips([(k, ROUTE_LABEL[k]) for k in keys], r.name, pick_route))
        if r.family == "aether":
            add(route(("aether", "aether_psiphon", "aether_tor", "aether_firefox")))
            if r.name == "aether_psiphon":
                add(field(L("region"), RegionRow(self.pick_region)))
            add(field(L("protocol"), Chips(core.PROTOCOLS, S.protocol, lambda x: self.put(protocol=x))))
            if S.protocol in ("masque", "mim"):
                add(field(L("transport"), Chips([("h3", "HTTP/3 (QUIC)"), ("h2", "HTTP/2 (TCP)")], S.carrier, lambda x: self.put(carrier=x))))
        elif r.family == "psiphon":
            add(route(("psiphon_only", "psiphon_reverse")))
            add(field(L("region"), RegionRow(self.pick_region)))
            add(field(L("psiphon_mode"), Chips([("auto", L("auto")), ("cdn", "CDN")], S.psiphon_mode, lambda x: self.put(psiphon_mode=x))))
        elif r.family == "firefox":
            pass    # one route only; the server choice is added below
        else:
            add(route(("tor_only", "tor_reverse")))
            add(field(L("bridges"), Chips([("auto", L("auto")), ("always", L("always")), ("never", L("never")),
                                           ("custom", L("bridges_custom"))], S.tor_bridges, lambda x: self.put(tor_bridges=x))))
            if S.tor_bridges == "custom":
                add(BridgeEditor(self.idle))
        if r.usesFirefox:
            add(field(L("fx_server"), Chips([("auto", L("fx_mode_auto")), ("fast", L("fx_mode_fast")), ("pick", L("fx_mode_pick"))],
                                            S.fx_mode, self.pick_fx_mode)))
            # always visible (like the Psiphon region): choosing a location switches the server to "Choose"
            add(field(L("fx_location"), FxCountryRow(self.pick_fx_country, self.idle)))
            if S.fx_mode != "pick":
                add(label(L("fx_mode_%s_hint" % S.fx_mode), "hint", True))

    def build_sni(self):
        """One switch under the options button: on = the MASQUE handshake uses your SNI names (default
        chatgpt.com), so Wi-Fi / ADSL lines that connect only with a custom name work at once."""
        while self.sni_l.count():
            it = self.sni_l.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        r = core.route_of(S)
        show = r.family == "aether" and S.protocol in ("masque", "mim")
        self.sni_box.setVisible(show)
        if not show:
            return
        on = S.sni_mode == "custom"
        row = SwitchRow(L("sni_custom_btn"), on, self.toggle_sni)
        row.setEnabled(self.idle)
        self.sni_l.addWidget(row)
        if on:
            self.sni_l.addWidget(SniEditor(self.idle))
        else:
            self.sni_l.addWidget(label(L("sni_custom_off_note"), "hint", True))

    def toggle_sni(self, v):
        if not self.idle:
            return
        lst = S.sni_list if (not v or core.sni_names(S.sni_list)) else core.DEFAULTS["sni_list"]
        self.put(sni_mode="custom" if v else "auto", sni_list=lst)

    def pick_fx_mode(self, mode):
        """Auto / Fast / Choose chip. "Choose" without a location yet opens the list first: the
        settings drop "pick" back to "auto" while no country is set, so the chip could never stay on it."""
        if not self.idle:
            return
        if mode == "pick" and len(S.fx_country or "") != 2:
            self.pick_fx_country()
        else:
            self.put(fx_mode=mode)

    def pick_fx_country(self):
        if self.idle:
            from fx_locations_ui import FxLocationSheet
            FxLocationSheet(self.win, S.fx_country if S.fx_mode == "pick" else "",
                            lambda cc: self.put(fx_mode="pick", fx_country=cc)).exec()   # picking selects "Choose" itself

    def put(self, **kw):
        if self.idle:
            S.set(**kw)
            self.refresh()
            self.win.mark_dirty("settings")

    def set_family(self, fam):
        if core.route_of(S).family != fam:
            self.put(route={"aether": "aether", "psiphon": "psiphon_only", "tor": "tor_only", "firefox": "firefox"}[fam])

    def toggle_panel(self):
        self._panel_open = not self._panel_open
        self.update_all()

    def pick_region(self):
        if self.idle:
            RegionSheet(self.win, S.psiphon_region, lambda cc: self.put(psiphon_region=cc)).exec()

    def run_ping(self):
        if self._testing or self.ctl.phase != "connected":
            return
        self._testing = True
        self.b_test.setText(L("ping_testing"))
        port = core.exit_port(core.cfg())

        def work():
            r = core.socks_get(port, "cp.cloudflare.com", "/generate_204", 8)
            self.pinged.emit(r[0] if r else None)
        threading.Thread(target=work, daemon=True).start()

    def on_pinged(self, ms):
        self._testing = False
        self.b_test.setText(L("ping_test"))
        if ms is None:
            self.test_lbl.setText(L("ping_none"))
        else:
            self._ping = ms
            self.test_lbl.setText(L("ms", v=ms))
            self.update_stats()

    # ---- controller callbacks
    def on_status(self, phase, attempt, tries):
        if attempt:
            self._attempt, self._tries = attempt, tries
        self._since = (self._since or time.time()) if phase == "connected" else None
        if phase == "idle":
            self._ping, self._rx, self._tx, self._speed, self._exit = -1, 0.0, 0.0, -1.0, ""
            self.test_lbl.setText("")
        if self.idle != getattr(self, "_built_idle", None):
            self.refresh()   # lock / unlock the option cards
        else:
            self.update_all()

    def on_message(self, key):
        key, _, arg = (key or "").partition("|")
        if not key or key == "stopped":
            self._err = ""
        elif key.startswith("r_"):
            # why the link last dropped / could not connect (shown as "Last drop: ...")
            self._reason = L(key, n=arg) if arg else L(key)
            self._err = ""
            self.update_all()
            return
        else:
            self._err = L(key)
        self.update_status_line()

    def on_ping(self, ms): self.set_state(ping=ms)
    def on_traffic(self, rx, tx): self.set_state(rx=rx, tx=tx)
    def on_exit(self, text): self.set_state(exit=text)
    def on_speed(self, bps): self.set_state(speed=bps)
    def on_log(self, _line):
        if not self._log_timer.isActive():
            self._log_timer.start(150)


SECTIONS = (   # key, title (i18n key), icon
    ("general", "sec_general", "settings"),
    ("core", "sec_core", "bolt"),
    ("routing", "sec_routing", "globe"),
    ("psiphon", "sec_psiphon", "send"),
    ("tor", "sec_tor", "lock"),
    ("advanced", "sec_advanced", "code"),
    ("lan", "sec_lan", "share"),
    ("firefox", "sec_firefox", "globe"),
)


class SettingsPage(QWidget):
    fx_ping_done = pyqtSignal(bool)
    """Settings as a list of buttons (General, Aether core, Routing, ...). A tap opens that section on its own page;
    Clear cache is the last button of the list and works with one tap."""

    def __init__(self, win):
        super().__init__()
        self.win, self.ctl = win, win.ctl
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(16, 0, 8, 10)
        self.scroll = None
        self.section = None      # None = the list of sections
        self._note = ""
        self._fx_ping = ""       # "", "busy" or an i18n key of the last delay-test result
        self.fx_ping_done.connect(self._on_fx_ping)

    # ---- navigation
    def open_section(self, name):
        self.section = name
        self._note = ""
        self.build(reset=True)

    def close_section(self):
        self.section = None
        self.build(reset=True)

    def reset(self):
        """Called when the page is opened from Home: always start on the list."""
        self.section = None
        self._note = ""
        if self._fx_ping != "busy":
            self._fx_ping = ""
        self.scroll = None

    def put(self, key, value, rebuild=False):
        S.set(**{key: value})
        if key == "autostart":
            core.set_autostart(bool(value))
        if key in ("language", "theme"):
            self.win.refresh()
        elif rebuild:
            self.build()
            self.win.home.refresh()

    def fx_service(self):
        """Lazily created bridge + accounts service for the Firefox account sheet."""
        return self.win.fx_bridge, self.win.fx_svc

    def open_fx_accounts(self):
        from fx_accounts_ui import FxAccountsSheet
        b, svc = self.fx_service()
        FxAccountsSheet(self.win, b, svc, usage=self.win.fx_usage).exec()

    def pick_fx_mode(self, mode):
        if mode == "pick" and len(S.fx_country or "") != 2:
            self.pick_fx_country()     # no location yet: "pick" would be reset to "auto", so ask first
        else:
            self.put("fx_mode", mode, True)

    def pick_fx_country(self):
        from fx_locations_ui import FxLocationSheet

        def chosen(cc):
            S.set(fx_mode="pick", fx_country=cc)      # both together (see Settings._sanitize)
            self.build()
            self.win.home.refresh()
        FxLocationSheet(self.win, S.fx_country if S.fx_mode == "pick" else "", chosen).exec()

    def run_fx_ping(self):
        """Delay test of every Firefox location (needs the running tunnel; the core answers 409 when it is off)."""
        sess = core.Fx.session
        if self._fx_ping == "busy":
            return
        if sess is None or not sess.alive:
            self._fx_ping = "fx_ping_need_connect"
            self.build()
            return
        self._fx_ping = "busy"
        self.build()

        def work():
            try:
                ok = bool(core.Fx.with_api(lambda c: c.ping_locations()))
            except Exception:
                ok = False
            self.fx_ping_done.emit(ok)
        threading.Thread(target=work, daemon=True).start()

    def _on_fx_ping(self, ok):
        self._fx_ping = "fx_ping_done" if ok else "fx_ping_failed"
        if self.section == "firefox":
            self.build()

    def build_firefox(self, new_card, chips, switch, number, action):
        g = new_card()
        action(g, "lock", L("fx_account_card"), self.open_fx_accounts, chevron=True)
        g.addWidget(label(L("fx_account_card_hint"), "hint", True))
        g = new_card()
        g.addWidget(field(L("fx_server"), Chips([("auto", L("fx_mode_auto")), ("fast", L("fx_mode_fast")), ("pick", L("fx_mode_pick"))],
                                                S.fx_mode, self.pick_fx_mode)))
        g.addWidget(label(L("fx_mode_%s_hint" % S.fx_mode), "hint", True))
        g.addWidget(FxCountryRow(self.pick_fx_country))   # always visible; choosing a location selects "Choose"
        g = new_card()
        chips(g, L("transport"), "fx_transport", [("h2", "HTTP/2 (TCP)"), ("h3", "HTTP/3 (QUIC)")])
        chips(g, L("ipv"), "fx_ip_version", [("auto", L("auto")), ("ipv4", "IPv4"), ("ipv6", "IPv6")])
        switch(g, L("fx_fallback"), "fx_fallback")
        g.addWidget(label(L("fx_fallback_note"), "hint", True))
        number(g, L("fx_ping_fails"), "fx_ping_fails", 1, 20)
        number(g, L("fx_alert_percent"), "fx_alert_percent", 0, 100)
        g.addWidget(label(L("fx_http_note"), "hint", True))
        g = new_card()
        busy = self._fx_ping == "busy"
        action(g, "refresh", L("fx_pinging" if busy else "fx_ping_all"), self.run_fx_ping, enabled=not busy)
        if self._fx_ping and not busy:
            g.addWidget(label(L(self._fx_ping), "hint", True))
        g = new_card()   # credit + license note (GPL-3.0 core inside an AGPL-3.0 app; unofficial, Mozilla trademark)
        g.addWidget(label(L("fx_credit_title"), "gtitle"))
        g.addWidget(label(L("fx_credit_text"), "hint", True))
        g.addWidget(label(L("fx_core_credit"), "hint", True))
        g.addWidget(label(L("fx_license_note"), "hint", True))

    def build(self, reset=False):
        keep = 0 if (reset or not self.scroll) else self.scroll.verticalScrollBar().value()
        clear_layout(self.root)
        about = IconButton("info", 42, 2.0)
        about.clicked.connect(self.win.open_about)
        titles = {k: t for k, t, _ in SECTIONS}
        if self.section in titles:
            self.root.addLayout(page_header(L(titles[self.section]), self.close_section, [about]))
        else:
            self.section = None
            self.root.addLayout(page_header(L("settings"), self.win.go_home, [about]))

        running = self.ctl.phase != "idle"   # options stay editable; a running connection keeps its own copy
        body = QWidget()
        body.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)   # content never widens the page
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 10, 10)
        v.setSpacing(8)
        self.scroll = scrolling(body)
        self.root.addWidget(self.scroll)

        def new_card():
            fr, lay = card((16, 16, 16, 16), 16)
            v.addWidget(fr)
            return lay

        def chips(lay, title, key, items, rebuild=True):
            # a chip does not repaint itself: the page is rebuilt so the picked one is shown (scroll position is kept)
            lay.addWidget(field(title, Chips(items, S.d[key], lambda x, k=key: self.put(k, x, True))))

        def switch(lay, title, key):
            lay.addWidget(SwitchRow(title, bool(S.d[key]), lambda val, k=key: self.put(k, bool(val))))

        def number(lay, title, key, lo, hi):
            sp = QSpinBox()
            sp.setRange(lo, hi)
            sp.setValue(int(S.d[key]))
            sp.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
            sp.valueChanged.connect(lambda val, k=key: self.put(k, int(val)))
            lay.addWidget(field(title, sp))
            return sp

        def text(lay, title, key, hint="", endpoint=False, host=False):
            e = QLineEdit(str(S.d[key]))
            e.setPlaceholderText(hint)
            check = (lambda v: core.clean_endpoint(v) is not None) if endpoint else core.valid_host if host else None

            def changed(val, k=key):
                val = val.strip()
                self.put(k, val)
                if check:
                    bad = bool(val) and not check(val)
                    e.setProperty("bad", "true" if bad else "false")
                    e.style().unpolish(e)
                    e.style().polish(e)
            e.textChanged.connect(changed)
            lay.addWidget(field(title, e))
            if check and S.d[key] and not check(S.d[key]):
                e.setProperty("bad", "true")
                lay.addWidget(label(L("endpoint_invalid" if endpoint else "addr_invalid"), "err", True))
            return e

        def action(lay, icon, title, fn, danger=False, enabled=True, chevron=False):
            b = Btn("", "action")
            b.setStyleSheet("QPushButton#action { padding: 0; }")
            b.setMinimumHeight(52 if chevron else 48)
            b.setEnabled(enabled)
            b.clicked.connect(fn)
            h = QHBoxLayout(b)
            h.setContentsMargins(14, 8, 14, 8)
            h.setSpacing(12)
            ic = Icon(icon, 20, "danger" if danger else "primary", 2.0)
            t = QLabel(title)
            t.setStyleSheet(f"color:{pal()['danger'] if danger else pal()['text']};")
            parts = [ic, t]
            h.addWidget(ic)
            h.addWidget(t, 1)
            if chevron:
                ch = Icon("chev_left" if rtl() else "chev_right", 20)
                parts.append(ch)
                h.addWidget(ch)
            for w in parts:
                w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            lay.addWidget(b)

        if running:
            v.addWidget(banner(L("apply_next")))
            rc = Btn(L("reconnect_now"), "tonal", icon="refresh")
            rc.setMinimumHeight(44)
            rc.clicked.connect(self.win.reconnect)
            v.addWidget(rc)

        sec = self.section
        if sec is None:
            # ---- the list: one button per section, Clear cache last
            g = new_card()
            for key, title_key, icon in SECTIONS:
                action(g, icon, L(title_key), lambda _=False, k=key: self.open_section(k), chevron=True)
            g = new_card()
            action(g, "trash", L("clear_cache"), self.clear_cache, True, not running)
            if self._note:
                g.addWidget(label(self._note, "hint", True))

        elif sec == "general":
            g = new_card()
            chips(g, L("language"), "language", [("fa", "فارسی"), ("en", "English")], False)
            chips(g, L("theme"), "theme", [("dark", L("dark")), ("light", L("light"))], False)
            chips(g, L("default_mode"), "mode", [("vpn", L("vpn")), ("proxy", L("proxy"))])
            switch(g, L("autostart"), "autostart")
            switch(g, L("auto_connect"), "auto_connect")
            switch(g, L("start_min"), "start_minimized")
            switch(g, L("close_tray"), "hide_on_close")
            switch(g, L("keep_awake"), "keep_awake")
            chips(g, L("split_tunnel"), "split_mode",
                  [("off", L("split_off")), ("include", L("split_include")), ("exclude", L("split_exclude"))])
            if S.split_mode != "off":
                text(g, L("split_apps"), "split_apps", L("split_hint"))
                g.addWidget(label(L("split_note"), "hint", True))
            g.addWidget(label(L("admin_note"), "hint", True))

        elif sec == "core":
            g = new_card()
            g.addWidget(label(f'{L("core_version")}: {core.AETHER_CORE_VERSION}', "hint", True))
            chips(g, L("protocol"), "protocol", core.PROTOCOLS)
            chips(g, L("transport"), "carrier", [("h3", "HTTP/3 (QUIC)"), ("h2", "HTTP/2 (TCP)")], False)
            if S.protocol in ("masque", "mim"):
                chips(g, L("sni_mode"), "sni_mode", [("auto", L("sni_auto")), ("base", L("sni_base")), ("custom", L("sni_custom"))], False)
                if S.sni_mode == "custom":
                    g.addWidget(SniEditor(True))
                else:
                    g.addWidget(label(L("sni_base_note" if S.sni_mode == "base" else "sni_auto_note"), "hint", True))
            chips(g, L("scan"), "scan", [(x, x) for x in ("turbo", "balanced", "thorough", "verified", "ironclad")], False)
            chips(g, L("noize"), "noize", [("default", L("default"))] + [(x, x) for x in ("off", "light", "firewall", "balanced", "gfw", "aggressive")], False)
            chips(g, L("ipv"), "ip_version", [("4", "IPv4"), ("6", "IPv6"), ("dual", "IPv4 + IPv6")], False)
            switch(g, L("quick"), "quick_reconnect")
            switch(g, L("fresh"), "fresh_after_drop")
            number(g, L("tries"), "max_tries", 1, 999)
            number(g, L("retry_delay"), "retry_delay_ms", 100, 60000)
            number(g, L("pingfails"), "ping_fails", 1, 20)
            number(g, L("ping_interval"), "ping_interval", 1, 60)
            text(g, L("endpoint"), "endpoint", L("endpoint_hint"), True)
            text(g, L("endpoint2"), "endpoint2", L("endpoint_hint"), True)
            text(g, L("upstream"), "upstream", L("upstream_hint"))

        elif sec == "routing":
            g = new_card()
            text(g, L("route_block"), "route_block", L("route_hint"))
            text(g, L("route_direct"), "route_direct", L("route_hint"))
            text(g, L("dns"), "dns", "1.1.1.1, 1.0.0.1")

        elif sec == "psiphon":
            g = new_card()
            g.addWidget(field(L("region"), RegionRow(lambda: RegionSheet(self.win, S.psiphon_region, lambda cc: self.put("psiphon_region", cc, True)).exec())))
            chips(g, L("psiphon_mode"), "psiphon_mode", [("auto", L("auto")), ("cdn", "CDN")], False)

        elif sec == "tor":
            g = new_card()
            chips(g, L("bridges"), "tor_bridges", [("auto", L("auto")), ("always", L("always")), ("never", L("never")),
                                                   ("custom", L("bridges_custom"))], False)
            if S.tor_bridges == "custom":
                g.addWidget(BridgeEditor(True))

        elif sec == "advanced":
            g = new_card()
            chips(g, L("perf"), "perf", [(x, x) for x in ("auto", "low", "medium", "high")], False)
            text(g, L("extra"), "extra_args", L("extra_hint"))
            number(g, L("mtu"), "mtu", 1280, 9000)
            chips(g, L("stack"), "tun_stack", [("mixed", "mixed"), ("system", "system"), ("gvisor", "gVisor")], False)
            action(g, "logs", L("open_logs"), self.win.open_logs)

        elif sec == "firefox":
            self.build_firefox(new_card, chips, switch, number, action)

        elif sec == "lan":
            g = new_card()
            # Every address and port, live: shown as soon as sharing is switched on, before any device connects
            box = AddrBox()
            g.addWidget(box)
            lay_sw = lambda title, key: g.addWidget(SwitchRow(title, bool(S.d[key]), lambda val, k=key: self.put(k, bool(val), True)))

            def refresh_addr(*_):
                box.update_rows(S, self.ctl.phase == "connected")

            # One address + port for SOCKS5 and HTTP that always carries the final output of the current mode
            lay_sw(L("share_all"), "share_all")
            if S.share_all:
                sp_all = number(g, L("share_all_port"), "share_all_port", 1024, 65535)
                sp_all.valueChanged.connect(refresh_addr)
                e = text(g, L("share_all_addr"), "share_all_host", "0.0.0.0", host=True)
                e.textChanged.connect(refresh_addr)
                g.addWidget(label(L("share_all_note"), "hint", True))

            sp_socks = number(g, L("socks"), "socks_port", 1024, 65535)
            lay_sw(L("socks_share"), "socks_share")
            if S.socks_share:
                e = text(g, L("socks_addr"), "socks_host", "0.0.0.0", host=True)
                e.textChanged.connect(refresh_addr)

            # HTTP proxy: "this PC" and "other devices" are two separate switches
            lay_sw(L("http_local"), "http_enabled")
            lay_sw(L("http_share"), "http_share")
            sp_http = number(g, L("http"), "http_port", 1024, 65535)
            if S.http_share:
                e = text(g, L("http_addr"), "http_host", "0.0.0.0", host=True)
                e.textChanged.connect(refresh_addr)
            switch(g, L("http_proxy"), "system_proxy")
            switch(g, L("free_ports"), "free_ports")
            for sp in (sp_socks, sp_http):
                sp.valueChanged.connect(refresh_addr)
            refresh_addr()
            if S.socks_share or S.http_share or S.share_all:
                g.addWidget(label(L("lan_warn"), "err", True))
                g.addWidget(label(L("lan_howto"), "hint", True))
            g.addWidget(label(L("ports_note"), "hint", True))

        v.addStretch()
        QTimer.singleShot(0, lambda: self.scroll.verticalScrollBar().setValue(keep))

    def clear_cache(self):
        """One tap: deletes the saved Aether / Psiphon / Tor / sing-box data (the settings stay)."""
        if self.ctl.phase != "idle":
            return
        for sub in ("aether", "singbox"):
            shutil.rmtree(os.path.join(core.DATA_DIR, sub), ignore_errors=True)
        for f in ("singbox.json",):
            try:
                os.remove(os.path.join(core.DATA_DIR, f))
            except OSError:
                pass
        self._note = L("cache_cleared")
        self.build()


class LogsPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win, self.ctl = win, win.ctl
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(16, 0, 14, 12)
        self.view = QTextEdit()
        self.view.setReadOnly(True)
        self.view.setFrameShape(QFrame.Shape.NoFrame)
        self.view.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.holder = Card("card")
        hl = QVBoxLayout(self.holder)
        hl.setContentsMargins(14, 12, 8, 12)
        hl.addWidget(self.view)
        self.empty = QWidget()
        el = QVBoxLayout(self.empty)
        el.addStretch()
        el.addWidget(Icon("logs", 44, "line"), 0, Qt.AlignmentFlag.AlignHCenter)
        el.addSpacing(12)
        self.empty_lbl = QLabel()
        self.empty_lbl.setObjectName("sub")
        self.empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        el.addWidget(self.empty_lbl)
        el.addStretch()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(200)
        self._timer.timeout.connect(self.render)
        self.ctl.log.connect(self.append)

    def append(self, _line):
        if self.isVisible() and not self._timer.isActive():
            self._timer.start()

    def render(self):
        """Newest line first; timestamps dimmed, error lines in the error colour (like the Android Logs page)."""
        lines = list(self.ctl.logs)
        self.empty.setVisible(not lines)
        self.holder.setVisible(bool(lines))
        c = pal()
        out = []
        for ln in reversed(lines):
            bad = "error" in ln.lower() or "fail" in ln.lower()
            body = c["danger"] if bad else c["text"]
            if len(ln) > 9 and ln[2] == ":" and ln[5] == ":":
                out.append(f'<span style="color:{c["sub"]}">{html.escape(ln[:8])}</span>'
                           f'<span style="color:{body}">{html.escape(ln[8:])}</span>')
            else:
                out.append(f'<span style="color:{body}">{html.escape(ln)}</span>')
        self.view.setHtml('<div style="white-space:pre-wrap">' + "<br>".join(out) + "</div>")

    def build(self):
        clear_layout(self.root, keep=(self.holder, self.empty))
        cp, rm = IconButton("copy", 42, 2.0), IconButton("trash", 42, 2.0, tint="danger")
        cp.clicked.connect(lambda: QApplication.clipboard().setText("\n".join(self.ctl.logs)))
        rm.clicked.connect(self.clear)
        self.root.addLayout(page_header(L("logs"), self.win.go_home, [cp, rm]))
        self.root.addWidget(self.holder, 1)
        self.root.addWidget(self.empty, 1)
        self.empty_lbl.setText(L("no_logs"))
        self.render()

    def show_all(self):
        self.render()

    def clear(self):
        self.ctl.logs.clear()
        self.render()
        self.win.home.update_logs()


def read_versions():
    out = {}
    try:
        with open(os.path.join(core.CORE_DIR, "versions.txt"), encoding="utf-8") as f:
            for ln in f:
                if "=" in ln:
                    k, v = ln.strip().split("=", 1)
                    out[k] = v
    except OSError:
        pass
    return out


class AboutPage(QWidget):
    checked = pyqtSignal(object)  # ("ok", (tag, newer, url)) or ("fail", None)

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(16, 0, 8, 10)
        self._upd = ("idle", None)   # idle | checking | latest | failed | available
        self.checked.connect(self.on_checked)

    def check_update(self):
        state, data = self._upd
        if state == "checking":
            return
        if state == "available":
            QDesktopServices.openUrl(QUrl(data[2]))
            return
        self._upd = ("checking", None)
        self.build()

        def work():
            try:
                self.checked.emit(("ok", core.check_update()))
            except Exception:
                self.checked.emit(("fail", None))
        threading.Thread(target=work, daemon=True).start()

    def on_checked(self, res):
        kind, data = res
        self._upd = ("failed", None) if kind == "fail" else (("available", data) if data[1] else ("latest", data))
        self.build()

    def build(self):
        clear_layout(self.root)
        c = pal()
        self.root.addLayout(page_header(L("about"), self.win.open_settings))
        body = QWidget()
        body.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 10, 10)
        v.setSpacing(14)
        self.root.addWidget(scrolling(body))

        # logo, name and version badge
        head = QWidget()
        hl = QVBoxLayout(head)
        hl.setContentsMargins(0, 8, 0, 0)
        hl.setSpacing(0)
        name = QLabel("8 VPN")
        name.setStyleSheet("font-size:24px;font-weight:700;")
        pc = QColor(c["primary"])
        badge = QLabel("v" + VERSION)
        badge.setStyleSheet(f"background: rgba({pc.red()},{pc.green()},{pc.blue()},36); color:{c['primary']};"
                            "border-radius: 11px; padding: 3px 12px; font-size: 12px; font-weight: 600;")
        hl.addWidget(LogoMark(84), 0, Qt.AlignmentFlag.AlignHCenter)
        hl.addSpacing(14)
        hl.addWidget(name, 0, Qt.AlignmentFlag.AlignHCenter)
        hl.addSpacing(6)
        hl.addWidget(badge, 0, Qt.AlignmentFlag.AlignHCenter)
        v.addWidget(head)

        ver = read_versions()
        unknown = L("version_unknown")
        info, il = card((16, 16, 16, 16), 14)
        for title, val in ((L("app_version"), VERSION), (L("core_version"), core.AETHER_CORE_VERSION),
                           (L("singbox_version"), ver.get("singbox", unknown))):
            row = QHBoxLayout()
            lab = QLabel(title)
            lab.setStyleSheet(f"color:{c['sub']};")
            val_l = QLabel(val)
            val_l.setStyleSheet("font-weight:600;")
            row.addWidget(lab, 1)
            row.addWidget(val_l)
            il.addLayout(row)
        v.addWidget(info)

        def tile_row(on_click, kind, title_text, sub_text, title_color=None, sub_style=None, trailing=True):
            rc = ClickCard(on_click)
            rl = QHBoxLayout(rc)
            rl.setContentsMargins(14, 14, 14, 14)
            rl.setSpacing(14)
            rl.addWidget(Tile(kind, 42, 22))
            col = QVBoxLayout()
            col.setSpacing(0)
            t = label(title_text, None, True)
            t.setStyleSheet(f"font-weight:600;color:{title_color or c['text']};")
            col.addWidget(t)
            if sub_text:
                s = label(sub_text, None, True)
                s.setStyleSheet(sub_style or f"font-size:12px;color:{c['sub']};")
                col.addWidget(s)
            rl.addLayout(col, 1)
            if trailing:
                rl.addWidget(Icon("chev_left" if rtl() else "chev_right", 20, "sub"))
            v.addWidget(rc)

        # update check (same idea as the Android app)
        state, data = self._upd
        avail = state == "available"
        note = {"idle": "update_tap", "checking": "update_checking", "latest": "update_latest",
                "failed": "update_failed"}.get(state)
        sub_color = c["danger"] if state == "failed" else c["sub"]
        tile_row(self.check_update, "down" if avail else "refresh",
                 L("update_available", v=data[0]) if avail else L("update_check"), L(note) if note else "",
                 title_color=c["primary"] if avail else None,
                 sub_style=f"font-size:12px;color:{sub_color};", trailing=False)

        def open_url(u):
            return lambda: QDesktopServices.openUrl(QUrl(u))

        tile_row(open_url(GITHUB), "code", L("github"), GITHUB.replace("https://github.com/", ""),
                 sub_style=f"font-family:Consolas,monospace;font-size:12px;color:{c['sub']};")
        tile_row(open_url(GITHUB_ANDROID), "code", L("github_android"), GITHUB_ANDROID.replace("https://github.com/", ""),
                 sub_style=f"font-family:Consolas,monospace;font-size:12px;color:{c['sub']};")
        tile_row(open_url(TELEGRAM), "send", L("telegram"), "@" + TELEGRAM.rstrip("/").rsplit("/", 1)[-1],
                 sub_style=f"font-family:Consolas,monospace;font-size:12px;color:{c['sub']};")

        lic, ll = card((16, 16, 16, 16), 10)
        ll.addWidget(label(L("license_title"), "gtitle"))
        ll.addWidget(label(L("license_text"), "sub", True))
        credits = QLabel("github.com/CluvexStudio/Aether\ngithub.com/SagerNet/sing-box\nwintun.net\ngithub.com/armanlife/arman-vpn-client")
        credits.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        credits.setStyleSheet(f"font-family:Consolas,monospace;font-size:12px;color:{c['sub']};")
        ll.addWidget(credits)
        v.addWidget(lic)
        v.addStretch()


# ------------------------------------------------------------------ main window
class MainWindow(QWidget):
    def __init__(self, ctl: Controller):
        super().__init__()
        self.ctl = ctl
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(430, 720)
        self.setWindowTitle("8 VPN")
        self.icon = QIcon(core.resource("assets", "icon.png"))
        self.setWindowIcon(self.icon)
        self._drag = None
        self._qss = None
        self._dirty = set()
        self._restart = False
        self._running = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(1, 1, 1, 1)
        outer.setSpacing(0)

        chrome = QHBoxLayout()
        chrome.setContentsMargins(0, 6, 8, 0)
        chrome.addStretch()
        for kind, fn in (("minus", self.showMinimized), ("close", self.close)):
            b = IconButton(kind, 30, 2.0)
            b.clicked.connect(fn)
            chrome.addWidget(b)
        outer.addLayout(chrome)

        self.stack = QStackedWidget()
        outer.addWidget(self.stack)
        self.fx_bridge = FxBridge(self)       # one account service shared by Home, Settings and the tray
        self.fx_svc = self.fx_bridge.service()
        self.home, self.settings, self.logs, self.about = HomePage(self), SettingsPage(self), LogsPage(self), AboutPage(self)
        for pg in (self.home, self.settings, self.logs, self.about):
            self.stack.addWidget(pg)

        self.fx_bridge.summary.connect(self.home.on_fx_summary)
        self.fx_bridge.summary.connect(self.on_fx_summary)
        self.fx_usage = fx_usage.FxUsage(os.path.join(os.path.dirname(core.FX_DATA_DIR), "fx_usage.json"))
        self._fx_last_sample = float("-inf")   # monotonic time of the last usage sample (see on_fx_accounts)
        self.fx_bridge.accounts.connect(self.on_fx_accounts)
        self.fx_poller = FxPoller(self.fx_svc, enabled=lambda: core.uses_firefox(core.cfg()) and self.ctl.phase == "connected",
                                  parent=self)
        QTimer.singleShot(0, self.fx_poller.start)

        # tray
        self.tray = QSystemTrayIcon(self.icon, self)
        self.tray.activated.connect(lambda r: self.toggle_window() if r == QSystemTrayIcon.ActivationReason.Trigger else None)
        self.tray_menu = QMenu()
        self.a_show, self.a_toggle, self.a_quit = QAction(), QAction(), QAction()
        self.a_show.triggered.connect(self.show_window)
        self.a_toggle.triggered.connect(self.toggle)
        self.a_quit.triggered.connect(self.quit_app)
        for a in (self.a_show, self.a_toggle):
            self.tray_menu.addAction(a)
        self.tray_menu.addSeparator()
        self.tray_menu.addAction(self.a_quit)
        self.tray.setContextMenu(self.tray_menu)
        self.tray.show()
        ctl.status.connect(self.on_status)

        self.refresh()

    # ---- rendering
    def mark_dirty(self, *names):
        """Pages other than the visible one are rebuilt only when they are opened."""
        self._dirty.update(names)
        cur = self.stack.currentWidget()
        for n in names:
            if getattr(self, n) is cur:
                self._build(n)

    def _build(self, name):
        if name in self._dirty:
            self._dirty.discard(name)
            getattr(self, name).build()

    def refresh(self):
        sheet = qss()
        if sheet != self._qss:  # re-parsing the app stylesheet re-polishes every widget: do it only on a real change
            self._qss = sheet
            QApplication.instance().setStyleSheet(sheet)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft if rtl() else Qt.LayoutDirection.LeftToRight)
        self.a_show.setText(L("tray_show"))
        self.a_quit.setText(L("tray_quit"))
        self.a_toggle.setText(L("tray_disconnect") if self.ctl.phase != "idle" else L("tray_connect"))
        self.home.refresh()
        self.mark_dirty("settings", "logs", "about")
        self.update()

    def on_status(self, phase, *_):
        self.a_toggle.setText(L("tray_disconnect") if phase != "idle" else L("tray_connect"))
        running = phase != "idle"
        if running != self._running:
            self._running = running
            self.mark_dirty("settings")  # show / hide the "applies next time" note (built when opened)
        if phase == "idle" and self._restart:
            self._restart = False
            QTimer.singleShot(400, self.toggle)  # "Reconnect now": start again once the old session is gone

    def paintEvent(self, _):
        c = pal()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 22, 22)
        p.fillPath(path, QColor(c["bg"]))
        p.setPen(QPen(QColor(c["border"]), 1))
        p.drawPath(path)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and e.position().y() < 62:
            if core.IS_LINUX and self.windowHandle() is not None and self.windowHandle().startSystemMove():
                return   # the window manager moves it (the only way on Wayland)
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag is not None and e.buttons() & Qt.MouseButton.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, _):
        self._drag = None

    # ---- navigation
    def go_home(self): self.stack.setCurrentWidget(self.home)
    def open_settings(self):
        self.settings.reset()
        self._dirty.add("settings")
        self._build("settings")
        self.stack.setCurrentWidget(self.settings)

    def open_about(self):
        self._build("about")
        self.stack.setCurrentWidget(self.about)

    def open_logs(self):
        self._build("logs")
        self.logs.show_all()
        self.stack.setCurrentWidget(self.logs)

    # ---- actions
    def toggle(self):
        h = self.home
        if self.ctl.phase == "idle":
            h._err = ""
            h._reason = ""
            if S.mode == "vpn" and not core.is_admin():
                h._err = L("need_admin_ask")
                h.update_status_line()
                if core.IS_LINUX:
                    # No restart needed: one polkit prompt gives sing-box the right to create the TUN adapter.
                    QApplication.processEvents()
                    if not core.grant_tun_permission(self.ctl._log):
                        h._err = L("admin_denied")
                        h.update_status_line()
                        return
                    h._err = ""
                    h.update_status_line()
                else:
                    if core.relaunch_as_admin(["--connect"]):
                        QTimer.singleShot(300, self.quit_app)
                    else:
                        h._err = L("admin_denied")
                        h.update_status_line()
                    return
            self.ctl.start()
        elif self.ctl.phase != "stopping":
            self._restart = False   # a manual disconnect cancels a pending "Reconnect now"
            self.ctl.stop()

    def reconnect(self):
        """Apply changed settings right away: stop the running connection, then connect again."""
        if self.ctl.phase == "idle":
            self.toggle()
        elif self.ctl.phase != "stopping":
            self._restart = True
            self.ctl.stop()
        else:
            self._restart = True

    def on_fx_accounts(self, accounts, _threshold=0.0):
        """Usage sample + low-data / account-changed balloons. Only while connected through Firefox VPN
        (the data drop between samples is the use of this session). Failures never reach the UI."""
        try:
            cfg = core.cfg()
            if not (core.uses_firefox(cfg) and self.ctl.phase == "connected" and accounts):
                return
            now = time.monotonic()
            if now - self._fx_last_sample < FX_SAMPLE_MIN_SECONDS:   # refresh/enable/move re-emit: skip
                return
            self._fx_last_sample = now
            pct = int(getattr(cfg, "fx_alert_percent", 0) or 0)
            ev = self.fx_usage.record(accounts, pct, notify_switch=True)
            for title, text in fx_usage.notice_texts(ev, lambda k, **kw: L(k, **kw), pct):
                self.tray.showMessage(title, text, self.icon, 6000)
        except Exception as e:
            print("fx usage:", e)

    def on_fx_summary(self, sm):
        base = "8 VPN"
        self.tray.setToolTip(tray_tooltip(base, sm) if core.uses_firefox(core.cfg()) else base)

    def show_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def toggle_window(self):
        self.hide() if self.isVisible() else self.show_window()

    def quit_app(self):
        self.hide()            # the window disappears at once; the cores are stopped right after
        self.fx_poller.stop()
        self.tray.hide()
        self.ctl.shutdown()    # runs once; the later calls (aboutToQuit, main) return immediately
        core.restore_system_proxy()
        QApplication.quit()

    def closeEvent(self, e):
        e.ignore()
        if S.hide_on_close and self.tray.isVisible():
            self.hide()
            self.tray.showMessage("8 VPN", L("tray_hint"), self.icon, 3000)
        else:
            self.quit_app()


# ------------------------------------------------------------------ entry
def single_instance(wait_s=0.0):
    """Named mutex (Windows) or lock file (Linux) so only one copy runs. Returns False if another copy is alive."""
    if core.IS_LINUX:
        import fcntl
        end = time.time() + wait_s
        while True:
            f = open(os.path.join(core.DATA_DIR, "instance.lock"), "w")
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                single_instance.handle = f   # the lock lives as long as the process
                return True
            except OSError:
                f.close()
                if time.time() >= end:
                    return False
                time.sleep(0.2)
    if not core.IS_WIN:
        return True
    k = ctypes.windll.kernel32
    end = time.time() + wait_s
    while True:
        h = k.CreateMutexW(None, False, "Local\\8VPN_Windows_Single")
        if k.GetLastError() != 183:  # ERROR_ALREADY_EXISTS
            single_instance.handle = h
            return True
        k.CloseHandle(h)
        if time.time() >= end:
            return False
        time.sleep(0.2)


def main():
    argv = sys.argv[1:]
    # The release builds ask for admin rights through their manifest before anything starts.
    # This covers running from source: ask for them first and open only in the elevated copy.
    if core.IS_WIN and not core.is_admin() and "--no-elevate" not in argv:
        if core.relaunch_as_admin(argv):
            return 0
    if not single_instance(6.0 if "--connect" in argv else 0.0):
        return 0
    if core.IS_WIN:
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("clubapp8.8VPN")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    if core.IS_WIN:
        app.setFont(QFont("Segoe UI", 10))
    else:   # the system font (Segoe UI does not exist there)
        f = app.font()
        f.setPointSize(10)
        app.setFont(f)
        app.setDesktopFileName("8vpn")   # matches 8vpn.desktop: window icon and grouping on Wayland
    ctl = Controller()
    core.restore_system_proxy()  # undo a proxy left behind by a crash
    w = MainWindow(ctl)
    app.aboutToQuit.connect(ctl.shutdown)
    if "--minimized" not in argv and not S.start_minimized:
        w.show()
    if "--connect" in argv or S.auto_connect:
        QTimer.singleShot(150, w.toggle)
    code = app.exec()
    # Make sure nothing is left running: stop the cores, restore the proxy, then end the process.
    try:
        ctl.shutdown()
        core.restore_system_proxy()
    finally:
        os._exit(code)


if __name__ == "__main__":
    sys.exit(main())
