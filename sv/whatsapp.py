"""Envio por WhatsApp Cloud API (oficial) ou dry_run (só registra)."""
import logging
import time

import requests

from . import db, settings

log = logging.getLogger("whatsapp")


def norm_phone(p):
    digits = "".join(c for c in str(p or "") if c.isdigit())
    if digits and not digits.startswith("55") and len(digits) in (10, 11):
        digits = "55" + digits
    return digits


def _log(to, body, status, detail, access_id, tipo, wamid=""):
    db.x("INSERT INTO messages (ts,destino,corpo,status,wamid,detalhe,access_id,tipo,canal) VALUES (?,?,?,?,?,?,?,?,?)",
         (time.time(), to, body, status, wamid, detail, access_id, tipo, "whatsapp"))


def send_template(phone, template, params, preview, access_id=None, tipo="familia"):
    """Retorna (status, detalhe). status: simulado | enviada | falhou"""
    cfg = settings.get("whatsapp")
    to = norm_phone(phone)
    if not to:
        _log("", preview, "falhou", "telefone vazio", access_id, tipo)
        return "falhou", "telefone vazio"
    if cfg.get("modo") != "cloud":
        _log(to, preview, "simulado", "dry_run", access_id, tipo)
        log.info("[simulado] WhatsApp para %s: %s", to, preview)
        return "simulado", "modo simulado (nada foi enviado)"

    url = f"https://graph.facebook.com/{cfg.get('api_version', 'v21.0')}/{cfg.get('phone_number_id')}/messages"
    body = {"messaging_product": "whatsapp", "to": to, "type": "template",
            "template": {"name": template, "language": {"code": cfg.get("idioma", "pt_BR")},
                         "components": [{"type": "body",
                                         "parameters": [{"type": "text", "text": str(p)} for p in params]}]}}
    err = ""
    for attempt in range(3):
        try:
            r = requests.post(url, json=body, timeout=10, headers={"Authorization": "Bearer " + cfg.get("token", "")})
            if r.ok:
                wamid = (r.json().get("messages") or [{}])[0].get("id", "")
                _log(to, preview, "enviada", "", access_id, tipo, wamid)
                return "enviada", wamid
            err = f"HTTP {r.status_code}: {r.text[:300]}"
            if r.status_code < 500:
                break
        except requests.RequestException as e:
            err = str(e)
        time.sleep(1.5 * (attempt + 1))
    _log(to, preview, "falhou", err, access_id, tipo)
    log.warning("WhatsApp falhou para %s: %s", to, err)
    return "falhou", err


def update_status(wamid, status, detail=""):
    m = {"sent": "enviada", "delivered": "entregue", "read": "lida", "failed": "falhou"}.get(status, status)
    db.x("UPDATE messages SET status=?, detalhe=? WHERE wamid=?", (m, detail, wamid))
    row = db.q("SELECT access_id FROM messages WHERE wamid=?", (wamid,), one=True)
    if row and row["access_id"]:
        db.x("UPDATE access_events SET wa_status=? WHERE id=?", (m, row["access_id"]))
