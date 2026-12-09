# HANDOFF — پورت Firefox VPN به ویندوز

## Stage 1 — وضعیت: کامل (بیلد واقعی Go تست‌نشده)

### فایل‌های اضافه/تغییر کرده
- **جدید** `fxcore/main.go`, `fxcore/extra-roots.pem` — کپی بایت‌به‌بایت از ریپوی اندروید (`fxcore/`). `fxcore/README.md` توضیح ویندوزی.
- `.github/workflows/main.yml` و `.github/workflows/build.yml` — هر دو یکسان patch شدند (هر دو با همان trigger اجرا می‌شوند؛ `build.yml` قدیمی‌تر است: `APP_VERSION=1.0.0` و بدون `--uac-admin`. بهتر است صاحب پروژه یکی را حذف کند).
  - job جدید `fxcore` (ubuntu، cross-compile): چک‌اوت `armanlife/arman-vpn-client` روی commit `984fcea2a2380bb9f591a52d60accb70f5726a7d`، `go-version-file: fx-src/core/go.mod`، کپی `main.go`+`extra-roots.pem` به `fx-src/core/cmd/fxcore/`، بیلد با `GOOS=windows GOARCH=amd64 CGO_ENABLED=0 go build -trimpath -ldflags "-s -w -buildid= -X .../internal/version.Current=1.0.22"`. چک هدر `MZ`، تولید `fxcore.exe.sha256` و `fxcore.ref`، آپلود artifact با نام `fxcore-windows-amd64` (پوشه‌ی `fxcore-dist/`).
  - job `build` حالا `needs: fxcore` دارد و artifact را در `fxcore-dist/` دانلود می‌کند، قبل از `python tools/prepare_core.py`.
  - ورودی‌های `fxcore_repo` / `fxcore_ref` به workflow_dispatch اضافه شد؛ env: `FXCORE_REPO`, `FXCORE_REF`, `FXCORE_VERSION`.
- `tools/prepare_core.py` — تابع‌های جدید `sha256_of()` و `place_fxcore()`: `fxcore.exe` را از `$FXCORE_EXE` (پیش‌فرض `fxcore-dist/fxcore.exe`) به `core/` کپی می‌کند؛ هدر MZ و sha256 (در صورت وجود `fxcore.exe.sha256`) را چک می‌کند؛ `core/versions.txt` حالا `fxcore=<repo@ref>` و `fxcore_sha256=` هم دارد. اگر فایل نباشد خطا می‌دهد مگر `FXCORE_OPTIONAL=1`.
- `core.py` — فقط: `CORE_PROCS` شامل `"fxcore.exe"` شد. چون `kill_leftovers(names=CORE_PROCS)` پیش‌فرضش همین است، leftover هم کشته می‌شود.
- `installer.iss` — خط `taskkill /F /IM fxcore.exe` در `[UninstallRun]`. بقیه لازم نبود: نصب‌کننده `dist\8VPN\*` را کپی می‌کند و workflow پوشه‌ی `core/` را به `dist/8VPN/core` می‌برد؛ نسخه‌ی Portable با `--add-data "core;core"`؛ پس `core/fxcore.exe` خودکار در هر سه خروجی هست. فایل spec وجود ندارد (PyInstaller با CLI).

### نام‌هایی که مرحله‌ی بعد می‌تواند استفاده کند
- مسیر نهایی: `core/fxcore.exe` (در core.py هنوز ثابت `FXCORE_EXE` نیست؛ مثل `AETHER_EXE = os.path.join(CORE_DIR, ...)` در مرحله‌ی ۲ بساز).
- پروتکل fxcore (همان اندروید): `fxcore.exe -data-dir <dir> -listen 127.0.0.1:1819 -country fastest -transport h2 [-ip-version auto] [-upstream host:port] [-off] [-verbose]`؛ روی stdout خط `FXCORE_READY <host:port>`؛ API خصوصی با هدر `X-Local-Token` از `<data-dir>/local-api.token`؛ توقف با بسته شدن stdin یا Ctrl+C؛ لاگ روی stderr.

### تصمیم‌ها / مشکوک‌ها / تست‌نشده
- **بیلد Go تست‌نشده**: Go و اینترنت در محیط من نبود. `main.go` فقط `syscall.SIGTERM` و `os.Interrupt` دارد که روی ویندوز تعریف‌اند؛ `useAndroidRoots` روی ویندوز اول `return` می‌کند. ولی بسته‌های `internal/config|logx|service` در commit بالادست را نخواندم؛ اگر آنجا کد Linux-only باشد، job `fxcore` در اولین اجرا خطا می‌دهد.
- **خطر مهم برای مرحله‌ی ۲/۳**: `main.go` ‏`cfg.SystemProxy.Mode = config.SystemProxyClear` می‌گذارد. روی ویندوز هسته‌ی بالادست ممکن است واقعاً رجیستری WinINET را پاک کند (روی اندروید بی‌اثر بود) و با system-proxy خودِ برنامه تداخل کند. باید در مرحله‌ی ۲ بررسی شود؛ در صورت نیاز یک guard `runtime.GOOS` در `main.go` (و همزمان در اندروید) بگذارید.
- fxcore.exe برنامه‌ی کنسولی است؛ هنگام spawn از پایتون باید `CREATE_NO_WINDOW` و pipe برای stdin/stdout/stderr استفاده شود (stdin نباید بسته شود وگرنه fxcore خودش را می‌بندد).
- `HELPER_PROCS` (خط بعد از `CORE_PROCS`) را عمداً تغییر ندادم (طبق دستور فقط دو تغییر در core.py). مرحله‌ی ۲ تصمیم بگیرد fxcore در `kill_leftovers(..., HELPER_PROCS)` (حدود خط ۱۴۵۸) هم باشد یا نه.
- `tools/smoke_test.py` اجرا نشد (PyQt6 در محیط نیست). `py_compile` روی `core.py` و `prepare_core.py` OK؛ هر دو workflow با PyYAML پارس شدند؛ `place_fxcore` با exe جعلی (OK، hash اشتباه، فایل ناموجود، OPTIONAL) تست شد.

### گزارش نسخه‌ی Aether (تغییر ندادم)
اندروید `clubapp8/8Aether@main` را از سورس می‌سازد (فورک)، ویندوز release رسمی `CluvexStudio/Aether v2.4.8` را دانلود می‌کند. پیشنهاد: مبنا را یکی کنید فقط اگر مسیر فایرفاکس به قابلیتی در فورک نیاز دارد (مثلاً `exit_port` یا SOCKS5 محلی برای `-upstream`). من تفاوت‌ها را نتوانستم بررسی کنم (بدون شبکه)؛ در مرحله‌ی ۲ هنگام اتصال fxcore→Aether اگر رفتار فرق کرد، `aether_ref`/دانلود فورک را عوض کنید.

### کار باقی‌مانده
مرحله‌ی ۲: منطق fxcore در `core.py` (ثابت‌ها، اجرا/توقف، API محلی، system-proxy `socks=`، حالت proxy-only)، سپس UI/i18n/بکاپ در مراحل بعد.

---

## Stage 2 (بخش اول) — ادامه و تکمیل در بخش «Stage 2 — بخش دوم» پایین همین فایل

### انجام‌شده (همه در `core.py` + یک تست جدید)
- **Routes:** `firefox` (family `firefox`, no_warp) و `aether_firefox` (family `aether`). `Route` ویژگی `uses_firefox` (0/1) و property هم‌نام اندروید `usesFirefox` دارد. `uses_firefox(s)` تابع کمکی است.
- **DEFAULTS:** `fx_mode` (auto/fast/pick)، `fx_country`، `fx_transport` (h2/h3)، `fx_ip_version` (auto/ipv4/ipv6)، `fx_fallback` (True)، `fx_ping_fails` (5)، `fx_alert_percent` (90؛ 0 = هشدار خاموش).
- **SCHEMA = 6.** migration هیچ چیزی را reset نمی‌کند (کلیدهای گمشده از DEFAULTS پر می‌شوند)؛ `_sanitize` مقادیر نامعتبر `fx_*` را اصلاح می‌کند. توجه: اگر `fx_mode == "pick"` و `fx_country` دو حرفی نباشد، به `auto` برمی‌گردد → UI باید `S.set(fx_mode="pick", fx_country="DE")` را **با هم** بزند.
- `Settings.ping_limit()` برای مسیرهای فایرفاکس از `fx_ping_fails` استفاده می‌کند.
- ثابت‌ها: `FXCORE_EXE`, `FX_DATA_DIR` (`%APPDATA%\8VPN\firefox`), `AETHER_FX_PORT = 1823`.
- `exit_port(s)` برای هر دو مسیر فایرفاکس = `s.socks_port` (SOCKS5 خودِ fxcore). `inner_ports(s)` → `{1823}` برای `aether_firefox` و برای `firefox` وقتی `fx_fallback` روشن است (معادل خط ۲۲۰ `TunnelService.kt`)؛ در `ports` اتصال هنوز اضافه نشده (مرحله‌ی ۳).
- `fx_country_arg(s)`: `""` / `"fastest"` / کد دو حرفی.
- **کلاس‌ها:** `FxResp`, `FxOp`, `FxLocation`, `FxAccountInfo` (`needs_sign_in`, `quota_text()`), `FxSignIn` (`finished`, `waits_for_person`), `fx_quota_text()`, و **`FirefoxCore`**:
  - `FirefoxCore(data_dir=FX_DATA_DIR, exe=FXCORE_EXE, log=print)`
  - `build_args(s, off=False, upstream=None) -> list`
  - `start(s, off=False, upstream=None)` — توکن قدیمی را پاک می‌کند، stdin=PIPE را **باز** نگه می‌دارد، `CREATE_NO_WINDOW`، stderr→stdout، ترد خواندن لاگ، `FXCORE_READY` → `addr` و `token`.
  - `await_api(timeout=20.0) -> bool`، ویژگی‌های `alive`, `api_ready`, `addr`, `token`
  - `stop(grace=1.5)` — بستن stdin ← `terminate()` ← `kill()`
  - `call(method, path, body=None, timeout=15.0, limit=4_000_000) -> FxResp | None` (prefix خودکار `/api`، هدر `X-Local-Token`)
  - `status()`, `locations()`, `ping_locations()`, `account_list() -> (list[FxAccountInfo], threshold) | None`, `accounts()`, `sign_in_start(email, password)`, `sign_in_get(id)`, `sign_in_answer(id, value)`, `sign_in_cancel(id)`, `remove_account(id)`
- **تست:** `tools/test_fxcore.py` (mock HTTP server + fxcore جعلی). اجرا شد: `ALL OK` روی Linux. `py_compile core.py` هم OK.

### باقی‌مانده‌ی مرحله‌ی ۲ (انجام نشده — حلقه‌ی بعدی همین را کامل کند)
1. متدهای مدیریت حساب روی `FirefoxCore` (معادل `FirefoxCore.kt`): `set_account_order(ids)` (`POST /accounts/order`), `set_account_enabled(id, enabled)` (`POST /accounts/{id}/enabled`), `refresh_account(id)` (`/accounts/{id}/refresh`, timeout 70), `activate_account(id)` (`/accounts/{id}/activate`, timeout 30), `set_switch_threshold(percent)` (GET `/settings` ← تغییر `config.accounts.switch_threshold_percent` ← PUT `/settings`), `sign_in_again(account_id)` (`POST /signin` با `account_id`؛ کد 409 → `FxSignIn(step="failed", error_code="need_password")`). از `_fx_op()` که آماده است استفاده کن.
2. بکاپ: `backup_export() -> bytes|None` (`GET /backup`, limit 20MB), `backup_inspect(zip)`, `backup_import(zip)` (بدنه `{"data": base64}`) + کلاس‌های `FxBackupPeek/FxBackupDone`.
3. (طبق تصمیم قطعی، ورود با مرورگر `/signin/browser*` پیاده **نمی‌شود**.)
4. شیء پردازش‌گر سراسری معادل `object Fx` (`Fx.session`, `with_api()` با management core و `-off`، `release_management()`, `account_count()`) + `FxLocationCache` (ذخیره‌ی آخرین لیست مکان‌ها، مثلاً `FX_DATA_DIR/../fx_locations.json`).
5. تصمیم درباره‌ی `HELPER_PROCS` (آیا `fxcore.exe` اضافه شود؟ پیشنهاد: بله، چون `kill_leftovers(..., HELPER_PROCS)` در `_bring_up` باید fxcore قدیمی را هم بکشد) و گسترش تست mock برای این endpointها.
6. خطر ثبت‌شده در مرحله‌ی ۱ هنوز بررسی نشده: `SystemProxyClear` در `main.go` روی ویندوز.

### تست‌نشده / مشکوک
- با `fxcore.exe` واقعی اجرا نشد (فقط fake script روی Linux). تست `test_fxcore.py` برای اجرا روی ویندوز باید fake را `.bat`/exe بسازد (الان shebang دارد).
- PyQt6 در محیط نبود؛ تست با stub از `PyQt6.QtCore` اجرا می‌شود. `tools/smoke_test.py` اجرا نشد.
- UI، i18n، جریان اتصال (`_bring_up`/`_launch_core`)، system-proxy `socks=` عمداً دست‌نخورده‌اند (مراحل بعد).

---

## Stage 2 — بخش دوم — وضعیت: کامل

همه‌ی موارد «باقی‌مانده‌ی مرحله‌ی ۲» انجام شد. فقط `core.py` و `tools/test_fxcore.py` تغییر کردند (UI/i18n/جریان اتصال دست‌نخورده).

### اضافه‌شده در `core.py`
- **متدهای `FirefoxCore`** (همه `FxOp` برمی‌گردانند مگر ذکر شود؛ `FxOp.ok`, `.error`, `bool(op)`):
  - `set_account_order(ids) -> FxOp` — `POST /accounts/order {"ids": [...]}`
  - `set_account_enabled(aid, enabled) -> FxOp` — `POST /accounts/{id}/enabled`
  - `refresh_account(aid) -> FxOp` — `POST /accounts/{id}/refresh` (timeout 70)
  - `activate_account(aid) -> FxOp` — `POST /accounts/{id}/activate` (timeout 30؛ وقتی session نیست هسته 409 می‌دهد)
  - `set_switch_threshold(percent) -> FxOp` — GET `/settings` ← تغییر `config.accounts.switch_threshold_percent` ← PUT `/settings`
  - `sign_in_again(account_id) -> FxSignIn | None` — کد 409 ⇒ `FxSignIn(step="failed", error_code="need_password")`
  - `backup_export() -> bytes | None` (limit 20MB)، `backup_inspect(zip_bytes) -> FxBackupPeek`، `backup_import(zip_bytes) -> FxBackupDone` (بدنه `{"data": base64}`)
  - `remove_account` حالا id را URL‑quote می‌کند (همه‌ی مسیرهای `/accounts/{id}` همین‌طور).
- **کلاس‌های جدید:** `FxBackupAccount(email, has_password, exists)`, `FxBackupPeek(ok, accounts, error)`, `FxBackupDone(ok, added, updated, error)`.
- **شیء سراسری `Fx`** (نمونه‌ی `_FxManager`؛ معادل `object Fx`):
  - `Fx.session` (کنترلر مرحله‌ی ۳ باید هنگام اجرای هسته‌ی خودش `Fx.session = core` و در پایان `None` کند)
  - `Fx.cached_accounts` (list یا None؛ UI پر می‌کند)
  - `Fx.session_running`, `Fx.peek()`, `Fx.account_count()`, `Fx.has_account` (property؛ شمارش پوشه‌های `FX_DATA_DIR/accounts/*`)
  - `Fx.live_upstream()` — اگر کنترلر `connected` است و مسیر فایرفاکسی نیست ⇒ `"127.0.0.1:<exit_port>"` وگرنه None
  - `Fx.with_api(block, s=None, log=print)` — **blocking؛ فقط از worker thread صدا زده شود.** اگر session زنده باشد از همان؛ وگرنه هسته‌ی management با `off=True` و upstream مناسب (در صورت تغییر upstream، هسته‌ی قبلی بسته و دوباره ساخته می‌شود). نتیجه‌ی `block` یا None.
  - `Fx.release_management()`, `Fx.data_dir()`
- **`FxLocationCache.load(path=None) -> list[FxLocation]` / `.save(locs, path=None)`** — فایل `FX_LOCATIONS_FILE = %APPDATA%\8VPN\fx_locations.json` (عمداً بیرون از `firefox/` چون پوشه‌ی داده مال هسته است).
- `HELPER_PROCS` حالا `fxcore.exe` را هم دارد ⇒ `_restart_core` هسته‌ی فایرفاکس قدیمی را هم می‌کشد (و هسته‌ی management اگر باشد؛ `with_api` خودش دوباره می‌سازد).

