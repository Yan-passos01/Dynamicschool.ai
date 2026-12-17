"""Simulador de terminal facial Control iD (login.fcgi + load_objects.fcgi + giros).

Gera reconhecimentos de alunos do CSV a cada N segundos e também aceita disparo manual.

  python tools/fake_controlid.py                 # porta 8081, evento a cada 12 s
  python tools/fake_controlid.py --intervalo 0   # só manual
  curl -X POST "http://127.0.0.1:8081/simular?user_id=1001"            # reconhecido
  curl -X POST "http://127.0.0.1:8081/simular?user_id=0&evento=3"      # rosto não reconhecido
  python tools/fake_controlid.py --monitor http://127.0.0.1:8000       # também empurra via Monitor (push)
"""
import argparse
import csv
import random
import threading
import time
import uuid
from pathlib import Path

import requests
import uvicorn
from fastapi import FastAPI, HTTPException, Request

ap = argparse.ArgumentParser()
ap.add_argument("--porta", type=int, default=8081)
ap.add_argument("--intervalo", type=float, default=12)
ap.add_argument("--csv", default=str(Path(__file__).resolve().parent.parent / "data" / "alunos.csv"))
ap.add_argument("--monitor", default="", help="URL do dynamicschool.ai para modo Monitor (push)")
args = ap.parse_args()

users = []
if Path(args.csv).exists():
    with open(args.csv, encoding="utf-8-sig") as f:
        users = [r["user_id"] for r in csv.DictReader(f) if r.get("user_id")]
users = users or ["1001", "1002", "1003"]

app = FastAPI()
LOGS, SESSIONS, lock = [], set(), threading.Lock()


def add(user_id, event=7):
    with lock:
        item = {"id": len(LOGS) + 1, "time": int(time.time()), "event": int(event), "device_id": 478435,
                "identifier_id": 0, "user_id": int(user_id), "portal_id": 1, "card_value": 0, "uuid": str(uuid.uuid4())[:8]}
        LOGS.append(item)
    print(f"[fake-controlid] log #{item['id']} user={user_id} event={event}")
    if args.monitor:
        try:
            requests.post(args.monitor.rstrip("/") + "/api/notifications/dao", timeout=3, json={
                "object_changes": [{"object": "access_logs", "type": "inserted",
                                    "values": {k: str(v) for k, v in item.items()}}], "device_id": 478435})
            if event == 7:
                requests.post(args.monitor.rstrip("/") + "/api/notifications/catra_event", timeout=3, json={
                    "event": {"type": 7, "name": "TURN LEFT", "time": int(time.time()), "uuid": item["uuid"]},
                    "device_id": 478435})
        except requests.RequestException as e:
            print("[fake-controlid] monitor falhou:", e)
    return item


@app.post("/login.fcgi")
async def login(req: Request):
    body = await req.json()
    if body.get("login") != "admin" or body.get("password") != "admin":
        raise HTTPException(401, "login inválido")
    s = uuid.uuid4().hex[:24]
    SESSIONS.add(s)
    return {"session": s}


def _match(item, where):
    for field, cond in (where or {}).items():
        for op, val in cond.items():
            v, val = int(item.get(field, 0)), int(val)
            if op == ">" and not v > val: return False
            if op == ">=" and not v >= val: return False
            if op == "<" and not v < val: return False
            if op == "=" and not v == val: return False
    return True


@app.post("/load_objects.fcgi")
async def load(session: str, req: Request):
    if session not in SESSIONS:
        raise HTTPException(401, "session invalid")
    body = await req.json()
    where = (body.get("where") or {}).get("access_logs", {})
    with lock:
        return {"access_logs": [i for i in LOGS if _match(i, where)]}


@app.post("/simular")
def simular(user_id: str = "", evento: int = 7):
    return add(user_id or random.choice(users), evento)


def gen():
    while True:
        time.sleep(args.intervalo)
        if random.random() < 0.85:
            add(random.choice(users), 7)
        else:
            add(0, 3)


if args.intervalo > 0:
    threading.Thread(target=gen, daemon=True).start()

print(f"[fake-controlid] ouvindo em http://127.0.0.1:{args.porta}  (login admin/admin)")
uvicorn.run(app, host="0.0.0.0", port=args.porta, log_level="warning")
