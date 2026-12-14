"""Desktop settings, Windows credential protection and validated SQLite backups."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from urllib.parse import urlsplit
import zipfile

from ruraldoc.runtime import VERSION, data_home, clinic

MAX_BACKUP = 256 * 1024 * 1024


def protect(data: bytes, decrypt=False):
    if os.name != "nt":
        raise RuntimeError("Windows credential protection is required")
    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_byte))]
    buf = ctypes.create_string_buffer(data)
    src = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte)))
    dest = Blob()
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                   ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    fn.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    if not fn(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dest)):
        raise OSError("无法读取本 Windows 账户保存的配置，请重新设置。")
    try:
        return ctypes.string_at(dest.data, dest.size)
    finally:
        kernel.LocalFree(dest.data)


def read_settings():
    path = data_home() / "settings.dat"
    if not path.exists():
        return {}
    return json.loads(protect(path.read_bytes(), decrypt=True))


def public_settings():
    try:
        saved = read_settings()
    except (OSError, ValueError):
        return {"configured": False, "recovery_needed": True, "version": VERSION, "profile": os.environ.get("RURALDOC_PROFILE", "practice")}
    return {"version": VERSION, "configured": bool(saved.get("api_key")),
            "clinic_name": saved.get("clinic_name", "我的诊所"),
            "origin_coord": saved.get("origin_coord"),
            "review_model": saved.get("review_model", ""),
            "model": saved.get("model", "deepseek-flash"),
            "base_url": saved.get("base_url", "https://api.deepseek.com"),
            "cloud_consent": saved.get("cloud_consent", False),
            "acknowledged": saved.get("acknowledged", False),
            "profile": os.environ.get("RURALDOC_PROFILE", "practice"),
            "recovery_needed": False}


def save_settings(values):
    try:
        old = read_settings()
    except (OSError, ValueError):
        old = {}
    candidate = dict(values)
    if (candidate["base_url"].rstrip("/") != old.get("base_url") and old.get("api_key")
            and not candidate.get("api_key", "").strip() and not candidate.get("clear_key")):
        raise ValueError("修改服务地址时，请重新输入对应的密钥或清除旧密钥。")
    if candidate.get("origin_coord") is not None:
        from ruraldoc.geography import valid_coord
        if not valid_coord(candidate["origin_coord"]):
            raise ValueError("请核实诊所起点的 WGS84 纬度、经度。")
    candidate["api_key"] = candidate.get("api_key", "").strip() or old.get("api_key", "")
    if candidate.pop("clear_key", False):
        candidate["api_key"] = ""
    url = urlsplit(candidate["base_url"])
    if url.scheme != "https" or not url.hostname or url.username or url.password or url.query or url.fragment:
        raise ValueError("模型地址须为不含账号、查询参数的 HTTPS 地址。")
    if any(ord(ch) < 32 for ch in candidate["api_key"] + candidate["model"] + candidate.get("review_model", "")):
        raise ValueError("密钥或模型名称含无效字符。")
    candidate["base_url"] = candidate["base_url"].rstrip("/")
    if not candidate["acknowledged"]:
        raise ValueError("请确认试用范围。")
    data_home().mkdir(parents=True, exist_ok=True)
    temp = data_home() / "settings.tmp"
    temp.write_bytes(protect(json.dumps(candidate, ensure_ascii=False).encode()))
    os.replace(temp, data_home() / "settings.dat")
    return public_settings()


def model_settings():
    try:
        s = read_settings()
    except (OSError, ValueError):
        s = {}
    return {"DEEPSEEK_API_KEY": s.get("api_key", "") if clinic() and s.get("cloud_consent") else "",
            "REVIEW_MODEL": s.get("review_model", ""),
            "DEEPSEEK_MODEL": s.get("model", "deepseek-flash"),
            "DEEPSEEK_BASE_URL": s.get("base_url", "https://api.deepseek.com")}


def profile_db(profile):
    if profile not in {"practice", "clinic"}:
        raise ValueError("无效的数据空间")
    return data_home() / "profiles" / profile / "records.db"


def create_backup(database: Path, target: Path, profile: str):
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        snap = Path(tmp) / "records.db"
        with closing(sqlite3.connect(database)) as source, closing(sqlite3.connect(snap)) as dest:
            source.backup(dest)
        raw = snap.read_bytes()
        manifest = {"format": "ruraldoc-backup", "schema": 1, "version": VERSION,
                    "profile": profile, "created_at": datetime.now(timezone.utc).isoformat(),
                    "sha256": hashlib.sha256(raw).hexdigest()}
        partial = Path(tmp) / "backup.zip"
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", json.dumps(manifest))
            archive.writestr("records.db", raw)
        os.replace(partial, target)
    return target


def daily_backup(profile):
    database = profile_db(profile)
    if not database.exists():
        return
    directory = data_home() / "backups" / profile
    target = directory / (datetime.now().strftime("%Y-%m-%d") + ".zip")
    if not target.exists():
        create_backup(database, target, profile)
        for old in sorted(directory.glob("????-??-??.zip"))[:-14]:
            old.unlink()


def restore_backup(source: Path, profile: str):
    """Called only after service shutdown. Never extract archive paths."""
    if source.stat().st_size > MAX_BACKUP:
        raise ValueError("备份超过 256 MB 上限。")
    with zipfile.ZipFile(source) as archive:
        if sorted(archive.namelist()) != ["manifest.json", "records.db"]:
            raise ValueError("备份内容不符合 RuralDoc 格式。")
        if archive.getinfo("manifest.json").file_size > 8192 or archive.getinfo("records.db").file_size > MAX_BACKUP:
            raise ValueError("备份解压大小超过限制。")
        meta = json.loads(archive.read("manifest.json"))
        raw = archive.read("records.db")
    if meta.get("format") != "ruraldoc-backup" or meta.get("schema") != 1 or meta.get("profile") != profile:
        raise ValueError("备份版本或数据空间不匹配，请切换到对应空间。")
    if hashlib.sha256(raw).hexdigest() != meta.get("sha256"):
        raise ValueError("备份校验失败，文件可能损坏。")
    database = profile_db(profile)
    database.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=database.parent) as tmp:
        check = Path(tmp) / "restore.db"
        check.write_bytes(raw)
        with closing(sqlite3.connect(check)) as con:
            con.execute("PRAGMA trusted_schema=OFF")
            if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("数据库完整性检查失败。")
            objects = con.execute("SELECT type,name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
            tables = {name for kind, name, sql in objects if kind == "table"}
            if tables != {"entities", "timeline", "requests"} or any(kind != "table" or "virtual" in (sql or "").lower() for kind, name, sql in objects):
                raise ValueError("数据库结构不符合要求。")
            expected = {"entities": ["kind", "id", "data", "updated"],
                        "timeline": ["seq", "id", "encounter_id", "kind", "title", "detail", "at"],
                        "requests": ["operation", "key", "hash", "response"]}
            for table, columns in expected.items():
                if [r[1] for r in con.execute(f"PRAGMA table_info({table})")] != columns:
                    raise ValueError("备份表结构不兼容。")
            for (value,) in con.execute("SELECT data FROM entities"):
                if not isinstance(json.loads(value), dict):
                    raise ValueError("记录格式不正确。")
            con.execute("PRAGMA journal_mode=DELETE")
        safety = None
        if database.exists():
            safety = data_home() / "backups" / profile / ("before-restore-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".zip")
            create_backup(database, safety, profile)
        # The service is stopped and all connections are closed before this point.
        for suffix in ("-wal", "-shm"):
            database.with_name(database.name + suffix).unlink(missing_ok=True)
        os.replace(check, database)
    return {"restored": True, "safety_backup": str(safety) if safety else None}
