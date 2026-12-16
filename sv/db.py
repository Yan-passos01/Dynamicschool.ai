import csv
import io
import json
import sqlite3
import threading
import time
from pathlib import Path

_lock = threading.RLock()
_conn = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS alerts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL, camera_id TEXT, camera_name TEXT, type TEXT, title TEXT,
  severity TEXT, sources TEXT, stage TEXT, vlm_reason TEXT,
  status TEXT DEFAULT 'pendente', decision_ts REAL,
  detail TEXT, transcript TEXT, evidence TEXT
);
CREATE TABLE IF NOT EXISTS access_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL, device_id TEXT, device_name TEXT, sentido TEXT, log_id INTEGER,
  user_id TEXT, student_name TEXT, turma TEXT, event_code INTEGER,
  crossings INTEGER, result TEXT, wa_status TEXT, wa_detail TEXT, note TEXT
);
CREATE TABLE IF NOT EXISTS students (
  user_id TEXT PRIMARY KEY, nome TEXT, turma TEXT, responsavel TEXT,
  telefone TEXT, consentimento_facial INTEGER
);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, destino TEXT, corpo TEXT,
  status TEXT, wamid TEXT, detalhe TEXT, access_id INTEGER
);
CREATE TABLE IF NOT EXISTS cameras (
  id TEXT PRIMARY KEY, nome TEXT, source TEXT, fps REAL, audio INTEGER, enabled INTEGER,
  analytics TEXT, geometry TEXT, ordem INTEGER, criado REAL
);
CREATE TABLE IF NOT EXISTS devices (
  id TEXT PRIMARY KEY, nome TEXT, host TEXT, login TEXT, password TEXT, sentido TEXT,
  camera_portao TEXT, poll_s REAL, enabled INTEGER, device_id TEXT
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS audit (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, acao TEXT, detalhe TEXT);
CREATE INDEX IF NOT EXISTS ix_alerts_ts ON alerts(ts);
CREATE INDEX IF NOT EXISTS ix_access_ts ON access_events(ts);
"""

# colunas novas (migra bancos da versão anterior)
EXTRA = {
    "alerts": {"vlm_desc": "TEXT", "vlm_model": "TEXT", "vlm_mode": "TEXT", "audio_clip": "TEXT",
               "decision_note": "TEXT", "notified": "INTEGER DEFAULT 0", "video_clip": "TEXT", "video_status": "TEXT"},
    "cameras": {"alcance": "TEXT", "detector_pessoas": "TEXT"},
    "students": {"responsavel2": "TEXT", "telefone2": "TEXT", "ativo": "INTEGER DEFAULT 1",
                 "tg_chat1": "TEXT", "tg_chat2": "TEXT", "vinculo": "TEXT"},
    "messages": {"tipo": "TEXT", "canal": "TEXT"},
}


def init(db_path: Path):
    global _conn
    db_path.parent.mkdir(parents=True, exist_ok=True)
    _conn = sqlite3.connect(str(db_path), check_same_thread=False)
    _conn.row_factory = sqlite3.Row
    _conn.execute("PRAGMA journal_mode=WAL")
    _conn.executescript(SCHEMA)
    for table, cols in EXTRA.items():
        have = {r[1] for r in _conn.execute(f"PRAGMA table_info({table})")}
        for c, t in cols.items():
            if c not in have:
                _conn.execute(f"ALTER TABLE {table} ADD COLUMN {c} {t}")
    _conn.commit()


def q(sql, args=(), one=False):
    with _lock:
        rows = [dict(r) for r in _conn.execute(sql, args).fetchall()]
    if one:
        return rows[0] if rows else None
    return rows


def x(sql, args=()):
    with _lock:
        cur = _conn.execute(sql, args)
        _conn.commit()
        return cur.lastrowid


def audit(acao, detalhe=""):
    x("INSERT INTO audit (ts,acao,detalhe) VALUES (?,?,?)", (time.time(), acao, str(detalhe)[:500]))


# ---------------- câmeras e terminais ----------------
def _cam(r):
    if not r:
        return None
    r["analytics"] = json.loads(r["analytics"] or "{}")
    r["geometry"] = json.loads(r["geometry"] or "{}")
    r["audio"], r["enabled"] = bool(r["audio"]), bool(r["enabled"])
    r["alcance"] = r.get("alcance") or "normal"
    r["detector_pessoas"] = r.get("detector_pessoas") or "yolo"
    return r


def cameras(only_enabled=False):
    rows = q("SELECT * FROM cameras " + ("WHERE enabled=1 " if only_enabled else "") + "ORDER BY ordem, nome")
    return [_cam(r) for r in rows]


def camera(cid):
    return _cam(q("SELECT * FROM cameras WHERE id=?", (cid,), one=True))


def save_camera(c):
    ordem = c.get("ordem")
    if ordem is None:
        ordem = (q("SELECT MAX(ordem) m FROM cameras", one=True) or {}).get("m") or 0
        ordem += 1
    x("INSERT OR REPLACE INTO cameras (id,nome,source,fps,audio,enabled,analytics,geometry,ordem,criado,alcance,detector_pessoas) "
      "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
      (c["id"], c["nome"], c["source"], float(c.get("fps", 4)), int(bool(c.get("audio"))),
       int(bool(c.get("enabled", True))), json.dumps(c.get("analytics") or {}, ensure_ascii=False),
       json.dumps(c.get("geometry") or {}, ensure_ascii=False), ordem, c.get("criado") or time.time(),
       c.get("alcance") or "normal", c.get("detector_pessoas") or "yolo"))


def devices(only_enabled=False):
    rows = q("SELECT * FROM devices " + ("WHERE enabled=1 " if only_enabled else "") + "ORDER BY nome")
    for r in rows:
        r["enabled"] = bool(r["enabled"])
    return rows


def device(did):
    r = q("SELECT * FROM devices WHERE id=?", (did,), one=True)
    if r:
        r["enabled"] = bool(r["enabled"])
    return r


def save_device(d):
    x("INSERT OR REPLACE INTO devices (id,nome,host,login,password,sentido,camera_portao,poll_s,enabled,device_id) "
      "VALUES (?,?,?,?,?,?,?,?,?,?)",
      (d["id"], d["nome"], d["host"], d.get("login", "admin"), d.get("password", "admin"),
       d.get("sentido", "entrada"), d.get("camera_portao") or None, float(d.get("poll_s", 1)),
       int(bool(d.get("enabled", True))), str(d.get("device_id") or "")))


# ---------------- alunos ----------------
STUDENT_COLS = ["user_id", "nome", "turma", "responsavel", "telefone", "responsavel2", "telefone2",
                "consentimento_facial", "ativo"]
EXPORT_COLS = STUDENT_COLS + ["link_telegram"]


def _truthy(v):
    return str(v).strip().lower() in ("1", "sim", "s", "true", "yes", "y", "x")


def save_student(s):
    x("INSERT INTO students (user_id,nome,turma,responsavel,telefone,responsavel2,telefone2,"
      "consentimento_facial,ativo) VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET "
      "nome=excluded.nome, turma=excluded.turma, responsavel=excluded.responsavel, telefone=excluded.telefone, "
      "responsavel2=excluded.responsavel2, telefone2=excluded.telefone2, "
      "consentimento_facial=excluded.consentimento_facial, ativo=excluded.ativo",
      (str(s["user_id"]).strip(), (s.get("nome") or "").strip(), (s.get("turma") or "").strip(),
       (s.get("responsavel") or "").strip(), (s.get("telefone") or "").strip(),
       (s.get("responsavel2") or "").strip(), (s.get("telefone2") or "").strip(),
       int(_truthy(s.get("consentimento_facial", 0)) if not isinstance(s.get("consentimento_facial"), bool)
           else s["consentimento_facial"]),
       int(s.get("ativo", 1) if isinstance(s.get("ativo", 1), (bool, int)) else _truthy(s.get("ativo")))))
    ensure_codes()


def ensure_codes():
    """Cada aluno ganha um código secreto de vínculo para o Telegram."""
    import secrets
    for r in q("SELECT user_id FROM students WHERE vinculo IS NULL OR vinculo=''"):
        x("UPDATE students SET vinculo=? WHERE user_id=?", ("A" + secrets.token_urlsafe(6).replace("-", "x").replace("_", "y"), r["user_id"]))


def import_students_csv(text: str) -> int:
    sample = text[:2000]
    delim = ";" if sample.count(";") > sample.count(",") else ","
    n = 0
    for r in csv.DictReader(io.StringIO(text.lstrip("﻿")), delimiter=delim):
        r = {(k or "").strip().lower(): (v or "") for k, v in r.items()}
        if not r.get("user_id"):
            continue
        r.setdefault("ativo", "1")
        save_student(r)
        n += 1
    return n


def load_students(csv_path: Path) -> int:
    if not csv_path.exists():
        return 0
    return import_students_csv(csv_path.read_text(encoding="utf-8-sig"))


def export_students_csv() -> str:
    out = io.StringIO()
    w = csv.writer(out)
    from . import telegram
    w.writerow(EXPORT_COLS)
    for s in q("SELECT * FROM students ORDER BY turma, nome"):
        s["link_telegram"] = telegram.link(s.get("vinculo"))
        w.writerow([s.get(c) if s.get(c) is not None else "" for c in EXPORT_COLS])
    return out.getvalue()
