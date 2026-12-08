"""Interop of fx_backup_crypto with a Java port of Android's FxBackupCrypto (FirefoxBrowser.kt), both directions.
Same JCE calls as the Kotlin code (PBKDF2WithHmacSHA256, AES/GCM/NoPadding, AAD=MAGIC). Needs JDK 11+ (skips without java)."""
import os, shutil, subprocess, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import fx_backup_crypto as bc

JAVA = shutil.which("java")
if not JAVA:
    print("SKIP: java not found"); sys.exit(0)
CLI = os.path.join(os.path.dirname(__file__), "interop", "FxBackupCryptoCli.java")
d = tempfile.mkdtemp()
P = lambda n: os.path.join(d, n)
W = lambda n, b: open(P(n), "wb").write(b)
zipb = b"PK\x03\x04" + os.urandom(5000)
for pw in ["secret1", "رمز‌عبور۱۲۳", "p@ss wörd✓"]:
    W("pw", pw.encode("utf-8")); W("plain", zipb)
    subprocess.run([JAVA, CLI, "enc", P("pw"), P("plain"), P("j.enc")], check=True)
    assert bc.decrypt(open(P("j.enc"), "rb").read(), pw) == zipb, ("java->py", pw)
    W("p.enc", bc.encrypt(zipb, pw))
    subprocess.run([JAVA, CLI, "dec", P("pw"), P("p.enc"), P("back")], check=True)
    assert open(P("back"), "rb").read() == zipb, ("py->java", pw)
print("INTEROP OK")
