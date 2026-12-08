"""Logic behind the Firefox accounts screen (no Qt here, so it can be tested anywhere).

The UI (stage 4, part 2+) owns one FxAccountsService, gives it an `emit(event, *args)` callback that hops to the
UI thread (a pyqtSignal does that) and reads/changes accounts through its methods. Every method returns at once:
the blocking work runs on a daemon thread, against the core that `Fx.with_api` provides (the running VPN
session's core, else a temporary management core without TUN).

Events (emit(name, *args)):
  "busy"        (bool)                      a job started / all jobs ended
  "accounts"    (list[FxAccountInfo], float threshold_percent)
  "summary"     (FxSummary)                 active account + quota text, for the home page / tray
  "sign_in"     (FxSignIn | None, str mode) mode: "new" | "again"; step working/need_*/done/failed/cancelled
  "op"          (str name, FxOp)            result of reorder/enabled/refresh/activate/remove/threshold
  "unreachable" ()                          no core could be reached (message key: fx_acc_err_unreachable)
"""
import threading
import time

import core

SIGN_IN_POLL = 1.0       # seconds between GET /signin/{id} while the core says "working"
SIGN_IN_TIMEOUT = 150.0  # give up waiting for one step after this long


class FxSummary:
    """What the home page and the tray tooltip show: the active (else first usable) account and its data."""

    def __init__(self, email="", quota="", has_accounts=False, active=False):
        self.email, self.quota, self.has_accounts, self.active = email, quota, has_accounts, active

    def tooltip(self) -> str:
        return " · ".join(x for x in (self.email, self.quota) if x)

    def __eq__(self, o):
        return isinstance(o, FxSummary) and self.__dict__ == o.__dict__


def summarize(accounts) -> FxSummary:
    """accounts: list[FxAccountInfo] or None."""
    if not accounts:
        return FxSummary()
    a = next((x for x in accounts if x.active), None)
    on = a is not None
    if a is None:
        a = next((x for x in accounts if x.enabled and not x.needs_sign_in), accounts[0])
    return FxSummary(a.email, a.quota_text(), True, on)