### تست
- `python tools/test_fxcore.py` ⇒ `ALL OK` (mock HTTP + fxcore جعلی؛ حالا همه‌ی endpointهای جدید، `Fx`، `FxLocationCache`). روی ویندوز برای fake از `.bat` استفاده می‌شود (**روی ویندوز اجرا نشده**).
- `python tools/smoke_test.py` با PyQt6 واقعی (offscreen، Linux) ⇒ OK. `py_compile` OK.

### بررسی خطر مرحله‌ی ۱ (`SystemProxyClear`) — حل شد، بدون تغییر در main.go
سورس بالادست (commit `984fcea…`) را خواندم: کدِ WinINET (`wininet`/`ProxyEnable`) فقط در پکیج `internal/desktop/sysproxy_windows.go` (برنامه‌ی tray) است و `fxcore/main.go` فقط `config`, `logx`, `service` را import می‌کند. پس `SystemProxy.Mode = clear` روی ویندوز هیچ رجیستری‌ای را دست نمی‌زند و با system-proxy خودِ برنامه تداخل ندارد. همچنین فایل‌های دارای build tag در `service/config/logx` همگی جفت ویندوزی دارند (`listen_other` = `!windows`، `open_windows`). `go build` واقعی همچنان اجرا نشد (Go در محیط نبود).

### نکات برای مرحله‌ی ۳
- `FirefoxCore.start(s, off=False, upstream=None)`: با `upstream` ترنسپورت اجباراً `h2` می‌شود (مثل هسته). مسیر `aether_firefox`: Aether روی `AETHER_FX_PORT` (1823) و fxcore با `upstream="127.0.0.1:1823"`.
- هسته‌ی management با `-off` هنوز `-listen socks_bind:socks_port` می‌گیرد؛ طبق اندروید با `-off` پروکسی باز نمی‌شود، ولی روی ویندوز با هسته‌ی واقعی تست نشده — اگر تداخل پورت دیدید، برای management یک پورت آزاد بدهید.
- حالت Proxy-only: system-proxy باید `socks=127.0.0.1:PORT` شود (مرحله‌ی ۳)؛ `!usesFirefox` برای HTTP محلی Aether.
- قالب فایل بکاپ رمزنگاری‌شده (PBKDF2 + AES‑256‑GCM در `FirefoxBrowser.kt`) هنوز پیاده نشده؛ endpointهای هسته فقط zip خام می‌دهند/می‌گیرند. لایه‌ی رمزنگاری فایل مال مرحله‌ی بکاپ/UI است.

### تست‌نشده
- اجرای واقعی با `fxcore.exe` ویندوزی، بیلد Go، و هر چیزی روی ویندوز.


---

## Stage 3 — بخش اول — وضعیت: ناتمام (فقط بخش کوچکی انجام شد)

### انجام‌شده
- `core.py`: ثابت `FX_FATAL_FAILURES` و تابع **`fx_wait_connected(fx, port, stop, log=print, timeout=150, poll=0.5) -> bool`** (blocking؛ از worker thread). معادل حلقه‌ی انتظار `startFirefox` اندروید: `True` = وصل شد؛ `False` = شکست/timeout/توقف (قابل retry یا fallback)؛ و برای خطاهای غیرقابل‌تکرار `Fatal(<کلید i18n>)` می‌دهد.
- کلیدهای i18n (EN+FA، در `i18n.py` بعد از `port_busy`): `fx_err_no_account`, `fx_err_no_usable`, `fx_err_sign_in`, `fx_err_quota`, `fx_err_not_entitled`, `fx_err_region`, `fx_err_location`. (مرحله‌ی ۶ ترجمه/بازبینی کند.) متن `fx_err_no_usable` بدون آرگومان است؛ پیام هسته در لاگ ثبت می‌شود.
- تست: `tools/test_fx_wait.py` ⇒ `ALL OK`؛ `tools/test_fxcore.py` هم همچنان OK؛ `py_compile` OK.

### انجام‌نشده (مرحله‌ی ۳ باید ادامه یابد)
1. اتصال `fx_wait_connected` به `_bring_up`/`_launch_core` (اجرای `FirefoxCore.start`، `Fx.session = core`، `Fx.release_management()` و کشتن leftovers قبل از شروع، چک `Fx.has_account` قبل از شروع).
2. مسیر `aether_firefox` (Aether روی 1823 سپس fxcore با `upstream`) و fallback وقتی `fx_fallback` روشن است؛ اضافه کردن `inner_ports(s)` به `ports` در `_bring_up`.
3. مانیتور (`fx_ping_fails` اعمال شده در `ping_limit`؛ ولی دور h3/h2 مخصوص Aether در مسیرهای فایرفاکس هنوز غیرفعال نشده)، `remoteDns`، بررسی قاعده‌ی TUN برای `fxcore.exe`، تصمیم `_after_tun`، system-proxy `socks=127.0.0.1:PORT` و بازگردانی آن، `gateway.py`، لاگ.

### تست‌نشده
- همه‌چیز با fake؛ هیچ تستی با `fxcore.exe` واقعی یا روی ویندوز انجام نشد.

## Stage 3 — بخش دوم (کوچک) — وضعیت: ناتمام (مسیر ساده‌ی `firefox` وصل شد)

### انجام‌شده (در `core.py`)
- `_bring_up`: برای مسیرهای فایرفاکس `FXCORE_EXE` چک می‌شود (`Fatal("core_missing")`)؛ `AETHER_EXE` فقط برای غیرفایرفاکس و `aether_firefox` لازم است؛ بدون حساب → `Fatal("fx_err_no_account")` (`Fx.has_account`). `ports` شامل `inner_ports(s)` شد و قبل از آزادسازی پورت‌ها `Fx.release_management()` صدا زده می‌شود.
- `_launch_core`: برای `r.name == "firefox"` به **`Controller._launch_firefox(s)`** می‌رود (`FirefoxCore.start` ← `self._fx` و `Fx.session` ← `fx_wait_connected`). `Fatal(fx_err_*)` بدون retry به UI می‌رسد.
- `Controller._fx` (FirefoxCore این نشست) و **`_stop_fx()`** (stop + `Fx.session=None`)؛ `_teardown` آن را می‌بندد؛ `_core_dead` برای `firefox` از `self._fx.alive` استفاده می‌کند.
- تست: fake (stub PyQt6 در محیط بدون PyQt6) برای `_launch_firefox` + `_teardown` ⇒ OK؛ `py_compile` OK. `tools/test_fx_wait.py` و `test_fxcore.py` در این چت اجرا نشدند چون PyQt6 نصب نبود (قبلاً OK بودند). تست‌نشده با `fxcore.exe` واقعی.

### انجام‌نشده (ادامه‌ی مرحله‌ی ۳)
1. مسیر `aether_firefox` (Aether روی 1823 + fxcore با `upstream`، h3→h2) و **fallback** با `fx_fallback` (در `_launch_core`؛ `_launch_firefox` فعلاً fallback ندارد و `False` برمی‌گرداند).
2. `_bring_up` برای `aether_firefox` هنوز مثل Aether عادی `_launch_core` را می‌رود؛ باید شاخه‌ی جدا داشته باشد. `_restart_core`/`_after_tun` برای فایرفاکس تصمیم نگرفته شد.
3. مانیتور: غیرفعال کردن دور h3/h2 مخصوص Aether در مسیرهای فایرفاکس؛ `remoteDns`؛ بررسی قاعده‌ی TUN برای `fxcore.exe`؛ system-proxy با `socks=127.0.0.1:PORT` (در `_bring_up` هنوز `http_port` ست می‌شود — برای فایرفاکس باید عوض شود)؛ `gateway.py` و `!usesFirefox`؛ لاگ.

## Stage 3 — بخش سوم — وضعیت: ناتمام (فقط `aether_firefox` + fallback + remoteDns مانده)

### انجام‌شده (در `core.py`)
- **`http_on(s)`**: برای مسیرهای فایرفاکس همیشه `False` (معادل `!usesFirefox` اندروید). چون `share_entries` و `aether_args` از `http_on` استفاده می‌کنند، HTTP محلی Aether برای فایرفاکس خودبه‌خود غیرفعال شد.
- **System-proxy:** در `_bring_up` (Proxy-only + `system_proxy`) برای فایرفاکس مقدار `socks=<local>:<socks_port>` ست می‌شود. بازگردانی همان مسیر قبلی است (`_teardown` ← `restore_system_proxy`)؛ یعنی هنگام قطع اتصال و `shutdown()` برمی‌گردد.
- **مانیتور:** دور h3/h2 مخصوص Aether در `_run` حالا `not r.uses_firefox` دارد (شامل `aether_firefox`). `fx_ping_fails` از قبل در `ping_limit` بود.
- **قاعده‌ی TUN (تأیید شد، تغییری لازم نبود):** `CORE_PROCS` شامل `fxcore.exe` است و قاعده‌ی `process_name` + `process_path_regex` (پوشه‌ی `CORE_DIR`) در کانفیگ sing-box (حدود خط 1118) `direct` می‌دهد. این فقط با خواندن کد تأیید شد؛ تست واقعی نشده.
- **تصمیم `_after_tun`:** برای `family == "firefox"` هم مثل Psiphon هسته بعد از بالا آمدن TUN دوباره راه‌اندازی می‌شود (`_restart_core` حالا `_stop_fx()` هم می‌زند). دلیل: ارتباط fxcore با Mozilla قبل از TUN باز شده و ممکن است مثل Psiphon توسط ویندوز به آداپتر کشیده شود و بی‌صدا بمیرد. این تصمیم محافظه‌کارانه است و روی ویندوز واقعی تأیید نشده؛ اگر دیده شد لازم نیست، `"firefox"` را از تاپل در `_after_tun` بردارید (هزینه‌اش یک اتصال اضافه به Mozilla است). برای `aether_firefox` (family=`aether`) فعلاً restart انجام نمی‌شود.
- **Share gateway:** تغییری لازم نبود؛ `_start_gateway` به `exit_port(s)` وصل می‌شود که برای فایرفاکس `socks_port` است.
- تست‌ها: fake برای `http_on`/`_after_tun`/`_launch_firefox`؛ `py_compile` OK. تست‌نشده روی ویندوز واقعی.

### انجام‌نشده (مرحله‌ی بعد باید ادامه دهد)
1. مسیر `aether_firefox`: Aether روی `AETHER_FX_PORT` (1823) با `aether_args` مخصوص، بعد fxcore با `core.start(s, upstream="127.0.0.1:1823")` (h2 خودکار در `build_args`). فعلاً `_launch_core` برای این مسیر هنوز مثل Aether عادی عمل می‌کند و `_launch_firefox` فقط `firefox` را پوشش می‌دهد. `_core_dead` هم باید برای آن هر دو پردازش (aether و fx) را چک کند.
2. **fallback:** وقتی `firefox` مستقیم وصل نشد (برگرداندن `False` از `fx_wait_connected`، نه `Fatal`) و `fx_fallback` روشن است، همان نشست را با مسیر Aether امتحان کن (`inner_ports` از قبل `1823` را در `ports` گذاشته).
3. `remoteDns` برای مسیرهای فایرفاکس در کانفیگ sing-box (DNS از راه پروکسی)؛ هنوز بررسی/پیاده نشده.
4. لاگ وضعیت/خطا برای شاخه‌های جدید (aether_firefox/fallback).

### روی ویندوز واقعی باید دستی تست شود
اتصال مستقیم و رسیدن به `running`؛ پیام هر `fx_err_*`؛ Proxy-only با `socks=` (مرورگر واقعاً از آن عبور کند، و بعد از قطع/بستن برنامه تنظیمات قبلی برگردد)؛ حالت VPN و restart بعد از TUN؛ نبود حلقه‌ی TUN برای `fxcore.exe`؛ gateway اشتراکی.

## Stage 3 — بخش چهارم — وضعیت: کامل (منطق؛ بدون UI) — روی ویندوز واقعی تست‌نشده

### انجام‌شده (همه در `core.py` + تست جدید `tools/test_fx_chain.py`)
- **`Controller._launch_core(s, fresh)`** حالا ۳ شاخه دارد:
  - `firefox`: اول مستقیم (`_launch_firefox`)؛ اگر `False` برگشت (نه `Fatal`) و `fx_fallback` روشن و `aether.exe` موجود بود، لاگ «Mozilla could not be reached directly: trying through Aether» ← `_stop_fx()` ← `self._fx_chained = True` ← `_launch_chained`. اگر زنجیره هم شکست خورد `_fx_chained=False` می‌شود (تلاش بعدی دوباره مستقیم؛ مثل `fxChained` اندروید). `_fx_chained` در شروع هر `_run` صفر می‌شود.
  - `aether_firefox`: مستقیم `_launch_chained`.
  - بقیه: `_launch_aether` (همان بدنه‌ی قبلی `_launch_core`).
- **`_launch_chained(s, fresh)`**: تنظیمات داخلی `Eff(s).over(route="aether", socks_port=AETHER_FX_PORT, socks_share=False, http_enabled=False, http_share=False, system_proxy=False)` ← `_launch_aether(inner)` (همان صبر `socks_ready`/`port_open`) ← لاگ «Aether is up, starting Firefox VPN behind it» ← `_launch_firefox(s, upstream="127.0.0.1:1823")`. (`build_args` ترنسپورت را h2 می‌کند.)
- **`_launch_aether(s, fresh)`**، **`_launch_firefox(s, upstream=None)`** (امضای جدید؛ به `self._aether` دست نمی‌زند).
- **`Fatal` (`fx_err_*`)** هرگز fallback/retry ندارد، چه در مسیر مستقیم و چه پشت Aether.
- **`_core_dead`**: برای `firefox` فقط fxcore؛ برای `aether_firefox` و `firefox` بعد از fallback **هر دو** (aether + fxcore)؛ بقیه فقط aether.
- **`_after_tun`**: `firefox` مستقیم ⇒ restart (تصمیم بخش قبل)؛ `firefox` در حالت chained و `aether_firefox` ⇒ **بدون restart** (fxcore فقط به loopback Aether وصل است، چیزی از قبل به آداپتر نکشیده می‌شود). `_restart_core` حالا `inner_ports(s)` را هم برای انتظار آزاد شدن پورت‌ها در نظر می‌گیرد.
- **remoteDns (`singbox_dns_server(s, dns)`، `FX_DOH_BY_IP`)**: برای هر دو مسیر فایرفاکس سرور DNS در sing-box از نوع `https` است (detour=`proxy`)، چون پروکسی Mozilla فقط پورت‌های ۸۰/۴۴۳/۸۰۸۰/۸۴۴۳ را وصل می‌کند و DNS-over-TCP روی ۵۳ کار نمی‌کند (همان منطق `SingBox.kt: dnsServer`). IPهای 1.1.1.1/1.0.0.1/8.8.8.8/8.8.4.4/9.9.9.9/149.112.112.112 همان‌طور می‌مانند، بقیه ⇒ 1.1.1.1. مسیرهای دیگر بدون تغییر (`tcp`).
- بررسی دوباره‌ی مواردی که قبلاً انجام شده بود (با تست): system-proxy `socks=127.0.0.1:PORT` و برگشت در `_teardown`؛ HTTP محلی Aether برای فایرفاکس خاموش؛ قاعده‌ی TUN `process_name` شامل `fxcore.exe`؛ دور h3/h2 فقط برای غیرفایرفاکس.
- لاگ: همه‌ی شاخه‌ها از `self._log` می‌نویسند (direct/fallback/chained/Fatal/عدم وجود aether.exe).

### کلیدهای i18n مرحله‌ی ۳ (برای مرحله‌ی ۶)
`fx_err_no_account`, `fx_err_no_usable`, `fx_err_sign_in`, `fx_err_quota`, `fx_err_not_entitled`, `fx_err_region`, `fx_err_location` (EN+FA موجود؛ بازبینی متن در مرحله‌ی ۶). کلید جدیدی در این بخش اضافه نشد. پیام‌های `core_missing`, `port_busy`, `connect_failed` همان قبلی‌اند.

### تست
- `python tools/test_fx_chain.py` ⇒ `ALL OK` + `BRINGUP OK` (fake cores: مستقیم، fallback، fallback خاموش، شکست Aether در زنجیره، Fatal در هر دو شاخه، `aether_firefox`، `_core_dead`، `_after_tun`، پورت‌ها در restart، DoH، `_bring_up` Proxy-only + بازگردانی).
- `test_fx_wait.py`, `test_fxcore.py`, `smoke_test.py` (PyQt6 واقعی، offscreen، Linux) و `py_compile` همه OK.

