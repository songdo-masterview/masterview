"""서울 서버(Vercel). 화면이 요청한 자료를 받아 주고, 같은 자료는 여러 명이 나눠 쓰게 잠깐 저장한다.

/api/data?name=chargers, weather, beds, clinics, fees 또는 정류소 ID. 인증키는 Vercel 환경변수 DATA_GO_KR_KEY에만 둔다.
"""
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlsplit

os.environ["TZ"] = "KST-9"  # 날씨 발표 시각과 관리비 달 계산이 한국 시각 기준이다. Vercel은 TZ를 설정에서 바꿀 수 없다
if hasattr(time, "tzset"):
    time.tzset()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import life
import update

JOBS = {"chargers": (update.chargers, 300),
        **{name: (lambda job=job: {"updated": int(time.time() * 1000), **job()}, sec) for name, (job, sec) in life.JOBS.items()}}
# 주소가 조금만 달라도 새로 조회하게 되므로 정해진 모양만 받는다
NAMES = {f"name={name}": name for name in (*JOBS, *update.BUS_STOPS)}


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        name, cache = NAMES.get(urlsplit(self.path).query), "no-store"
        if not name:
            status, body = 404, {"error": "없는 자료"}
        else:
            body, until = update.bus(name) if name in update.BUS_STOPS else update.cached(name, *reversed(JOBS[name]))
            status = 200 if body else 502
            if body:  # 새로 받지 못하면 Vercel이 하루 동안 지난 자료를 대신 보낸다. 화면이 조회 시각을 보고 오래됐다고 알린다
                cache = f"public, s-maxage={max(1, int(until - time.time()))}, stale-if-error=86400"
        body = json.dumps(body or {"error": "자료를 받지 못함"}, ensure_ascii=False, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)
