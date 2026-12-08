"""Firefox-account backup / restore logic (stage 7), no Qt. Android: FirefoxUi.kt + FxBackupCrypto.

Export:  data = make_backup(core, password)      -> BackupFile(ok, data, name, error_key)
Restore: r = read_backup(blob, password=None)    -> BackupRead(status, zip_bytes)
           status "need_password" -> ask, call again with the password; "wrong_password"; "not_backup"
         peek = core.backup_inspect(r.zip)  (accounts inside)  ->  restore_backup(core, r.zip) -> FxBackupDone
Empty password = plain zip (the core's own format, `.zip`); otherwise encrypted `.8vbk` (min 6 chars).
error_key values are i18n keys (fx_backup_failed / fx_backup_read_failed / fx_backup_not_backup /
fx_backup_wrong / fx_acc_err_unreachable).
"""
from datetime import datetime

import fx_backup_crypto as C

EXT_ENC, EXT_ZIP = ".8vbk", ".zip"


class BackupFile:
    def __init__(self, ok=False, data=b"", name="", error_key=""):
        self.ok, self.data, self.name, self.error_key = ok, data, name, error_key


class BackupRead:
    """status: plain | decrypted | need_password | wrong_password | not_backup."""
    def __init__(self, status: str, zip_bytes: bytes = b""):
        self.status, self.zip = status, zip_bytes

    @property
    def ready(self) -> bool:
        return self.status in ("plain", "decrypted")


def password_ok(password: str, repeat: str) -> bool:
    """Same rule as Android: empty (plain backup) or >= 6 chars and both entries equal."""
    return password == "" or (len(password) >= C.MIN_PASSWORD and password == repeat)


def file_name(password: str, today=None) -> str:
    day = (today or datetime.now()).strftime("%Y%m%d")
    return f"8VPN-accounts-{day}" + (EXT_ZIP if not password else EXT_ENC)


def make_backup(core, password: str = "", today=None) -> BackupFile:
    if password and len(password) < C.MIN_PASSWORD:
        return BackupFile(error_key="fx_backup_pass_rule")
    try:
        z = core.backup_export()
        if not z:
            return BackupFile(error_key="fx_backup_failed")
        return BackupFile(True, C.encrypt(z, password) if password else z, file_name(password, today))
    except Exception:
        return BackupFile(error_key="fx_backup_failed")


def read_backup(blob: bytes, password=None) -> BackupRead:
    if not blob:
        return BackupRead("not_backup")
    if C.is_encrypted(blob):
        if password is None:
            return BackupRead("need_password")
        z = C.decrypt(blob, password)
        if z is None:
            return BackupRead("wrong_password")
        return BackupRead("decrypted", z) if C.is_zip(z) else BackupRead("not_backup")
    return BackupRead("plain", blob) if C.is_zip(blob) else BackupRead("not_backup")


READ_ERROR_KEY = {"wrong_password": "fx_backup_wrong", "not_backup": "fx_backup_not_backup"}


def peek_error_key(peek) -> str:
    """i18n key for a failed backup_inspect (core unreachable vs. a zip that is not an account backup)."""
    return "fx_backup_not_backup" if getattr(peek, "error", "") else "fx_acc_err_unreachable"


def restore_backup(core, zip_bytes: bytes):
    """core.backup_import; never raises. Returns FxBackupDone-like (ok, added, updated, error)."""
    try:
        return core.backup_import(zip_bytes)
    except Exception as e:
        import types
        return types.SimpleNamespace(ok=False, added=0, updated=0, error=str(e))