### باید روی ویندوز واقعی دستی تست شود (هیچ‌کدام تست نشده)
1. `firefox` مستقیم: رسیدن به `running`، و اینکه fallback واقعاً وقتی Mozilla بلاک است کار کند (پورت 1823، `-upstream`، h2).
2. `aether_firefox`: ترتیب شروع، بسته شدن هر دو پردازش در قطع اتصال، و `_core_dead` وقتی یکی می‌میرد.
3. هر پیام `fx_err_*` (حساب بدون حجم، sign-in لازم، ...).
4. Proxy-only: مرورگر واقعاً از `socks=` رد شود (WinINET فرمت `socks=` را برای همه‌ی برنامه‌ها رعایت نمی‌کند؛ بعضی برنامه‌ها فقط HTTP proxy می‌فهمند)، و برگشت تنظیمات بعد از قطع/بستن برنامه.
5. حالت VPN: restart fxcore بعد از TUN لازم بود یا نه (اگر نه، `"firefox"` را از تاپل در `_after_tun` بردارید)؛ نبود حلقه‌ی TUN برای `fxcore.exe`/`aether.exe`.
6. **DoH در sing-box**: اینکه نسخه‌ی sing-box همراه برنامه سرور DNS نوع `https` با IP و `detour` را می‌پذیرد، و اینکه resolve از راه پروکسی Mozilla واقعاً جواب می‌دهد (اگر Mozilla به `1.1.1.1:443` اجازه ندهد، DNS در VPN fail می‌شود).
7. Share gateway (`share_all`) روی مسیر فایرفاکس.

### مشکوک / نکات
- `Eff(Eff(...))` برای تنظیمات inner استفاده می‌شود (نیازی به کپی نیست)؛ `fx_*` از `s` اصلی می‌آید.
- `pollFxQuota` اندروید (خواندن حجم هر ۳۰ ثانیه) هنوز معادل ویندوزی ندارد؛ جزو UI/مرحله‌ی بعد (از `Fx.session.status()` و `account_list()`).
- اگر `aether.exe` نباشد، fallback بی‌صدا غیرفعال می‌شود (فقط لاگ)؛ برای `aether_firefox` همان `core_missing` است.

### کار باقی‌مانده برای مرحله‌ی ۴
UI (انتخاب مسیر، تنظیمات `fx_*`، ورود با ایمیل/رمز، نمایش حجم/حساب)، i18n بقیه، بکاپ رمزنگاری‌شده.


## Stage 4 — بخش اول (از ۵ بخش برنامه‌ریزی‌شده) — وضعیت: ناتمام (فقط لایه‌ی منطق انجام شد)

برنامه‌ی تقسیم مرحله‌ی ۴: ۱) سرویس/منطق بدون Qt ✅ ۲) ویجت‌ها و دیالوگ ورود (ایمیل/رمز، کد/کپچا، لینک `accounts.firefox.com`، راهنمای ایمیل موقت) ۳) لیست حساب‌ها (ردیف، بالا/پایین، فعال/غیرفعال، به‌روزرسانی، «همین حالا»، حذف با تأیید، درصد سوییچ) ۴) ویجت خلاصه‌ی حجم برای صفحه‌ی اصلی + tooltip tray + polling هر ۳۰ ثانیه ۵) تست offscreen با mock، smoke_test، i18n کامل، zip نهایی.

### انجام‌شده
- فایل جدید **`fx_accounts.py`** (بدون وابستگی به Qt؛ UI باید `emit` را به یک `pyqtSignal` وصل کند تا به thread اصلی برگردد):
  - **`FxAccountsService(emit, runner=None, log=print, poll=1.0, timeout=150.0)`**؛ `runner` پیش‌فرض `Fx.with_api` است (هسته‌ی نشست زنده، وگرنه هسته‌ی management بدون TUN). همه‌ی متدها فوراً برمی‌گردند و کار روی daemon thread است.
  - متدها: `refresh()`, `move(id, ±1)`, `set_enabled(id, bool)`, `refresh_account(id)`, `activate(id)`, `remove(id)` (تأیید با UI), `set_threshold(percent)` (clamp ۱..۱۰۰), `start_sign_in(email, pw)`, `sign_in_again(id)`, `answer(value)`, `cancel_sign_in()`؛ صفات `accounts`, `threshold`, `summary`, `busy`.
  - رویدادها: `busy(bool)`, `accounts(list[FxAccountInfo], threshold)`, `summary(FxSummary)`, `sign_in(FxSignIn|None, mode)` با mode=`new|again`, `op(name, FxOp)` با name یکی از `order|enabled|refresh|activate|remove|threshold`, `unreachable()`.
  - ورود: حلقه‌ی polling روی `working` تا رسیدن به `need_*`/`done`/`failed`؛ timeout ⇒ `FxSignIn(error_code="timeout")`؛ ایمیل/رمز خالی ⇒ `failed` با `error_code="need_password"` بدون تماس با هسته؛ بعد از `done` لیست حساب‌ها خودکار reload می‌شود. `Fx.cached_accounts` هر بار پر می‌شود.
  - **`FxSummary(email, quota, has_accounts, active)`** با `.tooltip()` و تابع **`summarize(accounts)`** (حساب فعال، وگرنه اولین حساب فعال‌نشده‌ی قابل‌استفاده) ← برای خانه/tray (معادل `fxQuota/fxLeft`).
- **تصمیم هسته‌ی غیرفعال:** اگر VPN وصل نیست، `Fx.with_api` هسته‌ی management با `-off` (بدون TUN) بالا می‌آورد؛ اگر بالا نیامد رویداد `unreachable` می‌آید و UI باید `fx_acc_err_unreachable` نشان دهد.
- کلیدهای i18n جدید (EN+FA): `fx_acc_err_unreachable`, `fx_acc_err_generic`, `fx_acc_need_password`, `fx_acc_timeout`. (برای بقیه‌ی متن‌های UI در بخش‌های بعد کلید اضافه شود؛ ترجمه‌ی نهایی مرحله‌ی ۶.)
- تست: `python tools/test_fx_accounts.py` ⇒ `ALL OK` (fake core: لیست، جابه‌جایی، enable، threshold، خطای op، ورود working→need_code→done، لغو، timeout، بدون هسته، کلیدهای i18n). در این محیط PyQt6 نصب نبود؛ تست از stub سبک استفاده می‌کند. `py_compile` OK.

### تست‌نشده
- هیچ UI ساخته نشد؛ `smoke_test.py` و تست‌های قبلی در این چت اجرا نشدند (PyQt6 نبود). با `fxcore.exe` واقعی و ویندوز واقعی تست نشده. کدهای `error_code` واقعی هسته (غیر از `need_password`/`timeout`) هنوز به کلید i18n نگاشت نشده‌اند.

### کار باقی‌مانده (بخش‌های ۲ تا ۵ بالا)

## Stage 4 — بخش دوم (از ۵) — وضعیت: ناتمام (دیالوگ ورود انجام شد؛ بخش‌های ۳ تا ۵ مانده)

### انجام‌شده
- فایل جدید **`fx_signin_ui.py`** (فقط به `ui_kit` و `fx_accounts` وابسته است؛ `main.py` را import نمی‌کند):
  - **`FxBridge(QObject)`**: پل thread. `bridge.service(runner=None, **kw)` یک `FxAccountsService` می‌سازد که `emit`ش به سیگنال‌های Qt می‌رود (queued، امن از thread کارگر). سیگنال‌ها: `busy(bool)`, `accounts(object,float)`, `summary(object)`, `sign_in(object,str)`, `op(str,object)`, `unreachable()` — همان رویدادهای سرویس. **صفحه‌ی حساب‌ها (بخش ۳) باید یک `FxBridge` و یک سرویس مشترک بسازد و به `FxSignInSheet` بدهد.**
  - **`FxSignInSheet(parent, service, bridge, again=None)`** (از `Sheet`): `again=(account_id, email)` برای ورود دوباره. فرم ایمیل/رمز + لینک `accounts.firefox.com` و boomlify.com (با `QDesktopServices`) + یادداشت ایمیل موقت. مراحل `need_email_code/need_totp/need_unblock_code/need_captcha` (ورودی + عکس کپچا از `data:image`)، `need_email_link` (فقط راهنما؛ خودش ادامه می‌دهد)، مرحله‌ی ناشناخته‌ی `need_*` با `message` خود هسته. `done` ⇒ `accept()`؛ `failed` ⇒ در حالت جدید برگشت به فرم با متن خطا، در حالت `again` پیام خطا و بستن با دکمه؛ بستن/لغو ⇒ `service.cancel_sign_in()`.
  - **`error_text(st)`**: `need_password`/`timeout` ⇒ کلید i18n، وگرنه `st.error` یا `st.message` یا `fx_acc_err_generic`.
  - ثابت‌ها: `ACCOUNTS_URL`, `TEMP_MAIL_URL`, `STEP_KEYS`, `CODE_STEPS`.
- کلیدهای i18n جدید (EN+FA، متن از strings.xml اندروید): `fx_signin`, `fx_signin_again`, `fx_email`, `fx_password`, `fx_password_note`, `fx_create_account`, `fx_temp_mail`, `fx_temp_mail_note`, `fx_step_working`, `fx_step_email_code`, `fx_step_totp`, `fx_step_unblock`, `fx_step_captcha`, `fx_step_link`, `fx_step_link_hint`.
- تست: `QT_QPA_PLATFORM=offscreen python tools/test_fx_signin_ui.py` ⇒ `ALL OK` (fake core، en+fa: فیلد خالی، کد ایمیل→کپچا→done، خطای هسته، لغو، ورود دوباره/لینک، وجود کلیدهای i18n). تست‌های قبلی و `smoke_test.py` هم با PyQt6 واقعی (offscreen) اجرا شدند.

### تست‌نشده / مشکوک
- روی ویندوز واقعی و با `fxcore.exe` واقعی تست نشده. شکل واقعی `captcha` (data URI تصویر) فقط با تصویر ساختگی تست شده.
- اندروید وقتی هسته بعد از ارسال جواب هنوز همان مرحله را برمی‌گرداند صبر می‌کند تا مرحله تغییر کند (برای اینکه کپچا دوبار تایپ نشود). اینجا فعلاً این منطق نیست؛ اگر دیده شد، باید در `FxAccountsService.answer` (poll تا تغییر step/captcha) اضافه شود.
- ظاهر (اسکرین‌شات offscreen) از نظر بصری بررسی نشد.
- کدهای واقعی `error_code` هسته هنوز به کلید i18n نگاشت نشده‌اند (نمایش `st.error` انگلیسی هسته).

### کار باقی‌مانده (بخش‌های ۳ تا ۵)
۳) لیست حساب‌ها (ردیف: ایمیل، حجم، بالا/پایین، فعال/غیرفعال، به‌روزرسانی، «همین حالا»، حذف با `ConfirmSheet`، اسلایدر/درصد سوییچ، دکمه‌ی «افزودن» که `FxSignInSheet` را باز می‌کند، دکمه‌ی «ورود دوباره» برای `needs_sign_in`) ۴) ویجت خلاصه‌ی حجم برای خانه + tooltip tray + polling هر ۳۰ ثانیه از `summary` ۵) تست offscreen صفحه‌ی کامل، smoke_test، zip نهایی.

## Stage 4 — بخش چهارم (از ۵) — وضعیت: ناتمام (ویجت خلاصه/poller/tooltip انجام شد؛ بخش ۳ و ۵ مانده)

### انجام‌شده (بخش ۴ از برنامه، قبل از بخش ۳ ساخته شد)
- فایل جدید **`fx_summary_ui.py`**:
  - **`FxSummaryChip(parent=None)`**: یک خط (آیکن، ایمیل حساب فعال، حجم باقی‌مانده)؛ `set_summary(FxSummary|None)`؛ وقتی حسابی نیست مخفی می‌شود؛ tooltip = `summary.tooltip()`. اتصال: `bridge.summary.connect(chip.set_summary)`. جای‌گذاری در صفحه‌ی اصلی کار مرحله‌ی ۵ است.
  - **`FxPoller(service, enabled=lambda: True, interval_ms=30000)`**: `start(now=True)` / `stop()` / `tick()`؛ هر ۳۰ ثانیه `service.refresh()` را صدا می‌زند، مگر `enabled()` نادرست یا `service.busy` باشد (معادل `pollFxQuota`). مرحله‌ی ۵ باید `enabled` را به مسیر فایرفاکس/اتصال فعال وصل کند.
  - **`tray_tooltip(base, summary)`** ⇒ `"base\nایمیل · حجم"`؛ مرحله‌ی ۵ آن را روی `self.tray.setToolTip` در `main.py` (حدود خط 1330) وصل کند (در `main.py` دست نزدم).
- کلید i18n جدید (EN+FA): `fx_quota_unknown`.
- تست: `QT_QPA_PLATFORM=offscreen python tools/test_fx_summary_ui.py` ⇒ `ALL OK` (chip نمایش/مخفی، en+fa، tooltip، poller با تایمر واقعی، busy/enabled). تست sign-in قبلی هنوز OK.

### تست‌نشده
- وصل شدن به `main.py`/tray و `FxBridge` واقعی در پنجره‌ی اصلی (مرحله‌ی ۵)؛ ظاهر بصری chip؛ ویندوز واقعی.

### کار باقی‌مانده
بخش ۳ (لیست حساب‌ها + درصد سوییچ + افزودن/ورود دوباره/حذف) و بخش ۵ (تست کامل صفحه، smoke_test، zip نهایی).

## Stage 4 — بخش سوم (از ۵) — وضعیت: ناتمام (لیست حساب‌ها انجام شد؛ فقط بخش ۵ مانده)

### انجام‌شده
- فایل جدید **`fx_accounts_ui.py`** (فقط به `ui_kit`, `fx_signin_ui`, `fx_accounts` وابسته؛ `main.py` را import نمی‌کند):
  - **`FxAccountsPage(bridge, service, parent=None)`**: QWidget قابل‌جاسازی. لیست ردیف‌ها (`FxAccountRow`)، دکمه‌ی «افزودن» (باز کردن `FxSignInSheet`)، اسلایدر درصد سوییچ (۱..۱۰۰؛ با رها کردن اسلایدر `service.set_threshold`)، متن خطا (`unreachable` و `op` ناموفق). اگر `service.accounts` هنوز None است خودش `refresh()` می‌زند. بعد از ساخت در widget که قبلاً show شده باید `page.show()` زده شود.
  - **`FxAccountRow`**: ایمیل، سوییچ فعال/غیرفعال، وضعیت (در حال استفاده · نیاز به ورود دوباره · حجم)، دکمه‌های بالا/پایین (در ابتدا/انتها غیرفعال)، به‌روزرسانی، حذف (تأیید)، «ورود دوباره» برای `needs_sign_in`، «همین حالا استفاده کن» برای حساب فعال‌شده‌ی غیرفعال‌نشده.
  - **`FxConfirmSheet(parent, title, text, ok_text, on_ok)`** (کپی کوچک `ConfirmSheet` چون در main.py است)، **`FxAccountsSheet(parent, bridge, service)`** (دیالوگ دور صفحه).
- کلیدهای i18n جدید (EN+FA): `fx_acc_title`, `fx_acc_empty`, `fx_acc_add`, `fx_acc_active`, `fx_acc_unlimited`, `fx_acc_use_now`, `fx_acc_remove`, `fx_acc_remove_text` (`{email}`), `fx_acc_threshold_title`, `fx_acc_threshold_hint`.
- تست: `QT_QPA_PLATFORM=offscreen python tools/test_fx_accounts_ui.py` ⇒ `ALL OK` (fake core، en+fa: ساخت ردیف‌ها، وضعیت دکمه‌ها، جابه‌جایی/enable/activate/threshold به‌سمت هسته، حالت خالی، خطا، تأیید حذف، Sheet). بقیه‌ی تست‌ها هم اجرا شدند.

### تست‌نشده / مشکوک
- ظاهر بصری (اسکرین‌شات) بررسی نشد؛ دکمه‌ی حذف → کلیک واقعی روی `FxConfirmSheet.exec()` (modal) تست نشد، فقط خود sheet. ویندوز واقعی/`fxcore.exe` واقعی تست نشده.
- `quota_text()` متن «Unlimited» را انگلیسی برمی‌گرداند؛ در ردیف با `fx_acc_unlimited` جایگزین می‌شود (بقیه‌ی قالب «x / y · date» هنوز انگلیسی/لاتین است).
- (برطرف‌شده در ادامه) اسلایدر با ماوس روی رها کردن، و با کیبورد/چرخ ماوس ۰٫۶ ثانیه بعد از آخرین تغییر ذخیره می‌شود (`FxAccountsPage.commit_threshold`).

### کار باقی‌مانده
بخش ۵: جاسازی `FxAccountsPage`/`FxAccountsSheet` + `FxSummaryChip` + `FxPoller` + `tray_tooltip` در `main.py` (مرحله‌ی ۵)، smoke_test نهایی و zip نهایی.

