"""Daily Firefox-VPN data use + low-data / account-switch alert decisions (stage 7). No Qt.

Port of Android `FxUsage`. Mozilla only reports "data left", so a day's use is the drop of that number
between two samples taken while a Firefox session runs. A rise (monthly reset) only moves the baseline;
a gap > 15 minutes (VPN was off) also only moves the baseline. One small JSON file, 62 days per account:
    {"acc": {id: {"email", "days": {"yyyymmdd": bytes}, "last", "t", "limit", "reset", "alert"}}, "active": id}
`record()` returns the notifications that are due (FxEvents); the caller shows them (tray.showMessage).
"""
import json, os, threading, time
from datetime import datetime, timedelta

KEEP_DAYS = 62
FRESH_SECONDS = 15 * 60


class DayUsage:
    def __init__(self, key: str, bytes_: int):
        self.key, self.bytes = key, bytes_


class FxEvents:
    """low: accounts that crossed the alert percent (once per account+reset date+percent);
    switched: the new active account when it changed since the previous sample (else None)."""
    def __init__(self, low=None, switched=None):
        self.low, self.switched = low or [], switched

    def __bool__(self):
        return bool(self.low or self.switched)


def gb(b) -> str:
    return f"{max(0, b) / 1073741824:.1f} GB"


def size(b) -> str:
    b = int(b)
    if b >= 1073741824: return f"{b / 1073741824:.1f} GB"
    if b >= 1048576: return f"{b // 1048576} MB"
    if b >= 1024: return f"{b // 1024} KB"
    return f"{b} B"


def short_name(email: str) -> str:
    return email.split("@", 1)[0] or email


def _day(dt: datetime) -> str:
    return dt.strftime("%Y%m%d")


class FxUsage:
    def __init__(self, path: str, clock=time.time):
        self.path, self._clock, self._lock = path, clock, threading.RLock()

    def _now(self) -> datetime:
        return datetime.fromtimestamp(self._clock())

    def _load(self) -> dict:
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, root: dict):
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(root, f)
        os.replace(tmp, self.path)

    def record(self, accounts, alert_percent: int, notify_switch: bool = True) -> FxEvents:
        """One sample of every account (core.FxAccountInfo list). Returns the notifications now due."""
        ev = FxEvents()
        with self._lock:
            root = self._load()
            accs = root.setdefault("acc", {})
            now_dt, now_t = self._now(), self._clock()
            today, oldest = _day(now_dt), _day(now_dt - timedelta(days=KEEP_DAYS))
            ids = {a.id for a in accounts}
            for gone in [k for k in accs if k not in ids]:   # removed accounts take their history along
                del accs[gone]
            for a in accounts:
                e = accs.setdefault(a.id, {})
                e["email"] = a.email
                if a.needs_sign_in or a.unlimited or a.limit_bytes <= 0:
                    continue
                days = e.setdefault("days", {})
                prev = e.get("last", -1)
                left = max(0, a.remaining_bytes)
                fresh = now_t - e.get("t", 0) <= FRESH_SECONDS
                if fresh and prev >= 0 and e.get("reset") == a.reset_date and left < prev:
                    days[today] = days.get(today, 0) + (prev - left)
                e.update(t=now_t, last=left, limit=a.limit_bytes, reset=a.reset_date)
                for k in [k for k in days if k < oldest]:
                    del days[k]
                if alert_percent > 0 and a.enabled:
                    used = (a.limit_bytes - left) * 100.0 / a.limit_bytes
                    key = f"{a.reset_date}#{alert_percent}"
                    if used >= alert_percent and e.get("alert") != key:
                        e["alert"] = key
                        ev.low.append(a)
            active = next((a for a in accounts if a.active), None)
            if active is not None:
                before = root.get("active", "")
                if notify_switch and alert_percent > 0 and before and before != active.id:
                    ev.switched = active
                root["active"] = active.id
            self._save(root)
        return ev

    def daily(self, account_id, days: int):
        """Last `days` days, oldest first, zeros included. account_id None = all accounts together."""
        with self._lock:
            accs = self._load().get("acc", {})
        start = self._now() - timedelta(days=days - 1)
        out = []
        for i in range(days):
            k = _day(start + timedelta(days=i))
            if account_id is not None:
                s = accs.get(account_id, {}).get("days", {}).get(k, 0)
            else:
                s = sum(v.get("days", {}).get(k, 0) for v in accs.values())
            out.append(DayUsage(k, s))
        return out

    def has_data(self) -> bool:
        with self._lock:
            return any(v.get("days") for v in self._load().get("acc", {}).values())


def notice_texts(ev: FxEvents, tr, alert_percent: int):
    """[(title, text)] for the tray balloon, from FxEvents. tr(key, **fmt) is the i18n lookup."""
    out = []
    for a in ev.low:
        used = round((a.limit_bytes - max(0, a.remaining_bytes)) * 100.0 / a.limit_bytes)
        out.append((tr("fx_alert_low_title", name=short_name(a.email)),
                    tr("fx_alert_low_text", pct=used, left=gb(a.remaining_bytes))))
    if ev.switched is not None:
        a = ev.switched
        left = tr("fx_acc_unlimited") if a.unlimited else gb(a.remaining_bytes)
        out.append((tr("fx_alert_switched_title"), tr("fx_alert_switched_text", name=short_name(a.email), left=left)))
    return out