class FxAccountsService:
    def __init__(self, emit, runner=None, log=print, poll=SIGN_IN_POLL, timeout=SIGN_IN_TIMEOUT):
        self._emit_cb = emit
        # runner(block) -> block's result or None; blocking. Tests pass a fake.
        self._runner = runner or (lambda block: core.Fx.with_api(block, log=log))
        self._log = log
        self._poll, self._timeout = poll, timeout
        self._same_tries, self._last = 30, None   # answer: max polls while the core repeats the same step
        self._lock = threading.Lock()
        self._jobs = 0
        self.accounts = None            # last list[FxAccountInfo]
        self.threshold = 95.0
        self.summary = FxSummary()
        self._sid = ""                  # id of the sign-in the person is in the middle of
        self._cancel = threading.Event()

    # ------------------------------------------------------------ plumbing
    def _emit(self, name, *args):
        try:
            self._emit_cb(name, *args)
        except Exception as e:  # a broken listener must never kill a worker
            self._log(f"fx_accounts emit {name}: {e}")

    def _job(self, fn):
        with self._lock:
            self._jobs += 1
            first = self._jobs == 1
        if first:
            self._emit("busy", True)

        def run():
            try:
                fn()
            except Exception as e:
                self._log(f"fx_accounts job failed: {e}")
            finally:
                with self._lock:
                    self._jobs -= 1
                    last = self._jobs == 0
                if last:
                    self._emit("busy", False)

        threading.Thread(target=run, daemon=True).start()

    @property
    def busy(self) -> bool:
        return self._jobs > 0

    def _call(self, block):
        """Runs block(core) via the runner; emits "unreachable" and returns None when no core answers."""
        r = self._runner(block)
        if r is None:
            self._emit("unreachable")
        return r

    def _publish(self, al):
        accs, thr = al
        self.accounts, self.threshold = accs, thr
        self._emit("accounts", accs, thr)
        sm = summarize(accs)
        if sm != self.summary:
            self.summary = sm
        self._emit("summary", sm)
        core.Fx.cached_accounts = accs

    # ------------------------------------------------------------ account list
    def refresh(self):
        """Reloads the list (and the summary)."""
        def work():
            al = self._call(lambda c: c.account_list())
            if al is not None:
                self._publish(al)
        self._job(work)

    def call_async(self, tag: str, block):
        """Runs block(core) on a worker; emits "result"(tag, value) when it returns (not on unreachable,
        which emits "unreachable"). Used by the backup UI (stage 7)."""
        def work():
            r = self._call(block)
            if r is not None:
                self._emit("result", tag, r)
        self._job(work)

    def _op(self, name, call, then_refresh=True):
        def work():
            r = self._call(call)
            if r is None:
                return
            self._emit("op", name, r)
            if then_refresh:
                al = self._call(lambda c: c.account_list())
                if al is not None:
                    self._publish(al)
        self._job(work)

    def move(self, account_id: str, delta: int):
        """Moves one account up (delta=-1) or down (+1) in the rotation order."""
        accs = self.accounts or []
        ids = [a.id for a in accs]
        if account_id not in ids:
            return
        i = ids.index(account_id)
        j = i + delta
        if j < 0 or j >= len(ids):
            return
        ids[i], ids[j] = ids[j], ids[i]
        self._op("order", lambda c: c.set_account_order(ids))

    def set_enabled(self, account_id: str, enabled: bool):
        self._op("enabled", lambda c: c.set_account_enabled(account_id, enabled))

    def refresh_account(self, account_id: str):
        self._op("refresh", lambda c: c.refresh_account(account_id))

    def activate(self, account_id: str):
        """"Use it now". Only the running VPN session has something to switch; otherwise the core answers an
        error that the UI shows from FxOp.error."""
        self._op("activate", lambda c: c.activate_account(account_id))

    def remove(self, account_id: str):
        """The UI confirms before calling this."""
        self._op("remove", lambda c: core.FxOp(bool(c.remove_account(account_id))))

    def set_threshold(self, percent: float):
        percent = max(1.0, min(100.0, float(percent)))
        self._op("threshold", lambda c: c.set_switch_threshold(percent))

    # ------------------------------------------------------------ sign-in
    def start_sign_in(self, email: str, password: str):
        email = (email or "").strip()
        if not email or not password:
            self._emit("sign_in", core.FxSignIn("", "failed", "", "", "need_password", ""), "new")
            return
        self._cancel.clear()
        self._sign_in_job("new", lambda c: c.sign_in_start(email, password))

    def sign_in_again(self, account_id: str):
        self._cancel.clear()
        self._sign_in_job("again", lambda c: c.sign_in_again(account_id))

    def answer(self, value: str):
        """Answers a need_* step (verification code, captcha text, ...)."""
        sid = self._sid
        if not sid:
            return
        self._sign_in_job("new", lambda c: c.sign_in_answer(sid, (value or "").strip()), sid=sid, prev=self._last)

    def cancel_sign_in(self):
        self._cancel.set()
        sid, self._sid = self._sid, ""
        if sid:
            self._job(lambda: self._runner(lambda c: c.sign_in_cancel(sid)))

    def _sign_in_job(self, mode, first, sid="", prev=None):
        def work():
            def block(c):
                st = first(c)
                t0 = time.time()
                # Keep asking while the core is busy with this step; stop at a step that needs the person.
                while st is not None and st.step == "working" and not self._cancel.is_set():
                    self._sid = st.id or sid or self._sid
                    if time.time() - t0 > self._timeout:
                        return core.FxSignIn(self._sid, "failed", "", "timeout", "timeout", "")
                    time.sleep(self._poll)
                    st = c.sign_in_get(self._sid)
                # The core may still report the step that was just answered (same step, same picture); showing it
                # again would make the person type the captcha twice, so wait until it moves on (like Android).
                tries = 0
                while (prev is not None and st is not None and st.id == prev.id and st.step == prev.step
                       and st.captcha == prev.captcha and not st.error and not st.finished
                       and tries < self._same_tries and not self._cancel.is_set()):
                    time.sleep(self._poll)
                    n = c.sign_in_get(self._sid or st.id)
                    if n is None:
                        break
                    st = n
                    tries += 1
                return st
            st = self._call(block)
            if st is None:
                return
            if self._cancel.is_set() and not st.finished:
                return
            self._sid = "" if st.finished else (st.id or self._sid)
            self._last = None if st.finished else st
            self._emit("sign_in", st, mode)
            if st.step == "done":
                al = self._call(lambda c: c.account_list())
                if al is not None:
                    self._publish(al)
        self._job(work)