### Stage 4 — افزوده‌ی کوچک: نگاشت کدهای خطای ورود به i18n
- `fx_signin_ui.ERROR_KEYS` (error_code → کلید i18n) هم‌جدول با `fxErrorText` اندروید؛ `error_text()` از آن استفاده می‌کند و در نبود کد، `st.error` یا `st.message` یا `fx_e_failed` را نشان می‌دهد.
- کلیدهای جدید i18n (متن از strings.xml اندروید): `fx_e_no_account`, `fx_e_wrong_password`, `fx_e_no_password`, `fx_e_too_many`, `fx_e_wrong_code`, `fx_e_timed_out`, `fx_e_network`, `fx_e_blocked`, `fx_e_failed`.
- تست‌شده با fake؛ کدهای واقعی `fxcore.exe` تأیید نشده (فرض: همان کدهای اندروید، چون هسته مشترک است).

## Stage 4 — بخش پنجم (نهایی) — وضعیت: کامل (جاسازی در main.py عمداً مرحله‌ی ۵ است)

### انجام‌شده
- `FxAccountsService.answer()`: مثل اندروید، اگر هسته بعد از جواب هنوز همان مرحله/همان تصویر کپچا را برگرداند تا ۳۰ بار poll می‌کند تا مرحله عوض شود (جلوگیری از تایپ دوباره‌ی کپچا)؛ جواب `strip` می‌شود. (`_same_tries`, `_last`)
- ردیف حساب: خط وضعیت/حجم در RTL با isolate چپ‌به‌راست (`U+2066..2069`) تا «20.0 GB / 50.0 GB» به‌هم نریزد (با اسکرین‌شات offscreen en+fa بررسی بصری شد).
- تست‌ها: همه‌ی `tools/test_fx_*.py` و `smoke_test.py` با PyQt6 واقعی (offscreen) ⇒ OK؛ `test_fx_accounts.py` حالت تکرار همان مرحله و کپچای جدید را هم دارد.

### تصمیم هسته‌ی غیرفعال (طبق خواسته)
اگر VPN وصل نیست، `Fx.with_api` هسته‌ی management بدون TUN (`-off`) را موقت بالا می‌آورد؛ اگر بالا نیامد، `unreachable` ⇒ `fx_acc_err_unreachable` در صفحه.

### مشخصات برای مرحله‌ی ۵ (جاسازی)
```
bridge = FxBridge(); svc = bridge.service()
FxAccountsPage(bridge, svc)  /  FxAccountsSheet(parent, bridge, svc).exec()
chip = FxSummaryChip(); bridge.summary.connect(chip.set_summary)
FxPoller(svc, enabled=lambda: <مسیر فایرفاکس/متصل>).start()
tray.setToolTip(tray_tooltip(base, summary))   # از bridge.summary
```
### تست‌نشده
ویندوز واقعی و `fxcore.exe` واقعی؛ اتصال به `main.py`/tray؛ کلیک واقعی روی دیالوگ‌های modal.

## Stage 5 — بخش ۱ (از چند بخش کوچک) — وضعیت: ناتمام (فقط «لیست کشورها + پرچم‌ها» انجام شد)

> این مرحله عمداً به برش‌های کوچک تقسیم شده تا به لیمیت نخوریم. این برش فقط وظیفه‌ی ۳ و ۴ را پوشش می‌دهد.

### انجام‌شده
- فایل جدید **`fx_locations_ui.py`** (فقط به `core` و `ui_kit` وابسته؛ `main.py` را import نمی‌کند):
  - `NAMES_FA` (۶۰ کشور Mozilla/Mullvad)، `location_name(code, name)` ⇒ «Germany  (DE)» / «آلمان  (DE)»، `location_label(FxLocation)` (نام + شهر + ms)، `sort_locations()` (پیشنهادی اول، بدون تکرار)، `cached_locations(path=None)` (از `core.FxLocationCache`)، `fetch_locations(path=None, with_api=None)` (blocking؛ از `Fx.with_api(c.locations())` می‌گیرد و کش را ذخیره می‌کند؛ `None` وقتی هسته جواب نداد).
  - **`FxLocationSheet(parent, current, on_pick, cache_path=None, with_api=None)`**: اول کش را بلافاصله نشان می‌دهد، در thread کارگر تازه می‌کند؛ جستجو؛ پرچم؛ تیک روی کشور فعلی؛ `on_pick(cc)` فقط کد دو حرفی می‌دهد. بدون هیچ لیستی ⇒ `fx_locations_failed`.
- `core.FxLocationCache` / `FxLocation` / `FirefoxCore.locations()` / `ping_locations()` و کلیدهای تنظیمات `fx_mode, fx_country, fx_transport, fx_ip_version, fx_fallback, fx_ping_fails, fx_alert_percent` (با اعتبارسنجی در `Settings.save`) از مراحل قبل از قبل وجود داشتند؛ دست نزدم.
- **پرچم‌ها:** ۲۶ پرچم اضافه شد (۹۶×۶۴ PNG مثل بقیه): AL AR BA BD CL CO CY EG GR HK IL KR LU MD MX MY NG NZ PE PH PT SI TH TR UY ZA ⇒ مجموع ۶۱ فایل (۳۵ قبلی با `auto.png`). منبع: رندر Noto Color Emoji.
- کلیدهای i18n جدید (EN+FA، متن از strings.xml اندروید): `fx_location`, `fx_pick_location`, `fx_loading_locations`, `fx_locations_failed`, `fx_server`, `fx_mode_auto`, `fx_mode_fast`, `fx_mode_pick`, `fx_mode_auto_hint`, `fx_mode_fast_hint`, `fx_mode_pick_hint`, `fx_ping_all`, `fx_ping_need_connect`.
- تست جدید: `tools/test_fx_locations_ui.py`.

### تست‌نشده / مشکوک
- **PyQt6 در این محیط نصب نبود (شبکه بسته)** ⇒ `test_fx_locations_ui.py` و بقیه‌ی تست‌های Qt و `smoke_test.py` اجرا **نشدند**. فقط `py_compile` همه‌ی فایل‌ها و یک تست منطقِ خالص (با stub کردن PyQt6: نام، مرتب‌سازی، کش، fetch، اندازه‌ی ۹۶×۶۴ پرچم‌ها) پاس شد. اول از همه روی ماشین با PyQt6: `QT_QPA_PLATFORM=offscreen python tools/test_fx_locations_ui.py`.
- پرچم‌های جدید سبک emoji (کمی موج‌دار) دارند، نه تخت مثل ۳۳ پرچم قبلی؛ نسبت ۴:۳ به ۳:۲ کشیده شده. اگر ظاهرشان نامناسب بود جایگزین کنید.
- فهرست کدهای Mozilla از لیست Mullvad (WireGuard) حدس زده شده، چون `/locations` بدون هسته‌ی واقعی قابل گرفتن نبود؛ کدی که پرچمش نیست در UI پرچم خالی می‌گیرد. با `fxcore.exe` واقعی مقایسه شود.
- در `FxLocationSheet` تغییر `objectName` برچسب خطا (`err`) بصری بررسی نشد.

### کار باقی‌مانده‌ی مرحله‌ی ۵ (برش‌های بعدی)
1. **صفحه‌ی اصلی:** مسیرهای Firefox و Aether → Firefox در انتخاب مسیر + جاسازی `FxSummaryChip`/`FxPoller`/`tray_tooltip` + دکمه‌ی انتخاب لوکیشن (از `FxLocationSheet`).
2. **تنظیمات `sec_firefox`:** Segmented Auto/Fast/Pick + دکمه‌ی لوکیشن، transport، IP version، fallback، `fx_ping_fails`، `fx_alert_percent`، کارت «حساب» ⇒ `FxAccountsSheet`، دکمه‌ی «تست پینگ» (`ping_locations`) با `fx_ping_all`/`fx_ping_need_connect`.
3. `tools/smoke_test.py`: افزودن صفحه‌های جدید؛ `HANDOFF` نهایی مرحله‌ی ۵ و zip.

## Stage 5 — بخش ۲ (از چند بخش کوچک) — وضعیت: ناتمام (فقط «تنظیمات sec_firefox» انجام شد)

### انجام‌شده
- `main.py`: ورودی `("firefox", "sec_firefox", "globe")` به `SECTIONS` اضافه شد؛ در `SettingsPage`: `fx_service()` (ساخت `FxBridge`+`service()` با lazy)، `open_fx_accounts()` ⇒ `FxAccountsSheet`، `pick_fx_country()` ⇒ `FxLocationSheet` (ذخیره‌ی `fx_country`)، `build_firefox(...)`.
- محتوای بخش: کارت «حساب» (chevron)؛ Chips حالت سرور Auto/Fast/Pick + متن راهنما + (در Pick) دکمه‌ی کشور با پرچم؛ transport (h2/h3)، IP version (auto/ipv4/ipv6)، سوئیچ fallback، `fx_ping_fails` (۱..۲۰)، `fx_alert_percent` (۰..۱۰۰). همه از کلیدهای قدیمی `S.fx_*` (بدون تغییر قالب کانفیگ ⇒ با کانفیگ قدیمی سازگار).
- i18n جدید (EN+FA): `sec_firefox, fx_fallback, fx_fallback_hint, fx_ping_fails, fx_alert_percent, fx_account_card, fx_account_card_hint`.
- `tools/smoke_test.py`: صفحه‌ی `firefox` هم صریحاً اسنپ می‌شود (و در حلقه‌ی `SECTIONS`).

### تست‌نشده
- PyQt6 در این محیط نیست ⇒ `smoke_test.py` و UI اجرا **نشد**؛ فقط `py_compile` و بررسی وجود کلیدهای i18n در EN/FA. اول: `QT_QPA_PLATFORM=offscreen python tools/smoke_test.py`.
- دکمه‌ی «تست پینگ» (`fx_ping_all`) هنوز در تنظیمات نیست.

### باقی‌مانده‌ی مرحله‌ی ۵
1. صفحه‌ی اصلی: مسیرهای Firefox / Aether→Firefox، `FxSummaryChip`، `FxPoller`، tooltip تری، دکمه‌ی لوکیشن.
2. دکمه‌ی تست پینگ در `build_firefox` (`ping_locations` + `fx_ping_need_connect`).
3. HANDOFF نهایی و zip نهایی مرحله‌ی ۵.

## Stage 5 — بخش ۳ — وضعیت: ناتمام (فقط «دکمه‌ی تست پینگ» انجام شد)
- `main.py` `SettingsPage`: سیگنال `fx_ping_done`، حالت `_fx_ping` (`""|"busy"|کلید i18n`)، `run_fx_ping()` (اگر `core.Fx.session` زنده نیست ⇒ `fx_ping_need_connect`؛ وگرنه thread با `Fx.with_api(c.ping_locations())`)، `_on_fx_ping()`؛ کارت جدید آخر `build_firefox`.
- i18n جدید: `fx_pinging`, `fx_ping_done`, `fx_ping_failed`.
- تست‌نشده: فقط `py_compile`؛ UI و هسته‌ی واقعی اجرا نشد. ping فقط وقتی session زنده است کار می‌کند (طبق 409 هسته).
- باقی‌مانده: صفحه‌ی اصلی (مسیرهای Firefox/Aether→Firefox، `FxSummaryChip`، `FxPoller`، tooltip، دکمه‌ی لوکیشن)، HANDOFF/zip نهایی.

