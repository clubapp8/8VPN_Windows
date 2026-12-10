<div align="center">

# 8 VPN for Windows and Linux

**A small, light and fast desktop VPN / proxy client built on the Aether core**

English · [فارسی](#-فارسی)

[Releases](https://github.com/clubapp8/8vpn/releases) · [Android version](https://github.com/clubapp8/8vpn) · [Telegram](https://t.me/Clubapp8)

</div>

---

## English

<p align="center">
  <img src="screenshots/home.png" width="260" alt="Home">
  <img src="screenshots/settings.png" width="260" alt="Settings">
  <img src="screenshots/about.png" width="260" alt="About">
</p>

### About
8 VPN is the Windows and Linux version of the [8vpn Android app](https://github.com/clubapp8/8vpn). It wraps the **Aether** core in a clean, compact interface with one big connect button, live statistics and every route and protocol the core offers.

### Download
Ready-made builds are in the **[Releases](https://github.com/clubapp8/8vpn/releases)** section. Download, run, connect. Nothing else is needed.

- **Windows:** installer (`8VPN-Setup.exe`), portable (`8VPN-Portable.exe`) or zip.
- **Linux (x86-64):** `8vpn_<version>_amd64.deb` (Debian, Ubuntu, Mint...) or `8VPN-Linux-x64.tar.gz` (any distribution: extract and run `./8VPN`, or run `./install.sh` to install it to `/opt/8VPN` with a menu entry and the `8vpn` command).

### Features
- **Two modes**
  - **VPN mode**: all apps on the computer go through the tunnel (needs administrator rights).
  - **Proxy only**: sets the Windows system proxy, no virtual network adapter.
- **Routes**: Aether, Aether → Psiphon, Aether → Tor, Psiphon only, Psiphon → Aether, Tor only, Tor → Aether
- **Firefox VPN** (new in 8.8): a fourth core. Sign in with your own free Firefox Account (email and password directly in the app; the app also links to <https://accounts.firefox.com> for making one). Server: Auto, Fast or a country you choose. It runs alone (**Firefox**) or behind Aether (**Aether → Firefox**, HTTP/2). Several accounts, usage chart with low-data alerts, and encrypted backup/restore compatible with the Android app. In Proxy-only mode the Windows system proxy is set to the core's SOCKS5 port.
- **Protocols**: WireGuard, MASQUE (HTTP/3 or HTTP/2), WARP-in-MASQUE (Gool), WARP-in-WARP (Gool classic), MASQUE-in-MASQUE
- **Psiphon**: choose the exit country from a list with flags; Auto or CDN mode. The flag of the exit country is shown next to the connection status.
- **Tor**: bridges Auto / Always / Never / **Custom** (paste your own obfs4 / webtunnel / plain bridge lines, or get them from the Telegram bot)
- **Share on one address**: one address + one port (SOCKS5 and HTTP together) that carries the final output of the connected mode (Aether, Psiphon or Tor) to other devices; a coloured box shows every address you can connect to
- **TUN stack**: `mixed` (system TCP + gVisor UDP) by default, the fastest on Windows
- Live **ping**, ping test, **exit IP and country**, download and upload rate, link speed test, connection timer
- **Smart reconnect** when the core stops or pings fail, and a **Rescan** button to find a new gateway
- Frees a busy port automatically when connecting (can be turned off in Settings)
- Persian (right-to-left) and English, dark and light themes, tray icon
- Options: launch with Windows, connect on launch, start minimized, close button hides to tray, custom SOCKS port and extra core flags

### How it works
```
VPN mode   : apps → Wintun adapter (sing-box) → SOCKS5 127.0.0.1:1819 → Aether → Internet
Proxy mode : Windows system proxy → Aether HTTP 127.0.0.1:1822 → Internet
```

### Cores and components
| Component | What it does here | Link |
|---|---|---|
| **Aether** (built from [clubapp8/8_Aether](https://github.com/clubapp8/8_Aether) `main`, the same core as the Android app; based on CluvexStudio/Aether) | The main core: WARP / WireGuard / MASQUE tunnels, SOCKS5 and HTTP proxy, Psiphon and Tor routes | https://github.com/CluvexStudio/Aether |
| **sing-box** (1.13.21) | Creates the TUN device and routes all system traffic into Aether in VPN mode | https://github.com/SagerNet/sing-box |
| **Wintun** (0.14.1) | Virtual network adapter driver for Windows | https://www.wintun.net |
| **Psiphon tunnel core** | Circumvention transport used by the Psiphon routes | https://github.com/Psiphon-Labs/psiphon-tunnel-core |
| **Lyrebird** | Tor pluggable transport used by the Tor routes | https://gitlab.torproject.org/tpo/anti-censorship/pluggable-transports/lyrebird |
| **Tor Project** | Tor network | https://www.torproject.org |
| **Firefox VPN core** (arman-vpn-client by armanlife, GPL-3.0; uses Mozilla's servers) | The Firefox VPN route (`fxcore.exe`, built from upstream by the workflow); sign in with your own Firefox Account | https://github.com/armanlife/arman-vpn-client |
| **Python and PyQt6** | The application and its interface | https://www.riverbankcomputing.com/software/pyqt/ |

### Requirements
- Windows, 64-bit. Administrator permission for VPN mode (the program asks for it when it starts).
- Linux, 64-bit (glibc 2.35 or newer, e.g. Ubuntu 22.04+, Debian 12+, Fedora 36+) with X11 or Wayland. The `.deb` installs the Qt libraries it needs as recommended packages (`libxcb-cursor0`, `libxkbcommon-x11-0`, `libegl1`, `libgl1`); on other distributions install the same libraries.

### Linux notes
- **VPN mode** needs the right to create a TUN adapter. The `.deb` and `install.sh` give `sing-box` that right once (`setcap cap_net_admin,cap_net_raw,cap_net_bind_service+ep /opt/8VPN/core/sing-box`), so the app itself always runs as your normal user. When you run the tar.gz in place, the app asks once through polkit (`pkexec`, needs `libcap2-bin` and polkit) the first time you connect in VPN mode. Running the whole app with `sudo` also works.
- **Proxy mode** sets the system proxy through GNOME (`gsettings`) or KDE (`kwriteconfig`) and puts your old settings back when you disconnect. Programs that ignore the desktop proxy (most command-line tools) can use `127.0.0.1:1822` (HTTP) or `127.0.0.1:1819` (SOCKS5) directly.
- Settings and logs are in `~/.config/8VPN`. *Launch at startup* writes `~/.config/autostart/8VPN.desktop`. *Keep awake* uses `systemd-inhibit`.
- *Split tunnel* names are process names without a path (`firefox`, `telegram-desktop`).
- The window tray icon needs a tray on your desktop (GNOME needs the AppIndicator extension); without one, closing the window quits the app.
- Build: `.github/workflows/linux.yml` (Ubuntu 22.04). Local run from source: `pip install -r requirements.txt`, put the Linux cores in `core/` (`TARGET_OS=linux python tools/prepare_core.py` does it after the workflow artifacts are in place), then `python main.py`.

### Links
- Android version: https://github.com/clubapp8/8vpn
- Telegram channel: https://t.me/Clubapp8

### License and credits
8 VPN is free software released under the **GNU AGPL-3.0** (see [LICENSE](LICENSE)). It is built on top of the projects listed above. Thank you to all of their authors and contributors.

- Aether is AGPL-3.0, so this project is AGPL-3.0 too.
- The Firefox VPN core (arman-vpn-client by armanlife) is **GPL-3.0**. It is downloaded and built from upstream by the workflow and runs as a separate program (`fxcore.exe`); only its small runner (`fxcore/main.go`) is in this repository. It is credited in the app under Settings → Firefox VPN and About.
- Firefox VPN is an **unofficial** client. Firefox and Mozilla are trademarks of Mozilla; 8 VPN is not made or endorsed by Mozilla. Use only accounts you are allowed to use and follow Mozilla's terms.
- Aether's trademark policy asks derivative products to use their own name and branding, so the app is named **8 VPN** and the core is only credited.

---

<div dir="rtl" align="right">

## 🇮🇷 فارسی

<p align="center">
  <img src="screenshots/home.png" width="260" alt="Home">
  <img src="screenshots/settings.png" width="260" alt="Settings">
  <img src="screenshots/about.png" width="260" alt="About">
</p>

### درباره‌ی برنامه
۸ وی‌پی‌ان نسخه‌ی ویندوز و لینوکس [برنامه‌ی اندروید 8vpn](https://github.com/clubapp8/8vpn) است. هسته‌ی **Aether** را در یک رابط ساده و جمع‌وجور با یک دکمه‌ی بزرگ اتصال، آمار زنده و همه‌ی مسیرها و پروتکل‌های هسته در اختیار شما می‌گذارد.

### دانلود
نسخه‌های آماده در بخش **[Releases](https://github.com/clubapp8/8vpn/releases)** هستند. دانلود کنید، اجرا کنید و وصل شوید. به هیچ کار دیگری نیاز نیست.

- **ویندوز:** نصب‌کننده (`8VPN-Setup.exe`)، پرتابل (`8VPN-Portable.exe`) یا فایل zip.
- **لینوکس (x86-64):** `8vpn_<version>_amd64.deb` (Debian، Ubuntu، Mint و ...) یا `8VPN-Linux-x64.tar.gz` (هر توزیعی: باز کنید و `./8VPN` را اجرا کنید، یا با `./install.sh` در `/opt/8VPN` نصب کنید تا در منو هم بیاید).

### امکانات
- **دو حالت**
  - **حالت VPN**: همه‌ی برنامه‌های کامپیوتر از تونل عبور می‌کنند (نیاز به دسترسی ادمین).
  - **فقط پروکسی**: پروکسی سیستم ویندوز را تنظیم می‌کند و کارت شبکه‌ی مجازی نمی‌سازد.
- **مسیرها**: Aether، Aether → Psiphon، Aether → Tor، فقط Psiphon، Psiphon → Aether، فقط Tor، Tor → Aether
- **Firefox VPN** (جدید در ۸.۸): هسته‌ی چهارم. با اکانت رایگان Firefox خودتان وارد می‌شوید (ایمیل و رمز مستقیم در خود برنامه؛ برای ساختن اکانت هم به <https://accounts.firefox.com> لینک داده می‌شود). سرور: خودکار، سریع یا کشور انتخابی. هم تنها (**Firefox**) و هم پشت Aether (**Aether ← Firefox**، HTTP/2). چند اکانت، نمودار مصرف با هشدار کم‌حجم، و بکاپ/ریستور رمزنگاری‌شده سازگار با نسخه‌ی اندروید. در حالت Proxy-only پروکسی سیستم ویندوز روی پورت SOCKS5 هسته تنظیم می‌شود.
- **پروتکل‌ها**: WireGuard، MASQUE (با HTTP/3 یا HTTP/2)، WARP-in-MASQUE (Gool)، WARP-in-WARP (Gool classic)، MASQUE-in-MASQUE
- **سایفون**: انتخاب کشور خروجی از یک فهرست پرچم‌دار، حالت Auto یا CDN. پرچم کشور خروجی کنار وضعیت اتصال نمایش داده می‌شود.
- **تور**: پل‌ها (Bridges) در حالت Auto / Always / Never / **سفارشی** (بریج‌های obfs4 / webtunnel / ساده را بچسبانید یا از ربات تلگرام بگیرید)
- **اشتراک روی یک آدرس**: یک آدرس و یک پورت (SOCKS5 و HTTP با هم) که خروجی نهایی حالت متصل‌شده (Aether، Psiphon یا Tor) را به دستگاه‌های دیگر می‌دهد؛ یک کادر رنگی همه‌ی آدرس‌های قابل اتصال را نشان می‌دهد
- **استک TUN**: به‌طور پیش‌فرض `mixed` (TCP سیستم + UDP گی‌ویزور)، سریع‌ترین حالت در ویندوز
- **پینگ** زنده، تست پینگ، **آی‌پی و کشور خروجی**، سرعت دانلود و آپلود، تست سرعت لینک، زمان‌سنج اتصال
- **اتصال مجدد هوشمند** هنگام از کار افتادن هسته یا بالا رفتن پینگ، و دکمه‌ی **Rescan** برای پیدا کردن گیت‌وی جدید
- آزاد کردن خودکار پورت اشغال‌شده هنگام اتصال (در تنظیمات قابل خاموش کردن است)
- فارسی (راست‌به‌چپ) و انگلیسی، تم تیره و روشن، آیکون در سینی سیستم
- گزینه‌ها: اجرا همراه ویندوز، اتصال خودکار هنگام اجرا، شروع به‌صورت کوچک‌شده، مخفی شدن در سینی با دکمه‌ی بستن، تغییر پورت SOCKS و فلگ‌های اضافه‌ی هسته

### نحوه‌ی کار
```
VPN mode   : apps → Wintun adapter (sing-box) → SOCKS5 127.0.0.1:1819 → Aether → Internet
Proxy mode : Windows system proxy → Aether HTTP 127.0.0.1:1822 → Internet
```

### هسته‌ها و اجزای استفاده‌شده
| جزء | نقش در برنامه | لینک |
|---|---|---|
| **Aether** (ساخته‌شده از [clubapp8/8_Aether](https://github.com/clubapp8/8_Aether) شاخه‌ی `main`، همان هسته‌ی نسخه‌ی اندروید) | هسته‌ی اصلی: تونل‌های WARP / WireGuard / MASQUE، پروکسی SOCKS5 و HTTP، مسیرهای Psiphon و Tor | https://github.com/CluvexStudio/Aether |
| **sing-box** (نسخه‌ی 1.13.21) | در حالت VPN دستگاه TUN را می‌سازد و کل ترافیک سیستم را به Aether می‌فرستد | https://github.com/SagerNet/sing-box |
| **Wintun** (نسخه‌ی 0.14.1) | درایور کارت شبکه‌ی مجازی ویندوز | https://www.wintun.net |
| **Psiphon tunnel core** | ترنسپورت دورزدن فیلترینگ برای مسیرهای Psiphon | https://github.com/Psiphon-Labs/psiphon-tunnel-core |
| **Lyrebird** | ترنسپورت Pluggable تور برای مسیرهای Tor | https://gitlab.torproject.org/tpo/anti-censorship/pluggable-transports/lyrebird |
| **Tor Project** | شبکه‌ی تور | https://www.torproject.org |
| **هسته‌ی Firefox VPN** (arman-vpn-client از armanlife، GPL-3.0؛ با سرورهای Mozilla) | مسیر Firefox VPN (`fxcore.exe`، ساخته‌شده از سورس اصلی توسط workflow)؛ با اکانت Firefox خودتان وارد می‌شوید | https://github.com/armanlife/arman-vpn-client |
| **Python و PyQt6** | خود برنامه و رابط کاربری | https://www.riverbankcomputing.com/software/pyqt/ |

### پیش‌نیازها
- ویندوز ۶۴ بیتی. دسترسی ادمین برای حالت VPN (برنامه هنگام اجرا آن را درخواست می‌کند).
- لینوکس ۶۴ بیتی (glibc نسخه‌ی ۲٫۳۵ یا بالاتر؛ مثلاً Ubuntu 22.04 به بعد، Debian 12 به بعد) با X11 یا Wayland. بسته‌ی `.deb` کتابخانه‌های Qt لازم را پیشنهادی نصب می‌کند؛ روی توزیع‌های دیگر همان کتابخانه‌ها (`libxcb-cursor0`، `libxkbcommon-x11-0`، `libegl1`، `libgl1`) را نصب کنید.

### نکته‌های لینوکس
- **حالت VPN** به اجازه‌ی ساختن کارت شبکه‌ی TUN نیاز دارد. بسته‌ی `.deb` و `install.sh` یک بار این اجازه را به `sing-box` می‌دهند، پس خود برنامه همیشه با کاربر عادی اجرا می‌شود. اگر نسخه‌ی tar.gz را همان‌جا اجرا کنید، بار اول که در حالت VPN وصل می‌شوید برنامه یک بار از طریق polkit (`pkexec`) رمز می‌خواهد (به `libcap2-bin` و polkit نیاز دارد). اجرای کل برنامه با `sudo` هم کار می‌کند.
- **حالت پروکسی** پروکسی سیستم را از طریق GNOME (`gsettings`) یا KDE (`kwriteconfig`) تنظیم می‌کند و هنگام قطع اتصال تنظیمات قبلی را برمی‌گرداند. برنامه‌هایی که پروکسی دسکتاپ را نمی‌خوانند (بیشتر ابزارهای ترمینال) می‌توانند مستقیم از `127.0.0.1:1822` (HTTP) یا `127.0.0.1:1819` (SOCKS5) استفاده کنند.
- تنظیمات و لاگ‌ها در `~/.config/8VPN` هستند. گزینه‌ی «اجرا همراه روشن شدن سیستم» فایل `~/.config/autostart/8VPN.desktop` را می‌سازد.
- نام برنامه‌ها در تونل تفکیکی بدون مسیر و پسوند نوشته می‌شود (`firefox`، `telegram-desktop`).
- آیکن سینی سیستم به سینی دسکتاپ نیاز دارد (در GNOME افزونه‌ی AppIndicator)؛ بدون آن بستن پنجره برنامه را کامل می‌بندد.

### لینک‌ها
- نسخه‌ی اندروید: https://github.com/clubapp8/8vpn
- کانال تلگرام: https://t.me/Clubapp8

### مجوز و سپاس
۸ وی‌پی‌ان نرم‌افزار آزاد و تحت مجوز **GNU AGPL-3.0** است (فایل [LICENSE](LICENSE) را ببینید). این برنامه روی پروژه‌های بالا ساخته شده است. از همه‌ی سازندگان و مشارکت‌کنندگان آن‌ها سپاسگزاریم.

- Aether تحت AGPL-3.0 است، پس این پروژه هم AGPL-3.0 است.
- هسته‌ی Firefox VPN (arman-vpn-client از armanlife) تحت **GPL-3.0** است. workflow آن را از مخزن اصلی دانلود و بیلد می‌کند و به‌صورت برنامه‌ی جداگانه (`fxcore.exe`) اجرا می‌شود؛ فقط اجراکننده‌ی کوچک آن (`fxcore/main.go`) در این مخزن است. در برنامه، در تنظیمات ← Firefox VPN و About از آن یاد شده است.
- Firefox VPN یک کلاینت **غیررسمی** است. Firefox و Mozilla علامت تجاری Mozilla هستند و 8 VPN را Mozilla نساخته و تأیید نکرده است. فقط از اکانت‌هایی استفاده کنید که اجازه‌ی استفاده از آن‌ها را دارید و از شرایط Mozilla پیروی کنید.
- سیاست علامت تجاری Aether از محصولات مشتق می‌خواهد نام و برند خودشان را داشته باشند؛ برای همین برنامه 8 VPN نام دارد و هسته فقط کردیت شده است.

</div>