## Stage 5 — بخش ۴ — وضعیت: ناتمام (فقط «انتخاب مسیر Firefox در Home» انجام شد)
- `main.py`: `HomePage.seg_fam` حالا ۴ بخش دارد (Aether/Psiphon/Tor/**Firefox**)؛ `set_family("firefox")` ⇒ route `firefox`. در خانواده‌ی Aether چیپ مسیر `aether_firefox` اضافه شد. وقتی `route.usesFirefox`: Chips حالت سرور (`fx_mode`) + در Pick ردیف کشور (`FxCountryRow` ⇒ `FxLocationSheet`، `HomePage.pick_fx_country`)، وگرنه متن راهنمای حالت. فقط در حالت idle قابل تغییر (مثل بقیه‌ی `put`).
- کلاس جدید `FxCountryRow(on_click, enabled=True)` (کنار `RegionRow`)؛ تنظیمات هم از آن استفاده می‌کند.
- i18n: `core_firefox`.
- تست‌نشده: فقط `py_compile`؛ Qt اجرا نشد. `b_rescan` برای `aether_firefox` نمایش داده می‌شود (Aether اجرا می‌شود) — بررسی شود.
- باقی‌مانده: ایمیل حساب فعال/حجم باقی‌مانده در Home (`FxSummaryChip` + `FxPoller` + `bridge.summary`)، tooltip تری، HANDOFF/zip نهایی مرحله‌ی ۵. حالت Proxy-only/system proxy با `socks=` مربوط به مرحله‌ی دیگر است (اینجا دست نخورد).

## Stage 5 — بخش ۵ — وضعیت: ناتمام (چیپ حساب + poller + tooltip تری در main.py وصل شد)
- `MainWindow`: `fx_bridge` (FxBridge) و `fx_svc` (سرویس مشترک؛ قبل از ساخت صفحه‌ها)، `fx_poller` (`FxPoller`؛ فعال فقط وقتی `core.uses_firefox(core.cfg())` و phase == connected؛ با `QTimer.singleShot(0, start)`؛ در `quit_app` متوقف می‌شود)، `on_fx_summary(sm)` ⇒ `tray.setToolTip(tray_tooltip("8 VPN", sm))` فقط روی مسیر فایرفاکس، وگرنه فقط "8 VPN".
- `HomePage`: `fx_chip` (`FxSummaryChip`) بالای کارت تنظیم اتصال؛ `on_fx_summary`/`update_fx_chip` (روی مسیرهای غیر فایرفاکس مخفی).
- `SettingsPage.fx_service()` حالا همان `win.fx_bridge/fx_svc` را می‌دهد (دیگر نمونه‌ی جدا نمی‌سازد).
- تست‌نشده: فقط `py_compile`؛ Qt/هسته‌ی واقعی نه. ممکن است تا اولین poll (۳۰ ثانیه بعد از اتصال) چیپ خالی/قدیمی باشد — اگر خواستید در `update_all` هنگام تغییر phase به connected یک `fx_svc.refresh()` اضافه کنید. چیپ روی کلیک به صفحه‌ی حساب‌ها نمی‌رود (فقط نمایشی).
- باقی‌مانده: smoke test برای Home با route=firefox (و S.fx_mode=pick)، HANDOFF/zip نهایی مرحله‌ی ۵.

## Stage 5 — بخش ۶ (نهایی) — وضعیت: کامل (کد)؛ UI روی Qt واقعی تست‌نشده
- `tools/smoke_test.py`: اسنپ Home برای `firefox/auto`، `firefox/pick`، `aether_firefox/pick` (EN+FA) و اسنپ `FxLocationSheet` (بدون هسته ⇒ کش/متن خطا). بعدش route و `fx_mode` به حالت قبل برمی‌گردد.
- فقط `py_compile` پاس شد؛ PyQt6 در این محیط نیست ⇒ `smoke_test.py` و تست‌های Qt اجرا **نشدند**. اول روی ماشین با PyQt6: `QT_QPA_PLATFORM=offscreen python tools/smoke_test.py` و `python tools/test_fx_locations_ui.py`.
- مشکوک/باقی‌مانده (اختیاری): `fx_svc.refresh()` هنگام رسیدن phase به connected (تا اولین poll چیپ ممکن است خالی باشد)؛ کلیک روی چیپ ⇒ `FxAccountsSheet`؛ مقایسه‌ی کدهای پرچم با `/locations` واقعی؛ ظاهر پرچم‌های emoji-style.
- مرحله‌ی ۵ از نظر وظایف ۱–۶ تمام است؛ مرحله‌ی ۶ می‌تواند شروع شود.

## Stage 6 — بخش ۱ — وضعیت: ناتمام (فقط «اسکریپت چک i18n» انجام شد)

### انجام‌شده
- فایل جدید **`tools/check_i18n.py`** (فقط به `i18n` وابسته؛ بدون PyQt6 اجرا می‌شود): کلید فقط در یکی از en/fa ⇒ خطا؛ placeholderهای `{name}` متفاوت بین دو زبان ⇒ خطا؛ `%s/%d` ⇒ خطا؛ متن خالی ⇒ خطا؛ literal شبیه `fx_*`/`sec_firefox`/`core_firefox` در کد که ترجمه ندارد ⇒ خطا (کلیدهای تنظیمات `fx_mode, fx_country, fx_transport, fx_ip_version, fx_fallback, fx_ping_fails, fx_alert_percent` در `SETTINGS_KEYS` استثنا هستند)؛ کلید بدون استفاده ⇒ WARN (با `--strict` خطا).
- خروجی اجرا: `keys: en=274 fa=274 fx_*=68 used=245` ⇒ **RESULT: OK** (۰ خطا، ۲۹ هشدار «بدون استفاده»).
- هشدارها (کلیدهای قدیمی غیر-fx که الان استفاده نمی‌شوند؛ حذفشان نکردم): addr_all_lan addr_all_local addr_http_lan addr_http_local addr_socks_lan addr_socks_local channel clear clear_cache_warn core_exited exit_ip http_info lan_addr lan_addr_http locked mode_summary_proxy mode_summary_vpn pick_region ping_failed proxy_info r_offline r_pings r_start rescan_msg sec_conn sec_net sys_proxy tap_stop tun_exited 

### تست‌نشده / مشکوک
- تشخیص «استفاده» بر پایه‌ی literalهای رشته‌ای در AST است؛ کلیدی که با f-string/الحاق ساخته شود دیده نمی‌شود (الان چنین مورد fx_ نیست).
- تغییری در `i18n.py` و بقیه‌ی کد نداده‌ام.

### باقی‌مانده‌ی مرحله‌ی ۶
1. تطبیق با `values/strings.xml` و `values-fa/strings.xml` اندروید: هر `fx_*` اندروید (~۱۳۶) که در ویندوز نیست و به ویندوز مربوط است (بجز WebView/ورود مرورگر) پورت شود. فعلاً ۶۸ کلید `fx_*` داریم.
2. اصلاح متن‌های اندروید‌محور («Play Store»، «اعلان اندروید» و ...) در i18n.py.
3. بررسی لحن فارسی؛ بعد از هر تغییر `python tools/check_i18n.py`.
4. تصمیم درباره‌ی ۲۹ کلید بدون استفاده.

## Stage 6 — بخش ۲ — وضعیت: ناتمام (فقط رشته‌های «بکاپ» و «هشدار حجم» پورت شد)
- `i18n.py` (EN+FA، ۲۹ کلید جدید از strings.xml اندروید؛ `%1$d`→placeholder نام‌دار): `fx_backup_title, fx_backup_note, fx_backup_save, fx_backup_restore, fx_backup_pass_title, fx_backup_pass_rule, fx_backup_pass2, fx_backup_nopass_warn, fx_backup_saved, fx_backup_failed, fx_backup_read_failed, fx_backup_not_backup, fx_backup_locked_title, fx_backup_locked_text, fx_backup_wrong, fx_backup_import_title, fx_backup_import_text{n}, fx_backup_new, fx_backup_update, fx_backup_import_confirm, fx_backup_imported{added,updated}, fx_alert_title, fx_alert_switch, fx_alert_value{pct}, fx_alert_note, fx_alert_low_title{name}, fx_alert_low_text{pct,left}, fx_alert_switched_title, fx_alert_switched_text{name,left}`.
- `check_i18n.py`: OK (en=fa=303، fx_*=97). این ۲۹ کلید فعلاً WARN «بدون استفاده» هستند (UI بکاپ/هشدار در ویندوز هنوز ساخته نشده؛ `core.FirefoxCore.backup_*` آماده است). ⚠ نکته: `fx_alert_value` متن اندروید «Alert at {pct}% ...» است؛ در ویندوز تنظیم `fx_alert_percent` فعلاً از `fx_alert_percent` استفاده می‌کند.
- باقی‌مانده‌ی پورت (~۶۱ کلید اندروید): usage (`fx_usage_*`، `fx_account_today`)، حساب (`fx_account_*`، `fx_status_*`، `fx_priority`، `fx_remove*`، `fx_noacc_*`، `fx_credit_*`، `fx_core_*`، `fx_threshold_*`، `fx_data_left`، `fx_multi_note` …) که بعضی معادل `fx_acc_*` ویندوزند (تکراری نیاورید)؛ `fx_browser_*`/`fx_add_browser`/`fx_or` عمداً نیاید. اصلاح متن اندروید‌محور هنوز انجام نشده. تست‌نشده: UI.

## Stage 6 — بخش ۳ — وضعیت: ناتمام (رشته‌های «مصرف روزانه» و «وضعیت حساب» پورت شد)
- `i18n.py` (EN+FA، ۲۵ کلید جدید): `fx_usage_title, fx_usage_all, fx_usage_7, fx_usage_30, fx_usage_total{size}, fx_usage_today{size}, fx_usage_peak{size}, fx_usage_empty, fx_usage_note, fx_usage_by_account, fx_usage_by_day, fx_account_today{size}, fx_used{pct}, fx_data_left{size}, fx_priority{n}, fx_status_ready, fx_status_signin, fx_status_disabled, fx_status_active, fx_account_on, fx_account_off, fx_signed_in, fx_refresh_data, fx_working, fx_saved`.
- `check_i18n.py`: OK (en=fa=328، fx_*=122). این کلیدها فعلاً WARN «بدون استفاده» (UI مربوطه هنوز نیست). متن‌ها اندروید‌محور نبودند.
- باقی‌مانده (~۳۶ کلید اندروید): `fx_noacc_*`, `fx_credit_*`, `fx_core_credit`, `fx_core_failed`, `fx_transport`, `fx_http_note`, `fx_fallback_note`, `fx_multi_note`, `fx_one_account_note`, `fx_add_another`, `fx_account_add/manage/title`, `fx_remove*`, `fx_code`, `fx_send`, `fx_loading`, `fx_signin_here`, `fx_threshold_*`, `fx_alert_percent` تطبیق. بعضی تکراری `fx_acc_*` ویندوزند؛ `fx_browser_*`/`fx_add_browser`/`fx_or` عمداً نیاید. سپس اصلاح متن اندروید‌محور (مثلاً `fx_http_note`، `fx_core_failed`).

## Stage 6 — بخش ۴ — وضعیت: ناتمام (یادداشت‌ها/اعتبار/هشدارهای عمومی + یکدست‌سازی اصطلاحات)
- `i18n.py` (EN+FA، ۱۴ کلید جدید): `fx_core_credit, fx_transport, fx_http_note, fx_core_failed, fx_noacc_title, fx_noacc_text, fx_credit_title, fx_credit_text, fx_fallback_note, fx_multi_note, fx_one_account_note, fx_add_another, fx_account_title, fx_remove_warn{name}`.
- اندروید‌محور اصلاح شد: `fx_one_account_note` («دکمه‌ی Firefox در صفحه اصلی» ⇒ «مسیر Firefox در صفحه‌ی اصلی»).
- در کل بخش fa «موزیلا/فایرفاکس» ⇒ `Mozilla`/`Firefox` (طبق قانون اصطلاحات انگلیسی؛ ۱۱ خط قدیمی هم اصلاح شد).
- عمداً **پورت نشد** (تکراری با کلیدهای `fx_acc_*` ویندوز یا مخصوص مرورگر): `fx_account_add/manage, fx_signin_here, fx_code, fx_send, fx_loading, fx_unlimited, fx_use_now, fx_threshold_*, fx_browser_*, fx_add_browser, fx_or`.
- `check_i18n.py`: OK (en=fa=342، fx_*=136). بسیاری از کلیدهای جدید WARN «بدون استفاده» (UI هنوز نیست).
- باقی‌مانده‌ی مرحله‌ی ۶: بررسی لحن فارسی کلی؛ تصمیم درباره‌ی ۲۹+ کلید بدون استفاده (وصل کردن به UI یا حذف)؛ جستجوی متن‌های اندروید‌محور («Play Store»، «اعلان اندروید»، «phone») در کل `i18n.py` (در این بخش فقط روی کلیدهای تازه چک شد).

## Stage 6 — بخش ۵ — وضعیت: ناتمام (وظیفه‌ی ۳: متن‌های اندروید‌محور)
- کل `i18n.py` (EN+FA) با regex برای android/Play Store/phone/tap/notification/گوشی/اعلان/گوگل/… جستجو شد.
- اصلاح‌شده: `tap` و `tap_stop` («Tap to connect» ⇒ «Click to connect» / «Click to disconnect»؛ فارسی «بزنید» ⇒ «کلیک کنید»). `tap_stop` فعلاً بدون استفاده است.
- عمداً بدون تغییر (درست‌اند): `lan_howto` (گوشی/PC دیگر روی LAN)، `github_android` (لینک نسخه‌ی اندروید)، `fx_e_no_password` (Google/Apple)، `bridge_paste_empty` (بات تلگرام)، `fx_alert_switch` («اعلان» روی ویندوز هم درست است)، `endpoint*` (gateway = اصطلاح خود 8VPN).
- `check_i18n.py`: OK. باقی‌مانده‌ی مرحله‌ی ۶: بازبینی لحن فارسی، تصمیم درباره‌ی کلیدهای بدون استفاده، تطبیق صریح با لیست‌های HANDOFF.

## Stage 6 — بخش ۶ (کوچک) — وضعیت: ناتمام (فقط «تفکیک کلیدهای بدون‌استفاده» در چکر)
- `tools/check_i18n.py`: کلیدهای `fx_*` بدون استفاده دیگر WARN نیستند و به‌صورت یک خط `INFO` (کلیدهای پورت‌شده که UI‌شان هنوز وصل نشده: بکاپ، هشدار حجم، مصرف روزانه، وضعیت حساب، یادداشت‌ها) چاپ می‌شوند؛ فقط کلیدهای قدیمی غیر-fx بدون استفاده WARN می‌مانند (`unused legacy key`). هیچ کلیدی حذف نشد.
- تصمیم: کلیدهای `fx_*` بدون استفاده **نگه داشته شوند** (مراحل بعدی UI بکاپ/هشدار/مصرف را وصل می‌کنند). ۲۹ کلید legacy غیر-fx را مرحله‌ی ۷/۸ با دیدن UI نهایی حذف یا نگه دارد.
- `python tools/check_i18n.py` ⇒ RESULT: OK (en=fa=342، fx_*=136، ۰ خطا).
- باقی‌مانده‌ی مرحله‌ی ۶: بازبینی لحن فارسی کلی؛ تطبیق صریح لیست کلیدها با HANDOFF مراحل ۳–۵.

## Stage 6 — بخش ۷ (کوچک) — وضعیت: ناتمام (فقط «بازبینی لحن فارسی fx_*» انجام شد)
- `i18n.py` (fa): یکدست‌سازی «حساب» ⇒ «اکانت» (`fx_account_card`, `fx_account_card_hint`)، `fx_ping_fails` ⇒ «تعداد پینگ ناموفق تا قطع‌شمردن اتصال»، نیم‌فاصله در «هسته‌ی Firefox» و «برنامه‌ی مستقل»، و املای «8vpn» ⇒ «8 VPN» در `fx_usage_empty`/`fx_usage_note` (EN+FA).
- هر ۱۳۶ کلید `fx_*`/`sec_firefox` خوانده شد؛ مورد دیگری پیدا نشد. (کلیدهای غیر-fx بازبینی نشدند.)
- `check_i18n.py`: OK (en=fa=342، ۰ خطا).
- باقی‌مانده‌ی مرحله‌ی ۶: تطبیق صریح لیست کلیدهای HANDOFF مراحل ۳–۵ با کد؛ بازبینی لحن کلیدهای غیر-fx.

## Stage 6 — بخش ۸ (کوچک) — وضعیت: ناتمام (فقط «تطبیق لیست‌های HANDOFF مراحل ۱–۵ با i18n» انجام شد)
- هر توکن `fx_*`/`sec_firefox`/`core_firefox` در بخش‌های مراحل ۱–۵ این فایل استخراج و با `i18n.T["en"]` و `SETTINGS_KEYS` مقایسه شد. همه‌ی کلیدهای واقعیِ UI/خطا ترجمه‌ی en+fa دارند.
- «کمبود»های گزارش‌شده همه نام تابع/ماژول/صفت بودند، نه کلید i18n: `fx_country_arg, fx_quota_text, fx_wait_connected` (توابع core.py)، `fx_accounts, fx_accounts_ui, fx_signin_ui, fx_summary_ui, fx_locations_ui` (ماژول‌ها)، `fx_bridge, fx_chip, fx_poller, fx_svc, fx_service` (صفت‌های MainWindow/HomePage)، `fx_locations` (فایل کش)، `fx_err_` (پیشوند).
- کلیدهای `Fatal(...)` در `core.py` (`fx_err_no_account, fx_err_no_usable, fx_err_sign_in, fx_err_quota, fx_err_not_entitled, fx_err_region, fx_err_location`) همگی در i18n هستند.
- کدی تغییر نکرد. `check_i18n.py`: OK.
- باقی‌مانده‌ی مرحله‌ی ۶: فقط بازبینی لحن کلیدهای غیر-fx (اختیاری)؛ وظایف ۱–۴ از نظر معیار اتمام (`check_i18n.py` بدون خطا) انجام شده‌اند.

## Stage 6 — بخش ۹ (کوچک) — وضعیت: کامل (وظایف ۱–۵ مرحله‌ی ۶ تمام)
- بازبینی لحن کلیدهای غیر-fx (۲۰۴ کلید) انجام شد. اصلاح‌ها (fa): `tray_hint` («Quit» ⇒ «خروج» هماهنگ با `tray_quit`)، `ipv` («نسخه‌ی IP»)، `update_tap`/`update_available` («بزنید» ⇒ «کلیک کنید»؛ ویندوز، نه لمس).
- `check_i18n.py`: OK (en=fa=342، ۰ خطا؛ ۲۹ کلید legacy غیر-fx WARN «بدون استفاده» که عمداً حذف نشدند؛ ۶۷ کلید `fx_*` منتظر UI در INFO).
- کار باقی‌مانده برای مراحل بعد: وصل‌کردن UI بکاپ/هشدار حجم/مصرف روزانه (کلیدها آماده‌اند)؛ تصمیم درباره‌ی ۲۹ کلید legacy؛ هر UI Qt تست‌نشده است.

## Stage 7 — بخش ۱ — وضعیت: ناتمام (فقط «لایه‌ی رمزنگاری بکاپ» انجام شد؛ بدون UI)
- فایل جدید **`fx_backup_crypto.py`** (بدون Qt): `MAGIC=b"8VPNBK1"`, `SALT_LEN=16`, `IV_LEN=12`, `ROUNDS=200_000`, `MIN_PASSWORD=6`؛ توابع `is_encrypted(b)`, `is_zip(b)`, `encrypt(plain, password) -> bytes`, `decrypt(blob, password) -> bytes | None` (None = رمز اشتباه/فایل خراب/غیررمزنگاری‌شده). قالب دقیقاً مثل `FxBackupCrypto` اندروید: `8VPNBK1 | salt16 | iv12 | AES-256-GCM(zip)+tag16`، کلید `PBKDF2-HMAC-SHA256(UTF-8 password, salt, 200000, 32)`، AAD = MAGIC.
- فایل جدید **`tools/test_fx_backup_crypto.py`**: round-trip (رمز لاتین/فارسی/طولانی)، رمز اشتباه، دست‌کاری tag/magic، فایل کوتاه/خالی، تصادفی‌بودن salt/iv، طول خروجی، و known-answer با `hashlib.pbkdf2_hmac` (معادل PBKDF2WithHmacSHA256 جاوا). نتیجه: **پاس**.
- `requirements.txt`: `cryptography>=42` اضافه شد. PyInstaller (`.github/workflows/*.yml`) دست نخورد: هوک cryptography داخلی PyInstaller است و `fx_backup_crypto` وقتی UI آن را import کند خودکار جمع می‌شود (فعلاً هنوز از جایی import نمی‌شود).
- `check_i18n.py`: OK (کلید جدیدی لازم نشد؛ `fx_backup_*` مرحله‌ی ۶ کافی است. شاید برای «رمزها یکسان نیستند» کلید جدید لازم شود).
- **سازگاری با بکاپ واقعی اندروید تست‌نشده** (فایل اندروید در دسترس نبود؛ فقط از روی کد Kotlin و known-answer مستقل).
- باقی‌مانده‌ی مرحله‌ی ۷: (۱) UI بکاپ/ریستور در `fx_accounts_ui.py` با `core.FirefoxCore.backup_export/inspect/import` + `fx_backup_crypto` (ریستور: اگر `is_encrypted` ⇒ پرسیدن رمز و `decrypt`؛ اگر `is_zip` ⇒ مستقیم)؛ (۲) `FxUsage` + نمودار QPainter؛ (۳) هشدار کم‌حجم/تغییر حساب با `showMessage`؛ (۴) نمونه‌گیری دوره‌ای حجم؛ (۵) تست واحد محاسبه‌ی مصرف.

## Stage 7 — بخش ۲ — وضعیت: ناتمام (فقط «منطق مصرف روزانه + تصمیم هشدارها» انجام شد؛ بدون UI/نمودار/poller)
- فایل جدید **`fx_usage.py`** (بدون Qt، پورت `FxUsage` اندروید): `KEEP_DAYS=62`، `FRESH_SECONDS=900`؛ `gb(b)`, `size(b)`, `short_name(email)`; کلاس‌های `DayUsage(key, bytes)` و `FxEvents(low=[acc], switched=acc|None)`; کلاس **`FxUsage(path, clock=time.time)`** با `record(accounts, alert_percent, notify_switch=True) -> FxEvents`، `daily(account_id|None, days) -> [DayUsage]` (قدیمی‌ترین اول، صفرها هم)، `has_data()`. ذخیره‌ی JSON اتمیک (`.tmp` + `os.replace`) و فایل خراب ⇒ شروع تمیز.
- قوانین (مثل اندروید): مصرف = افت «باقی‌مانده» بین دو نمونه؛ افزایش/تغییر `reset_date`/فاصله >۱۵ دقیقه فقط baseline را جابه‌جا می‌کند؛ unlimited/needs_sign_in/limit≤0 شمرده نمی‌شوند؛ حساب حذف‌شده با تاریخچه‌اش پاک می‌شود؛ هشدار کم‌حجم فقط برای حساب `enabled` و فقط یک بار به‌ازای `reset_date#percent` (`e["alert"]`)؛ اعلان تغییر حساب فقط وقتی `notify_switch` و `alert_percent>0` و active قبلی عوض شده باشد.
- **توجه برای مرحله‌ی بعد:** `record()` اعلان نمی‌دهد، فقط `FxEvents` برمی‌گرداند؛ فراخوان باید با `tray.showMessage` و کلیدهای `fx_alert_low_title{name}` / `fx_alert_low_text{pct,left}` / `fx_alert_switched_title` / `fx_alert_switched_text{name,left}` نمایش دهد (`pct` = `used_percent` یا حساب‌شده از limit/remaining، `left` = `fx_usage.gb(remaining)` یا `fx_acc_unlimited`، `name` = `short_name`). مسیر فایل پیشنهادی: `os.path.join(core.FX_DATA_DIR, "..", "fx_usage.json")` (کنار داده‌ی فایرفاکس، نه داخل fxcore).
- **`tools/test_fx_usage.py`**: ~۳۰ assert (مصرف، ریست، gap، آستانه‌ی جدید، disabled، percent=0، حذف حساب، switch، sum همه‌ی حساب‌ها، pruning ۶۲ روز، فایل خراب، فرمت اعداد) — **پاس**. اگر PyQt6 نصب نباشد، Qt را stub می‌کند (فقط `core.FxAccountInfo` لازم است).
- `check_i18n.py`: OK؛ `test_fx_backup_crypto.py`: OK. تست‌نشده: وصل به poller/UI.
- باقی‌مانده‌ی مرحله‌ی ۷: (۱) نمونه‌گیری دوره‌ای در `FxPoller`/`MainWindow` (فراخوانی `record` با لیست حساب‌ها هر چند دقیقه فقط وقتی متصل با مسیر فایرفاکس) + `tray.showMessage`; (۲) ویجت نمودار QPainter (۷/۳۰ روز، همه/هر حساب) در صفحه‌ی حساب‌ها با کلیدهای `fx_usage_*`؛ (۳) UI بکاپ/ریستور با `fx_backup_crypto`؛ (۴) تست واحد مربوط به UI/poller.

## Stage 7 — بخش ۳ — وضعیت: ناتمام (نمونه‌گیری مصرف + اعلان tray در main.py وصل شد)
- `fx_usage.py`: تابع جدید **`notice_texts(ev, tr, alert_percent) -> [(title, text)]`** (کلیدهای `fx_alert_low_title/text`, `fx_alert_switched_title/text`, `fx_acc_unlimited`)؛ در `tools/test_fx_usage.py` تست شد (پاس).
- `main.py`: `import fx_usage`؛ `MainWindow.fx_usage = FxUsage(<APPDATA>\8VPN\fx_usage.json)` (کنار پوشه‌ی `firefox`)؛ سیگنال `fx_bridge.accounts` ⇒ **`MainWindow.on_fx_accounts(accounts, threshold)`**: فقط وقتی `uses_firefox` و `phase == "connected"` و لیست غیرخالی ⇒ `fx_usage.record(accounts, cfg.fx_alert_percent)` و برای هر رویداد `tray.showMessage(title, text, icon, 6000)`؛ هر استثنا فقط print می‌شود (UI نمی‌شکند).
- نمونه‌گیری با همان `FxPoller` (هر ۳۰ ثانیه، فقط متصل با مسیر فایرفاکس) انجام می‌شود، نه تایمر جدا؛ ثبت JSON کوچک و اتمیک است. اگر بخواهید کم‌تر نمونه بگیرید، در `on_fx_accounts` فاصله‌ی حداقل (مثلاً ۱۲۰ ثانیه) بگذارید.
- ⚠ توجه: `fx_bridge.accounts` پس از هر عمل کاربر (refresh/enable/move) هم emit می‌شود؛ مشکلی ایجاد نمی‌کند چون فقط افت «باقی‌مانده» شمرده می‌شود.
- تست‌نشده: اجرای واقعی Qt (فقط `py_compile`)، نمایش balloon روی ویندوز.
- باقی‌مانده‌ی مرحله‌ی ۷: (۱) ویجت نمودار QPainter + کارت مصرف در صفحه‌ی حساب‌ها (`fx_usage_*`، `FxUsage.daily`)، `fx_account_today` روی ردیف هر اکانت؛ (۲) UI بکاپ/ریستور با `fx_backup_crypto`؛ (۳) تنظیم `fx_alert_percent` در تنظیمات از قبل هست (`main.py` ~خط ۹۶۱).

## Stage 7 — بخش ۴ — وضعیت: ناتمام (کارت نمودار مصرف ساخته شد، هنوز در صفحه‌ی حساب‌ها قرار نگرفته)
- فایل جدید **`fx_usage_ui.py`**: `bar_geometry(values, width, height, gap_ratio=0.25, min_h=2.0)` (خالص/بدون Qt)، `day_label(key)`، `UsageBars(days)` (QWidget با QPainter؛ ستون پیک `teal`، بقیه `primary`، روزِ صفر خط نازک `border`، برچسب روز اول/وسط/آخر؛ در fa جهت زمان راست‌به‌چپ)، و **`FxUsageCard(usage, accounts=lambda: [])`** (Card) با چیپ‌های بازه (۷/۳۰ روز) و حساب (همه/هر اکانت وقتی بیش از یکی باشد)، خط «مجموع · امروز · بیشترین»، نمودار، «به تفکیک اکانت» (فقط در حالت همه)، و `fx_usage_note`؛ حالت خالی ⇒ `fx_usage_empty`. متد `refresh()`.
- استفاده: `FxUsageCard(win.fx_usage, accounts=lambda: core.Fx.cached_accounts)` و `refresh()` هنگام نمایش صفحه/تغییر حساب‌ها. کلیدهای i18n مصرف‌شده: `fx_usage_title/7/30/all/total/today/peak/empty/by_account/note`.
- **`tools/test_fx_usage_ui.py`**: هندسه‌ی ستون‌ها (خالی، صفر، min_h، سقف ارتفاع، ترتیب) — **پاس** (بدون Qt هم اجرا می‌شود). `py_compile` و `check_i18n.py` OK.
- **تست‌نشده:** `UsageBars/FxUsageCard` روی Qt واقعی (PyQt6 در این محیط نیست)؛ ظاهر، RTL و اندازه‌ی چیپ‌ها. احتمال دارد `deleteLater` در `refresh()` روی چیپ‌ها چشمک بزند؛ اگر شد از `setUpdatesEnabled(False/True)` استفاده کنید.
- باقی‌مانده‌ی مرحله‌ی ۷: (۱) **قراردادن `FxUsageCard` در `FxAccountsPage`/`FxAccountsSheet`** (`fx_accounts_ui.py`) و `fx_account_today` روی ردیف هر اکانت (`usage.daily(a.id,1)[-1].bytes`)؛ (۲) UI بکاپ/ریستور با `fx_backup_crypto`؛ (۳) تست smoke با Qt واقعی.

## Stage 7 — بخش ۵ — وضعیت: ناتمام (کارت مصرف در صفحه‌ی حساب‌ها قرار گرفت)
- `fx_accounts_ui.py`: `FxAccountsPage(bridge, service, parent=None, usage=None)` و `FxAccountsSheet(parent, bridge, service, usage=None)` — پارامتر اختیاری **`usage`** (`fx_usage.FxUsage`). اگر داده شود: (۱) `page.usage_card = FxUsageCard(usage, accounts=lambda: page._accs)` انتهای صفحه اضافه و در هر `set_accounts` رفرش می‌شود؛ (۲) در `FxAccountRow` زیر خط وضعیت، «مصرف امروز: …» (`fx_account_today`) برای حساب‌های محدود و بدون نیاز به ورود نشان داده می‌شود. بدون `usage` رفتار قبلی عیناً حفظ است (تست‌های `test_fx_accounts_ui.py` با امضای قبلی سازگارند).
- `main.py` (خط ~۹۱۶): `FxAccountsSheet(self.win, b, svc, usage=self.win.fx_usage)`.
- تست‌نشده: فقط `py_compile` + `check_i18n.py` (OK)؛ `tools/test_fx_accounts_ui.py` و Qt اجرا **نشد** (PyQt6 نیست) — اول آن را روی ماشین با PyQt6 اجرا کنید: `QT_QPA_PLATFORM=offscreen python tools/test_fx_accounts_ui.py`. ارتفاع Sheet با کارت مصرف ممکن است بلند شود؛ اگر لازم بود Sheet را scroll کنید.
- باقی‌مانده‌ی مرحله‌ی ۷: (۱) UI بکاپ/ریستور با `fx_backup_crypto` (دکمه‌ها در صفحه‌ی حساب، `QFileDialog`، پرسیدن رمز، `core.FirefoxCore.backup_export/inspect/import`، کلیدهای `fx_backup_*`؛ ممکن است کلید «رمزها یکسان نیست» لازم شود)؛ (۲) smoke test با Qt واقعی؛ (۳) HANDOFF/zip نهایی مرحله‌ی ۷.

## Stage 7 — بخش ۶ — وضعیت: ناتمام (منطق بکاپ/ریستور بدون Qt انجام شد؛ UI مانده)
- فایل جدید **`fx_backup.py`**: `EXT_ENC=".8vbk"`, `EXT_ZIP=".zip"` (مثل اندروید: `8VPN-accounts-YYYYMMDD` + پسوند؛ رمز خالی ⇒ zip ساده‌ی خود هسته، وگرنه فایل رمزنگاری‌شده)؛ `password_ok(password, repeat)` (خالی یا ≥۶ حرف و برابر)؛ `file_name(password, today=None)`؛ **`make_backup(core, password="", today=None) -> BackupFile(ok, data, name, error_key)`**؛ **`read_backup(blob, password=None) -> BackupRead(status, zip)`** با status ∈ `plain | decrypted | need_password | wrong_password | not_backup` (+ `.ready`)؛ `READ_ERROR_KEY` (`wrong_password`⇒`fx_backup_wrong`, `not_backup`⇒`fx_backup_not_backup`)؛ `peek_error_key(peek)`؛ `restore_backup(core, zip) -> FxBackupDone-like` (هرگز استثنا نمی‌دهد). کلیدهای خطا همه i18n موجودند (`fx_backup_failed/pass_rule/wrong/not_backup/read_failed`, `fx_acc_err_unreachable`).
- **`tools/test_fx_backup.py`** (core جعلی): export با/بدون رمز، نام فایل، رمز کوتاه، خطای هسته، جریان ریستور (need_password → wrong → decrypted/plain/not_backup)، import، رمز/تکرار — **پاس**. تست‌های رمزنگاری و مصرف و `check_i18n.py` هم OK.
- جریان پیشنهادی UI (مرحله‌ی بعد، `fx_accounts_ui.py`، کارت «بکاپ» با `fx_backup_title/note`): ➊ «بکاپ‌گیری» ⇒ دیالوگ رمز (`fx_backup_pass_title/rule/pass2`، `fx_backup_nopass_warn` وقتی خالی) ⇒ `make_backup` در thread ⇒ `QFileDialog.getSaveFileName` با `f.name` ⇒ نوشتن ⇒ `fx_backup_saved`؛ ➋ «بازگردانی» ⇒ `getOpenFileName` (`*.8vbk *.zip`) ⇒ `read_backup` ⇒ در `need_password` دیالوگ `fx_backup_locked_title/text` ⇒ `core.backup_inspect(r.zip)` ⇒ لیست (`fx_backup_import_title/text{n}`, `fx_backup_new/update`) ⇒ تأیید `fx_backup_import_confirm` ⇒ `restore_backup` ⇒ `fx_backup_imported{added,updated}` ⇒ `svc.refresh()`. هسته‌ی مدیریتی: `core.Fx` (مدیر بدون VPN؛ ببینید `FxLocationSheet` چطور `FirefoxCore` را می‌گیرد). ممکن است کلید «رمزها یکسان نیست» لازم شود (الان نیست).
- سازگاری با بکاپ واقعی اندروید تست‌نشده؛ UI تست‌نشده.
- باقی‌مانده‌ی مرحله‌ی ۷: UI بالا + smoke با Qt واقعی + HANDOFF/zip نهایی.

## Stage 7 — بخش ۷ — وضعیت: ناتمام (UI بکاپ/ریستور ساخته و در صفحه‌ی حساب‌ها قرار گرفت؛ روی Qt واقعی تست‌نشده)
- `fx_accounts.py`: متد جدید **`FxAccountsService.call_async(tag, block)`** (block(core) روی worker؛ نتیجه با emit("result", tag, value)؛ بدون هسته ⇒ "unreachable" و بدون result). تست شد (`tools/test_fx_accounts.py`: ALL OK).
- `fx_signin_ui.py`: سیگنال جدید **`FxBridge.result(str, object)`**.
- فایل جدید **`fx_backup_ui.py`**: `FxPasswordSheet(parent, title, text, on_ok, repeat=False)` (رمز؛ با repeat=True قانون `fx_backup.password_ok` و پیام `fx_backup_pass_rule`)، `FxRestoreSheet(parent, peek, on_ok)` (لیست اکانت‌ها + `fx_backup_new/update` + تأیید)، **`FxBackupCard(bridge, svc)`** با دکمه‌های `fx_backup_save` / `fx_backup_restore`؛ جریان: backup ⇒ رمز (خالی = zip ساده + هشدار `fx_backup_nopass_warn`) ⇒ `make_backup` ⇒ `QFileDialog.getSaveFileName` ⇒ `fx_backup_saved`؛ restore ⇒ `getOpenFileName(*.8vbk *.zip)` ⇒ `read_backup` ⇒ (need_password ⇒ `FxPasswordSheet`) ⇒ `backup_inspect` ⇒ `FxRestoreSheet` ⇒ `restore_backup` ⇒ `fx_backup_imported{added,updated}` ⇒ `svc.refresh()`. تگ‌های result: `backup_make`, `backup_peek`, `backup_done`.
- `fx_accounts_ui.py`: `FxAccountsPage.backup_card = FxBackupCard(bridge, service)` همیشه اضافه می‌شود (قبل از کارت مصرف).
- `py_compile` همه و `check_i18n.py` (OK؛ `used` از ۲۵۰ به ۲۸۲) و تست‌های منطق OK. **تست‌نشده:** تمام UI روی Qt واقعی (دیالوگ‌های فایل/رمز، ارتفاع Sheet، RTL)، و `tools/test_fx_accounts_ui.py` اجرا نشد؛ ممکن است به‌خاطر کارت جدید ارتفاع/شمارش ویجت‌های آن تست تغییر کند.
- باقی‌مانده‌ی مرحله‌ی ۷: اجرای تست‌ها/smoke روی ماشین با PyQt6 (`QT_QPA_PLATFORM=offscreen python tools/test_fx_accounts_ui.py` و `tools/smoke_test.py`)، رفع ایرادهای احتمالی ظاهر، مقایسه‌ی بکاپ با فایل واقعی اندروید، HANDOFF/zip نهایی مرحله‌ی ۷ (وضعیت «کامل» بعد از تست Qt).

## Stage 7 — بخش ۸ (کوچک) — وضعیت: کامل (کد؛ UI روی Qt واقعی تست‌نشده)
- **تطبیق رمزنگاری با اندروید انجام شد** (مقایسه‌ی خط‌به‌خط `FxBackupCrypto` در `FirefoxBrowser.kt` با `fx_backup_crypto.py`): MAGIC=`8VPNBK1`، salt=16، iv=12، PBKDF2WithHmacSHA256 با ۲۰۰٬۰۰۰ دور و کلید ۲۵۶ بیت، AES/GCM/NoPadding با تگ ۱۲۸ بیت، AAD=MAGIC، شرط `isEncrypted` (طول > 7+16+12+16)، `isZip`=«PK». همگی یکسان. (مقایسه با فایل بکاپ واقعی اندروید همچنان انجام نشده؛ فقط تطبیق کد.)
- اجرای مجدد: test_fx_backup_crypto / test_fx_backup / test_fx_usage / test_fx_usage_ui / test_fx_accounts / check_i18n ⇒ همه OK؛ `py_compile` OK.
- هنوز تست‌نشده (نیاز به ماشین با PyQt6): `QT_QPA_PLATFORM=offscreen python tools/test_fx_accounts_ui.py` و `tools/smoke_test.py`، ظاهر/RTL دیالوگ‌های بکاپ و کارت مصرف، balloon tray روی ویندوز، و ریستور یک بکاپ واقعی اندروید.
- PyInstaller: `cryptography` در requirements هست و چون `fx_backup_ui` → `fx_backup` → `fx_backup_crypto` import می‌شود، خودکار جمع می‌شود؛ در اولین بیلد CI بررسی شود.
- مرحله‌ی ۷ از نظر کد کامل است؛ مرحله‌ی ۸ باید اول smoke/UI تست‌ها را روی PyQt6 اجرا کند.

## Stage 7 — بخش ۹ (کوچک) — وضعیت: کامل (کد)
- `main.py`: ثابت `FX_SAMPLE_MIN_SECONDS = 120` و `MainWindow._fx_last_sample`؛ `on_fx_accounts` اگر کمتر از ۱۲۰ ثانیه از نمونه‌ی قبلی گذشته باشد برمی‌گردد (emitهای پس از refresh/enable/move دیگر JSON نمی‌نویسند). فاصله‌ی ۱۲۰ ثانیه از آستانه‌ی ۱۵ دقیقه‌ی baseline در `FxUsage` خیلی کمتر است، پس مصرف از دست نمی‌رود.
- `py_compile` و `check_i18n.py` OK. PyQt6 در محیط نیست (شبکه بسته)؛ تست Qt همچنان باقی است.

## Stage 7 — بخش ۱۰ (کوچک) — وضعیت: کامل (کد؛ روی Qt واقعی تست‌نشده)
- `fx_accounts_ui.py`: `FxAccountsSheet` حالا `FxAccountsPage` را داخل **`self.scroll` (QScrollArea، شفاف، بدون اسکرول افقی)** می‌گذارد و `setMaximumHeight` = ۹۰٪ ارتفاع قابل‌استفاده‌ی صفحه (حداقل ۴۲۰). `sheet.page` و امضای کلاس تغییری نکرد (`tools/test_fx_accounts_ui.py` همان `FxAccountsSheet(host, br, svc)` را می‌سازد).
- تست‌نشده: ظاهر اسکرول (پس‌زمینه‌ی شفاف روی Sheet گرد، RTL، اندازه‌ی sizeHint اولیه که QScrollArea حدود ۳۶ برابر ارتفاع فونت محدود می‌کند)؛ اگر Sheet خیلی کوتاه باز شد `self.scroll.setMinimumHeight(...)` بدهید. `py_compile`، `check_i18n.py`، `test_fx_accounts.py` OK.

## Stage 7 — بخش ۱۱ (کوچک) — وضعیت: کامل
- `.github/workflows/build.yml` و `main.yml`: مرحله‌ی جدید **«Unit tests (logic)»** قبل از smoke test: `check_i18n.py`, `test_fx_backup_crypto.py`, `test_fx_backup.py`, `test_fx_usage.py`, `test_fx_usage_ui.py`, `test_fx_accounts.py` (شکست = توقف بیلد؛ همه محلی پاس‌اند). smoke test همچنان `continue-on-error` است و در لاگ CI خطاهای UI را نشان می‌دهد (اولین جای تست Qt واقعی). YAML فقط پارس‌شده؛ اجرای واقعی CI تست‌نشده.
- بررسی PyInstaller: ورودی `main.py` است و ایمپورت‌ها دنبال می‌شوند، پس `fx_backup_crypto`/`cryptography` خودکار جمع می‌شود؛ `--exclude-module` ها (QtNetwork/QtSvg/QtQml/tkinter) دست نخورد.

## Stage 7 — بخش ۱۲ (کوچک) — وضعیت: کامل (کد؛ Qt تست‌نشده)
- بازبینی `fx_backup_ui.py` ⇒ یک باگ احتمالی رفع شد: `bridge.result` بین همه‌ی کارت‌ها مشترک است و هر بار باز شدن `FxAccountsSheet` یک `FxBackupCard` جدید به آن وصل می‌کند؛ کارت قدیمیِ هنوز-زنده می‌توانست همان نتیجه را بگیرد (دو دیالوگ ذخیره). حالا `FxBackupCard._pending` (مجموعه‌ی تگ‌های درخواستیِ همین کارت) و متد `_call(tag, block)` وجود دارد و `_on_result` نتیجه‌ی تگ‌های غیرِ‌خودی را نادیده می‌گیرد.
- نکته‌ی UX (دست نخورد): رمز اشتباه در ریستور فقط پیام `fx_backup_wrong` می‌دهد و کاربر باید دوباره «بازگردانی» را بزند؛ اگر خواستید می‌شود `_read` را با `self._blob` دوباره دیالوگ رمز داد.
- `py_compile` و `check_i18n.py` OK.

## Stage 7 — بخش ۱۳ (کوچک) — وضعیت: کامل (کد؛ Qt تست‌نشده)
- `fx_backup_ui.py` (`FxBackupCard._read`): رمز اشتباه در ریستور دیگر جریان را رها نمی‌کند؛ همان دیالوگ رمز (`fx_backup_locked_title`) با متن «`fx_backup_wrong` + `fx_backup_locked_text`» دوباره باز می‌شود تا کاربر رمز را اصلاح کند (لغو = پایان جریان). `fx_backup.read_backup` و کلیدهای i18n بدون تغییر. `py_compile`، `check_i18n.py`، `test_fx_backup.py` OK.
- پایان حلقه: نکته‌ی UX بخش ۱۲ بسته شد. باقی‌مانده‌ی مرحله‌ی ۷ فقط تست‌های نیازمند PyQt6 و بکاپ واقعی اندروید است.

## Stage 7 — بخش ۱۴ (کوچک) — وضعیت: کامل (اجرای تست‌های Qt)
- این بار `pip install PyQt6 cryptography` در محیط ممکن بود و تست‌های Qt که تا الان «تست‌نشده» بودند با `QT_QPA_PLATFORM=offscreen` اجرا شدند: `test_fx_accounts_ui` (ALL OK، با کارت بکاپ/مصرف و Sheet اسکرول‌دار)، `test_fx_signin_ui`، `test_fx_summary_ui`، `test_fx_locations_ui`، `test_fx_usage_ui` ⇒ همه OK؛ `tools/smoke_test.py` ⇒ «UI smoke test OK».
- `FxUsageCard` با داده‌ی نمونه روی Qt واقعی رندر و تصویر بررسی شد: RTL فارسی، چیپ‌های ۷/۳۰ روز، ستون پیک و برچسب‌ها درست. `fx_backup_ui` بدون خطا import می‌شود.
- کدی تغییر نکرد؛ فقط تست/تأیید.
- هنوز تست‌نشده: balloon tray روی ویندوز واقعی، دیالوگ‌های فایل/رمز بکاپ با تعامل دستی، ریستور یک بکاپ واقعی اندروید، اجرای واقعی CI/PyInstaller.
- مرحله‌ی ۸ می‌تواند Qt را در محیط خودش با `pip install PyQt6` نصب و تست کند.

## Stage 7 — بخش ۱۵ (کوچک) — وضعیت: کامل
- فایل جدید **`tools/test_fx_backup_ui.py`** (Qt offscreen، هسته‌ی جعلی، دیالوگ‌های فایل/رمز patch شده؛ fa + en): بکاپ با رمز (تکرار نامساوی ⇒ خطای `fx_backup_pass_rule`، سپس درست) ⇒ فایل `.8vbk` رمزنگاری‌شده که با `fx_backup_crypto.decrypt` به zip اصلی برمی‌گردد؛ ریستور با رمز غلط ⇒ دیالوگ دوباره ⇒ رمز درست ⇒ inspect ⇒ تأیید ⇒ import ⇒ پیام `fx_backup_imported`؛ ریستور zip ساده بدون پرسیدن رمز؛ فایل بی‌ربط ⇒ `fx_backup_not_backup` و هیچ import؛ لغو دیالوگ ⇒ بی‌اثر؛ کارت دوم روی همان bridge نتیجه‌ی کارت اول را نادیده می‌گیرد (`_pending`). سه بار پشت سر هم اجرا شد: **ALL OK**.
- کد برنامه تغییر نکرد. تست‌های `test_fx_accounts_ui`, `test_fx_accounts`, `test_fx_usage`, `test_fx_backup*`, `check_i18n` دوباره OK.
- به CI اضافه **نشد** (مرحله‌ی «Unit tests (logic)» بدون Qt است)؛ اگر خواستید در مرحله‌ی smoke با `QT_QPA_PLATFORM=offscreen` اضافه شود.
- هنوز تست‌نشده: دیالوگ‌های واقعی فایل ویندوز، ریستور بکاپ واقعی اندروید، balloon tray، CI/PyInstaller.

## Stage 7 — بخش ۱۶ (کوچک) — وضعیت: کامل
- `.github/workflows/build.yml` و `main.yml`: مرحله‌ی جدید **«UI tests (Qt, offscreen)»** (بعد از smoke، `continue-on-error: true` ⇒ بیلد را متوقف نمی‌کند): `test_fx_accounts_ui`, `test_fx_backup_ui`, `test_fx_signin_ui`, `test_fx_summary_ui`, `test_fx_locations_ui`. هر پنج تست محلی با PyQt6 پاس‌اند؛ YAML پارس شد؛ اجرای واقعی CI تست‌نشده. اگر در CI پایدار بود، `continue-on-error` را بردارید.

## Stage 7 — بخش ۱۷ (کوچک) — وضعیت: کامل
- **سازگاری رمزنگاری با اندروید حالا اجرایی ثابت شد:** `tools/interop/FxBackupCryptoCli.java` پورت یک‌به‌یک `FxBackupCrypto` کاتلین (همان JCE: `PBKDF2WithHmacSHA256` با ۲۰۰٬۰۰۰ دور/۲۵۶ بیت، `AES/GCM/NoPadding` با تگ ۱۲۸، AAD=MAGIC، قالب `8VPNBK1|salt16|iv12|ct+tag`) و **`tools/test_fx_backup_java_interop.py`**: رمزنگاری Java ⇒ رمزگشایی Python و برعکس، با رمز لاتین/فارسی(با ZWNJ)/یونیکد — **INTEROP OK** (JDK 21). بدون java خودش را skip می‌کند؛ در CI اضافه نشد.
- هنوز تست‌نشده: فایل بکاپ واقعی تولیدشده توسط اپ اندروید (و zip واقعی هسته)، فقط معادل JCE.

## Stage 7 — جمع‌بندی نهایی — وضعیت: کامل
- هر ۶ وظیفه‌ی مرحله‌ی ۷ (بکاپ/ریستور رمزدار سازگار با اندروید، نمودار مصرف QPainter، هشدار کم‌حجم/تغییر اکانت با tray و بدون اسپم، نمونه‌گیری دوره‌ای، i18n، تست واحد) انجام و تست شده‌اند (جزئیات در بخش‌های ۱–۱۷ بالا).
- تست‌های منطقی (check_i18n، crypto، backup، usage، usage_ui، accounts) در آخرین اجرا پاس شدند؛ تست‌های Qt و interop جاوا در بخش‌های ۱۴–۱۷ پاس شده بودند.
- تست‌نشده: بکاپ واقعی تولیدشده توسط اپ اندروید (سازگاری فقط با پورت JCE و تطبیق کد)، balloon tray روی ویندوز واقعی، دیالوگ‌های فایل با تعامل دستی، اجرای واقعی CI/PyInstaller.
- مرحله‌ی ۸: اول `QT_QPA_PLATFORM=offscreen python tools/smoke_test.py` و UI tests را اجرا کند.

## Stage 7 — بخش ۱۸ (کوچک) — وضعیت: کامل
- فایل جدید **`tools/test_fx_main_alert.py`** (Qt offscreen، بدون ساخت پنجره): `MainWindow.on_fx_accounts` با self جعلی — ثبت مصرف، رد شدن نمونه‌ی کمتر از ۱۲۰ ثانیه (`FX_SAMPLE_MIN_SECONDS`)، فقط یک balloon هنگام عبور از آستانه‌ی ۹۰٪ و بدون اسپم، نادیده‌گرفتن حالت غیرفایرفاکسی/غیرمتصل/لیست خالی ⇒ **MAIN ALERT OK**. به مرحله‌ی «UI tests (Qt, offscreen)» در هر دو workflow اضافه شد (YAML پارس شد).
- هنوز تست‌نشده: نمایش واقعی balloon روی ویندوز؛ فقط `showMessage` جعلی بررسی شد.

## Stage 7 — وضعیت نهایی: کامل
- اجرای کامل در پایان: check_i18n، crypto، backup، usage، usage_ui، accounts، accounts_ui، backup_ui، signin_ui، summary_ui، locations_ui، main_alert، `smoke_test.py` و interop جاوا (JDK) ⇒ همه OK؛ `py_compile` OK.
- رفع: `tools/test_fx_backup_ui.py` بعد از «ALL OK» گاهی هنگام خروج مفسر segfault می‌داد (تخریب ویجت/thread در Qt)؛ حالا با `os._exit(0)` پایان می‌یابد و ۸ بار پشت‌سرهم rc=0 داد. کد برنامه تغییر نکرد.
- تست‌نشده: بکاپ واقعی تولیدشده توسط اپ اندروید، balloon tray و دیالوگ‌های فایل روی ویندوز واقعی با تعامل دستی، اجرای واقعی CI/PyInstaller.
- مرحله‌ی ۸: ابتدا `smoke_test.py` و UI testها را روی ماشین ویندوز اجرا کند؛ در صورت امکان یک بکاپ واقعی اندروید را ریستور کند.

## Stage 8 — بخش ۱ (کوچک: نسخه/workflow/check_update) — وضعیت: کامل
- **حذف `.github/workflows/build.yml`**، نگه‌داشتن `main.yml`. دلیل: هر دو `name: Build Windows` و trigger یکسان (`push tags v*` + `workflow_dispatch`) داشتند، یعنی روی هر تگ دو بیلد موازی و دو بار آپلود به همان Release اجرا می‌شد. `main.yml` نسخه‌ی کامل‌تر بود: `APP_VERSION: "8.8"`، `--uac-admin` (برای TUN/route لازم است؛ `installer.iss` هم `PrivilegesRequired=admin` دارد) و پاک‌سازی فایل‌های بلااستفاده‌ی Qt. `build.yml` فقط 1.0.0 و بدون uac-admin بود. چیزی منحصربه‌فرد در آن نبود.
- `main.yml`: مرحله‌ی جدید **«Check version consistency»** بعد از نصب پکیج‌ها: `core.VERSION` باید با `APP_VERSION` برابر باشد و در بیلد تگ‌دار، `tag.lstrip("vV")` هم باید با آن برابر باشد (تگ `v8.8` ↔ `8.8`)؛ ناهماهنگی بیلد را متوقف می‌کند. YAML پارس شد؛ اجرای واقعی CI تست‌نشده.
- `check_update`/`RELEASES_API` (`core.py`): بررسی شد و **نیازی به تغییر نبود**. `RELEASES_API` به `clubapp8/8VPN_Windows/releases/latest` اشاره می‌کند؛ `_ver_parts` پیشوند `v` را برمی‌دارد پس `v8.8` با `VERSION="8.8"` برابر است (نه «جدیدتر»)، و `v8.10 > v8.9` درست مقایسه می‌شود (تست مستقل منطق روی `is_newer`). فایل Setup/Portable بر اساس وجود `setup`/`portable` در نام asset انتخاب می‌شود که با `8VPN-Setup.exe` و `8VPN-Portable.exe` جور است. فرض: ریپوی Release همان `clubapp8/8VPN_Windows` است (اگر ریپو عوض شد، `RELEASES_API` و لینک fallback را هم عوض کنید).
- `installer.iss`: `dist\8VPN\*` را می‌گیرد که شامل `core\fxcore.exe` است (CI در `prepare_core.py` قبل از PyInstaller قرار می‌دهد و `cp -r core dist/8VPN/core`)، و uninstall هم `fxcore.exe` را kill می‌کند. `cryptography` از طریق import-chain جمع می‌شود (پیش‌تر بررسی شده؛ در اولین بیلد CI تأیید شود).
- **باقی‌مانده‌ی مرحله‌ی ۸ (انجام‌نشده):** (۱) README فارسی/انگلیسی (بخش Firefox VPN + جدول کامپوننت‌ها + «غیررسمی و نشان تجاری Mozilla»)؛ (۲) یادداشت لایسنس GPL-3.0 هسته / AGPL-3.0 پروژه در README، About و تنظیمات + کردیت؛ (۳) بازبینی کامل مراحل ۱–۷ (import/کلید i18n/سیگنال/مسیر) و اجرای `compileall`، `smoke_test`، `check_i18n` و همه‌ی تست‌ها با PyQt6؛ (۴) تبدیل HANDOFF به چک‌لیست تست دستی ویندوز؛ (۵) خروجی `8VPN_Windows_final.zip`.

## Stage 8 — بخش ۲ (کوچک: لایسنس/کردیت/README) — وضعیت: کامل (کد؛ Qt تست‌نشده)
- **کشف:** کلیدهای i18n `fx_core_credit`، `fx_credit_title`، `fx_credit_text` از قبل تعریف بودند ولی **هیچ‌جا در UI استفاده نمی‌شدند** (کردیت اصلاً نمایش داده نمی‌شد). اکنون استفاده می‌شوند.
- `main.py` (`build_firefox`): کارت پایانی بخش Firefox در تنظیمات با `fx_credit_title` + `fx_credit_text` + `fx_core_credit` + کلید جدید **`fx_license_note`**. صفحه‌ی About: لیست لینک‌ها `github.com/armanlife/arman-vpn-client` گرفت.
- `i18n.py` (fa/en): `license_text` (About) حالا هسته‌ی Firefox VPN (GPL-3.0)، جداگانه‌بودن `fxcore.exe` در برابر AGPL-3.0 برنامه، و «غیررسمی/نشان تجاری Mozilla» را دارد؛ کلید جدید `fx_license_note`. `check_i18n.py` ⇒ OK، `py_compile` OK.
- `README.md` (EN+FA): بولت Firefox VPN در Features، ردیف «Firefox VPN core» (GPL-3.0) در جدول کامپوننت‌ها، و بخش لایسنس با همان یادداشت‌های اندروید (AGPL پروژه، GPL هسته که از upstream بیلد می‌شود و برنامه‌ی جداگانه است، غیررسمی/Mozilla، سیاست برند Aether).
- تست‌نشده: ظاهر کارت جدید در تنظیمات/About روی Qt واقعی (PyQt6 در این محیط نیست)؛ `smoke_test.py` را در بازبینی اجرا کنید.
- **باقی‌مانده‌ی مرحله‌ی ۸:** بازبینی کامل مراحل ۱–۷ (import/کلید i18n/سیگنال/مسیر) + اجرای `compileall`، `smoke_test`، همه‌ی تست‌ها با PyQt6؛ بازبینی spec/`installer.iss`؛ تبدیل HANDOFF به چک‌لیست تست دستی ویندوز؛ خروجی `8VPN_Windows_final.zip`.

## Stage 8 — بخش ۳ (کوچک: بازبینی ایستا بخش اول) — وضعیت: کامل
- بازبینی ایستا (AST) روی همه‌ی `*.py`: **هیچ نام تعریف‌نشده/import گمشده‌ای نیست** (فقط `__file__` در core.py که درست است). `compileall` OK.
- سیگنال‌ها: همه‌ی سیگنال‌های `core.py`/`main.py` وصل‌اند. سیگنال‌های `FxBridge` (`busy`، `sign_in`، ...) عمداً دینامیک‌اند (`emit(name,*args)` ⇒ `getattr`)؛ `busy` فعلاً کسی به آن وصل نیست (بی‌ضرر).
- i18n: `check_i18n.py` ⇒ OK (en=fa=343 کلید). کلیدهای دینامیک (`fx_mode_*_hint`، `fx_ping_*`) در هر دو زبان موجودند.
- **رفع:** `fx_core_failed` تعریف بود ولی استفاده نمی‌شد. `core.py` (حلقه‌ی اتصال، پایان تلاش اول): برای مسیرهای `firefox`/`aether_firefox` به‌جای `connect_failed` عمومی، `fx_core_failed` emit می‌شود. `on_message` در main.py همین کلید را با `L()` نشان می‌دهد.
- هنوز بدون UI (INFO در check_i18n، ۲۷ کلید): `fx_noacc_title/text`، `fx_http_note`، `fx_fallback_note`، `fx_multi_note`، `fx_one_account_note`، `fx_account_on/off` و … ؛ بیشترشان متن‌های کمکی اختیاری‌اند. کاندیدای مفید برای مرحله‌ی بعد: `fx_fallback_note` زیر سوییچ fallback و `fx_http_note` در تنظیمات proxy/share.
- باقی‌مانده: اجرای `smoke_test`/تست‌های Qt با PyQt6، spec/`installer.iss` بازبینی نهایی، چک‌لیست تست دستی، `8VPN_Windows_final.zip`.

## Stage 8 — بخش ۴ (کوچک: اجرای تست‌ها + چک‌لیست دستی) — وضعیت: کامل (تست‌های Qt اجرا نشد)
- `compileall` OK؛ `check_i18n` OK؛ بدون Qt همه OK: `test_fx_accounts`, `test_fx_backup`, `test_fx_backup_crypto`, `test_fx_usage`, `test_fx_usage_ui`(geometry), `test_fxcore`.
- **اجرا نشد (PyQt6 در این محیط قابل نصب نیست):** `smoke_test`, `test_fx_accounts_ui`, `test_fx_backup_ui`, `test_fx_chain`, `test_fx_locations_ui`, `test_fx_main_alert`, `test_fx_signin_ui`, `test_fx_summary_ui`, `test_fx_wait`. روی ماشینی با PyQt6: `QT_QPA_PLATFORM=offscreen python tools/smoke_test.py` و بقیه.
- هنوز باقی: بازبینی spec PyInstaller (`fxcore.exe`/`cryptography`) با بیلد واقعی CI.

## Stage 8 — بخش ۵ (کوچک: بازبینی ایستای PyInstaller/installer/fxcore) — وضعیت: کامل (بدون تغییر کد)
- **fxcore.exe:** زنجیره‌ی کامل است: job `fxcore` (cross-build Go، چک MZ + sha256) ⇒ artifact ⇒ `tools/prepare_core.py` (`place_fxcore`، بررسی sha256) ⇒ `core/fxcore.exe` ⇒ پوشه‌ای: `cp -r core dist/8VPN/core` ⇒ `installer.iss` (`dist\\8VPN\\*` recursive) و portable: `--add-data "core;core"`. `core.py` مسیر را با `CORE_DIR` (کنار exe یا `_MEIPASS`) پیدا می‌کند؛ `fxcore.exe` در `CORE_PROCS`/`HELPER_PROCS` است و uninstall هم آن را kill می‌کند.
- **cryptography:** در `requirements.txt` (`>=42`) هست و فقط از `fx_backup_crypto.py` ⇐ `fx_backup.py` ایمپورت می‌شود (import ایستا در سطح ماژول)، پس تحلیل PyInstaller و hook رسمی آن را جمع می‌کنند؛ `--hidden-import` لازم نیست. exclude‌ها (`QtNetwork/QtSvg/QtQml/tkinter`) با آن تداخلی ندارند.
- **system proxy:** `set_system_proxy` فقط یک‌بار پشتیبان می‌گیرد (`proxy_backup.json`)، `restore_system_proxy` در قطع اتصال، خروج و **شروع برنامه** (برای کرش) صدا زده می‌شود (`main.py` ~1626/1674/1685، `core.py` ~2561).
- **کم‌اهمیت/مشکوک:** اگر برنامه کرش کند و کاربر قبل از اجرای دوباره، برنامه را uninstall کند، پراکسی ویندوز می‌ماند (uninstaller ریستور نمی‌کند). رفع اختیاری: یک `[UninstallRun]` یا کد Pascal که `ProxyEnable=0` بگذارد. انجام نشد چون ریسک بازنویسی تنظیمات کاربر دارد.
- مرحله‌ی «Unit tests (logic)» در CI شامل `test_fxcore.py` و `test_fx_chain.py` نیست (نیاز به Go/Qt)؛ عمداً.
- تنها چیز باقی: تأیید با اجرای واقعی CI (خروجی `8VPN-Setup.exe` شامل `core\\fxcore.exe` و `cryptography`).

## Stage 8 — بخش ۶ (کوچک: وصل‌کردن متن‌های راهنمای بی‌استفاده) — وضعیت: کامل (Qt تست‌نشده)
- `main.py` (`build_firefox`): زیر سوییچ fallback حالا `fx_fallback_note` (توضیح کامل‌تر) نشان داده می‌شود (جای `fx_fallback_hint`)، و زیر کارت انتقال/fallback یک hint با `fx_http_note` (پورت SOCKS به کلاینت HTTP هم جواب می‌دهد؛ پورت‌های مجاز Mozilla).
- `fx_accounts_ui.py`: زیر hint آستانه، `fx_multi_note` (اکانت بعدی وقتی حجم تمام شود).
- `fx_fallback_hint` اکنون بی‌استفاده است (فقط INFO در check_i18n)؛ حذفش لازم نیست. `py_compile`، `check_i18n`، `test_fx_accounts` OK؛ ظاهر روی Qt واقعی تست‌نشده (`smoke_test.py` را اجرا کنید؛ ممکن است عرض/اسکرول صفحه‌ی Firefox عوض شده باشد).

## Stage 8 — بخش ۷ (کوچک: وضعیت خالی/تک‌اکانت در صفحه‌ی اکانت‌ها) — وضعیت: کامل (Qt تست‌نشده)
- `fx_accounts_ui.py` (`FxAccountsPage`): ویجت‌های جدید `self.noacc` (متن `fx_noacc_text`، فقط وقتی اکانتی نیست) و `self.note` (متن `fx_multi_note` برای ≥۲ اکانت، `fx_one_account_note` برای یک اکانت، مخفی وقتی صفر). به‌روزرسانی در `set_accounts`.
- `py_compile`، `check_i18n` (OK)، `test_fx_accounts` OK. `test_fx_accounts_ui` و `smoke_test` اجرا نشد (PyQt6 نیست).
- هنوز بدون UI: `fx_noacc_title`، `fx_account_on/off`، `fx_alert_*`، `fx_status_*` و … (اختیاری؛ جایگزین‌های معادل در UI موجود است).

## Stage 8 — بخش ۸ (کوچک: مقایسه‌ی ایستای بکاپ با اندروید) — وضعیت: کامل (بدون تغییر کد)
- `fx_backup_crypto.py` ↔ `FxBackupCrypto` (FirefoxBrowser.kt) خط‌به‌خط مقایسه شد: MAGIC `8VPNBK1`، salt 16، iv 12، ۲۰۰٬۰۰۰ دور PBKDF2-SHA256/۲۵۶ بیت، AES-GCM با AAD=MAGIC، شرط `is_encrypted` (طول > ۷+۱۶+۱۲+۱۶) و `is_zip` ('PK') یکسان است.
- UI/قواعد: بدون trim روی رمز و حداقل ۶ نویسه در هر دو؛ نام فایل `8VPN-accounts-<روز>` با پسوند `.zip` (بدون رمز) یا `.8vbk`؛ ریستور هر دو را می‌پذیرد. تفاوت بی‌اهمیت: اندروید طول رمز را به UTF-16 و پایتون به code point می‌شمارد (فقط برای نویسه‌های خارج از BMP مثل ایموجی).
- محتوای zip را خود هسته می‌سازد: `fx_accounts.py`/`core.py` از `GET /backup` و ورودی `{"data": base64}` استفاده می‌کنند و `fxcore/main.go` همان هسته‌ی upstream اندروید را دور می‌زند (کلمه‌ی backup در main.go نیست چون روت‌ها از پکیج upstream می‌آیند). پس قالب zip با اندروید یکی است؛ تأیید نهایی فقط با فایل واقعی اندروید ممکن است (هنوز تست‌نشده).

## Stage 8 — بخش ۹ (کوچک: پاک‌سازی پراکسی هنگام uninstall) — وضعیت: کامل (کامپایل Inno تست‌نشده)
- بازبینی مجدد: `compileall`، `check_i18n` (OK)، و تست‌های بدون Qt (`accounts`, `backup`, `backup_crypto`, `usage`, `fxcore`) و interop جاوا ⇒ همه OK. تست‌های Qt اجرا نشد (PyQt6 نیست).
- `installer.iss`: بخش `[Code]` با `CurUninstallStepChanged(usPostUninstall)`: اگر `ProxyServer` لوپ‌بک (`127.0.0.1:`/`localhost:`) باشد و `ProxyEnable=1`، آن را `0` می‌کند؛ پراکسی غیرمحلیِ کاربر دست‌نخورده می‌ماند. این مورد «کم‌اهمیت/مشکوک» بخش ۵ را می‌بندد. تأیید با بیلد واقعی Inno و تست دستی (کرش در حالت Proxy-only ⇒ uninstall) لازم است؛ به چک‌لیست اضافه شد.

## Stage 8 — بخش ۱۰ (کوچک: tooltip سوییچ اکانت) — وضعیت: کامل (Qt تست‌نشده)
- `fx_accounts_ui.py` (ردیف اکانت): روی سوییچ فعال/غیرفعال، tooltip با `fx_account_on` / `fx_account_off` (با تغییر سوییچ هم به‌روز می‌شود). `py_compile`، `check_i18n`، `test_fx_accounts` OK؛ `test_fx_accounts_ui` اجرا نشد (PyQt6 نیست).

## Stage 8 — بخش ۱۱ (کوچک: عنوان وضعیت خالی) — وضعیت: کامل (Qt تست‌نشده)
- `fx_accounts_ui.py`: ویجت `self.noacc_title` (`fx_noacc_title`) بالای `fx_noacc_text`، هم‌زمان با آن در `set_accounts` نمایش/مخفی می‌شود. `py_compile`، `check_i18n`، `test_fx_accounts` OK؛ UI تست‌نشده.

## چک‌لیست تست دستی ویندوز (روی ماشین واقعی، با دسترسی Admin)
**آماده‌سازی:** نصب با `8VPN-Setup.exe`؛ بررسی وجود `core\fxcore.exe`؛ داده در `%APPDATA%\8VPN\firefox`؛ About نسخه‌ی 8.8 و یادداشت لایسنس.
- [ ] **ورود/اکانت:** افزودن اکانت با ایمیل/رمز (مراحل `need_*`)؛ لینک `accounts.firefox.com` کار کند؛ تغییر اکانت و حذف.
- [ ] **اتصال firefox:** انتخاب لوکیشن (و auto)؛ اتصال موفق؛ IP خروجی عوض شود؛ پیام خطا در شکست = `fx_core_failed`.
- [ ] **aether_firefox:** اتصال زنجیره‌ای؛ IP خروجی لوکیشن فایرفاکس؛ HTTP محلی Aether برای این مسیر غیرفعال.
- [ ] **fallback:** قطع کردن عمدی لوکیشن/اکانت اول ⇒ سوییچ خودکار به بعدی؛ بدون حلقه‌ی بی‌پایان.
- [ ] **Proxy-only:** رجیستری WinINET روی `socks=127.0.0.1:PORT`؛ مرورگر ترافیک را از پراکسی بفرستد؛ gateway/HTTP محلی (اگر هست) به `exit_port` وصل شود.
- [ ] **TUN:** اتصال بدون حلقه‌ی مسیر (ترافیک خود fxcore از TUN رد نشود)؛ DNS لیک نکند؛ سرعت عادی.
- [ ] **قطع اتصال:** Disconnect ⇒ system proxy به حالت قبل برگردد (بررسی Internet Options)؛ بستن اپ با Task Manager/ریستارت ⇒ پراکسی گیر نکند؛ `fxcore.exe` بسته شود.
- [ ] **بکاپ/ریستور:** بکاپ با رمز ⇒ `.8vbk`؛ ریستور با رمز غلط ⇒ خطا، رمز درست ⇒ موفق؛ **ریستور بکاپ واقعی اندروید** و برعکس (ریستور بکاپ ویندوز در اندروید)؛ فایل نامعتبر رد شود.
- [ ] **مصرف:** نمودار ۷/۳۰ روزه، RTL فارسی، ثبت نمونه‌ی دوره‌ای.
- [ ] **هشدار:** عبور از ۹۰٪ حجم ⇒ فقط یک balloon tray (بدون اسپم)؛ هشدار تغییر اکانت.
- [ ] **آپدیت:** `check_update` با تگ `v8.8` ⇒ «جدیدتر نیست»؛ با ریلیز بالاتر Setup/Portable درست انتخاب شود.
- [ ] **CI:** اولین بیلد تگ‌دار سبز؛ مرحله‌ی Check version consistency؛ UI tests (Qt) پایدار ⇒ `continue-on-error` حذف شود؛ خروجی PyInstaller شامل `cryptography` باشد.
- [ ] **Uninstall بعد از کرش:** در حالت Proxy-only برنامه را با Task Manager ببندید، سپس uninstall کنید ⇒ Internet Options نباید به `127.0.0.1` اشاره کند؛ با یک پراکسی غیرمحلی دلخواه نباید تغییر کند.
