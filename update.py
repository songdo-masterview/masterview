"""충전기 상태를 조회해 site/chargers.json으로 저장하고, 버스 도착 정보를 중계한다.

python update.py          한 번 조회
python update.py --serve  5분마다 조회하면서 http://localhost:8321 에 화면을 띄운다
python update.py --publish  GitHub에서 하루 네 번 실행. 서울 서버의 자료를 예비로 저장한다
python update.py --test   인터넷 없이 자체 점검
"""
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import life
from check_chargers import DANJI, api_key, danji, fetch, get, reason

SITE = Path(__file__).with_name("site")  # .key가 노출되지 않게 이 폴더만 공개한다
OUT = SITE / "chargers.json"
STATE = {"2": "free", "3": "busy"}  # 나머지(통신이상·점검중 등)는 모두 unknown

BUS_URL = "https://apis.data.go.kr/1613000/ArvlInfo/GetSttnAcctoArvlPrearngeInfoList"  # 국토교통부 TAGO
# 화면(index.html의 STOPS)에 있는 정류소만 조회를 허용한다
BUS_STOPS = {"ICB364000578", "ICB364000561", "ICB364000695", "ICB364000697", "ICB364000714", "ICB364000700",
             "ICB364000441", "ICB364000442", "ICB364000694"}
# 3002번은 경기도 버스라 경기도 자료로 따로 받는다. 국토교통부 자료의 3002번은 지나간 뒤에도 남아 있어 쓰지 않는다
GG_URL = "https://apis.data.go.kr/6410000/busarrivalservice/v2/getBusArrivalListv2"
GG_STOPS = {"ICB364000441": "164000441", "ICB364000442": "164000442"}
# 24시간 내내 봐도 한도 안쪽: 9곳 x 960번 = 8,640 (한도 10,000), 3002번 2곳 x 480번 = 960 (한도 1,000)
# shortcut: 서버가 한 대일 때의 계산이다. 이용자가 늘어 여러 대가 뜨면 경기도 한도 증설을 신청한다
BUS_SEC, GG_SEC = 90, 180
GONE_SEC = 20  # 지나간 버스가 8~19초인 채 몇 분씩 남는다 (2026-12-29 차량번호로 6분 추적). 카카오맵도 이런 버스는 뺀다
memo, locks = {}, defaultdict(threading.Lock)


def parse_bus(text):
    body = json.loads(text)
    head = body.get("response", body).get("header", {})
    if head.get("resultCode") != "00":
        raise RuntimeError(f"버스 API 오류 {head.get('resultCode')}: {head.get('resultMsg')}")
    rows = (body["response"]["body"]["items"] or {}).get("item", [])
    rows = rows if isinstance(rows, list) else [rows]  # 한 대뿐이면 목록이 아닐 수 있다
    return sorted(({"route": str(r["routeno"]), "sec": int(r["arrtime"]), "left": int(r["arrprevstationcnt"])}
                   for r in rows if int(r["arrtime"]) >= GONE_SEC), key=lambda b: b["sec"])


def parse_3002(text):
    body = json.loads(text)
    head = body.get("response", {}).get("msgHeader", {})
    if head.get("resultCode") not in (0, 4):  # 4는 결과 없음
        raise RuntimeError(f"경기 버스 API 오류 {head.get('resultCode')}: {head.get('resultMessage')}")
    rows = body["response"].get("msgBody", {}).get("busArrivalList", [])
    rows = rows if isinstance(rows, list) else [rows]
    return [{"route": "3002", "sec": int(r["predictTimeSec" + n]), "left": int(r["locationNo" + n])}
            for r in rows if str(r["routeName"]) == "3002" for n in "12" if r["predictTimeSec" + n] != ""]


def ask(url, **params):
    params["serviceKey"] = api_key()
    with urllib.request.urlopen(f"{url}?{urllib.parse.urlencode(params)}", timeout=10) as res:
        return res.read()


def cached(name, sec, job):
    """(값, 새로 받을 시각). 실패하면 지난 값(없으면 None)을 두고, 실패도 기억해 하루 한도를 아낀다."""
    with locks[name]:
        value, until = memo.get(name, (None, 0))
        if time.time() >= until:
            try:
                value, keep = job(), sec
            except Exception as e:
                print(name, "조회 실패:", reason(e), flush=True)
                keep = min(sec, 300)
            memo[name] = value, time.time() + keep
        return memo[name]


def bus(stop):
    """(응답, 새로 받을 시각). 받지 못하면 응답이 None이다."""
    stamp = lambda buses: {"updated": int(time.time() * 1000), "buses": buses}
    got, until = cached(stop, BUS_SEC, lambda: stamp(parse_bus(
        ask(BUS_URL, _type="json", pageNo=1, numOfRows=50, cityCode=23, nodeId=stop))))
    if not got or stop not in GG_STOPS:
        return got, until
    gg, _ = cached("3002 " + stop, GG_SEC, lambda: stamp(parse_3002(ask(GG_URL, format="json", stationId=GG_STOPS[stop]))))
    if not gg or time.time() - gg["updated"] / 1000 > 2 * GG_SEC:
        return got, until
    # 화면은 updated부터 지난 시간을 빼므로, 받은 때가 다른 3002번은 그 차이만큼 맞춰 준다
    late = round((gg["updated"] - got["updated"]) / 1000)
    extra = [{**b, "sec": b["sec"] + late} for b in gg["buses"]]
    return {**got, "buses": sorted(got["buses"] + extra, key=lambda b: b["sec"])}, until


class Handler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if not self.path.startswith("/bus/"):
            return super().do_GET()
        stop = self.path.removeprefix("/bus/")
        body, _ = bus(stop) if stop in BUS_STOPS else (None, 0)
        status = 200 if body else 502 if stop in BUS_STOPS else 404
        body = body or {"error": "버스 도착 정보를 받지 못함"}
        body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


def place(row):
    # 이지차저는 위치 칸이 비어 있고 충전소 이름 끝에 동이 적혀 있다
    m = re.search(r"\d{4}동.*", row.get("statNm", ""))
    loc = m[0] if m else row.get("location", "")
    return "" if loc in ("주차장", "null") else loc


def build(rows, now):
    out = {name: {} for name in DANJI.values()}
    for r in rows:
        if r.get("delYn") == "Y" or danji(r) not in out:
            continue
        station = out[danji(r)].setdefault(r["statId"], {
            "operator": r["busiNm"], "place": place(r), "kw": set(), "chargers": []})
        if r.get("output"):
            station["kw"].add(int(r["output"]))
        station["chargers"].append({"no": r["chgerId"], "state": STATE.get(r.get("stat"), "unknown")})
    empty = [name for name, stations in out.items() if not stations]
    if empty:  # 0대로 보여주는 대신 마지막 정보를 유지한다
        raise RuntimeError(f"응답에 {', '.join(empty)} 충전기가 없음")
    for stations in out.values():
        for s in stations.values():
            s["kw"] = sorted(s["kw"])
            s["chargers"].sort(key=lambda c: c["no"])
    return {"updated": now.isoformat(timespec="seconds"),
            "danji": {n: sorted(s.values(), key=lambda x: -len(x["chargers"])) for n, s in out.items()}}


def chargers():
    return build(fetch(api_key()), datetime.now().astimezone())


def update():
    data = chargers()
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(OUT)
    print(data["updated"], "갱신 완료", flush=True)


def once():
    try:
        update()
    except Exception as e:  # 한 번 실패해도 다음 조회는 계속한다
        print("갱신 실패, 마지막 정보 유지:", reason(e), flush=True)
    life.refresh()


def loop():
    while True:
        once()
        time.sleep(300)


def restore(base):
    """공개 중인 자료를 내려받는다. 없는 파일(404)은 첫 공개로 보고 넘어가고, 다른 오류면 멈춰서 공개 중인 화면을 지킨다."""
    for name in ("chargers", *life.JOBS):
        try:
            with urllib.request.urlopen(f"{base.rstrip('/')}/{name}.json", timeout=30) as res:
                text = res.read().decode()
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            continue
        json.loads(text)
        (SITE / f"{name}.json").write_text(text, encoding="utf-8")


def collect(get=get):
    """서울 서버의 자료를 저장하고, 새로 받지 못한 이름을 돌려준다. 해외(GitHub)에서는 공공데이터에 바로 연결되지 않는다."""
    server = re.search(r'DATA_SERVER = "([^"]+)"', (SITE / "index.html").read_text(encoding="utf-8"))[1]
    failed = []
    for name, every in {"chargers": 300, **{n: sec for n, (_, sec) in life.JOBS.items()}}.items():
        try:
            data = json.loads(get(f"{server}api/data?name={name}", 60))
            at = data["updated"]
            age = time.time() - (datetime.fromisoformat(at).timestamp() if isinstance(at, str) else at / 1000)
            life.save(name, data)
            if age > every + 600:  # 서버도 새로 받지 못해 지난 자료를 보낸 것이다
                raise RuntimeError(f"{age / 3600:.1f}시간 전 자료")
            print(name, "저장 완료", flush=True)
        except Exception as e:
            failed.append(name)
            print(f"::error::{name} 새로 받지 못함: {reason(e)}", flush=True)
    return failed


def publish():
    restore(os.environ["SITE_URL"])
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:  # 받은 자료는 공개하고, 실패 표시는 마지막 단계가 한다
        print("failed=" + " ".join(collect()), file=out)


def test_server(tago, gg):
    """저장, 동시 요청, 실패, 한도, 서울 서버의 응답을 시계와 공공 API를 흉내 내 본다."""
    from api import data
    me = data.update  # 이 파일을 직접 실행하면 서버가 쓰는 update와 따로 떠 있다
    assert set(re.findall(r"ICB\d+", (SITE / "index.html").read_text(encoding="utf-8"))) == BUS_STOPS, "화면과 정류소가 다름"
    assert len(BUS_STOPS) * 86400 / BUS_SEC < 10000 and len(GG_STOPS) * 86400 / GG_SEC < 1000
    clock, asked, down, real = [1e9], [], [], (me.time, me.ask)
    def ask(url, **params):
        asked.append("gg" if url == GG_URL else "tago")
        real[0].sleep(.05)
        if down:
            raise OSError("끊김")
        return gg if url == GG_URL else tago
    me.time, me.ask = SimpleNamespace(time=lambda: clock[0]), ask
    try:
        stop, secs = "ICB364000441", lambda got: [(b["route"], b["sec"]) for b in got[0]["buses"]]
        with ThreadPoolExecutor(9) as pool:
            got = list(pool.map(me.bus, [stop] * 9))
        assert sorted(asked) == ["gg", "tago"] and secs(got[0]) == [("58", 500), ("3002", 695)], "동시 요청이 여러 번 조회됨"
        clock[0] += 100
        assert secs(me.bus(stop)) == [("58", 500), ("3002", 595)] and asked[2:] == ["tago"]
        down.append(1)
        clock[0] += 100
        assert me.bus(stop)[0]["updated"] == (clock[0] - 100) * 1000 and me.bus(stop) and len(asked) == 5, "실패를 기억하지 않음"
        clock[0] += 400
        assert secs(me.bus(stop)) == [("58", 500)], "오래된 3002번을 보냄"
        assert me.bus("ICB364000578")[0] is None

        def get(query):
            h = data.handler.__new__(data.handler)
            h.path, h.wfile, h.request_version, h.requestline, h.log_message = "/api/data?" + query, io.BytesIO(), "HTTP/1.1", "", lambda *a: None
            h.do_GET()
            return h.wfile.getvalue().decode()
        before = len(asked)
        for bad in ("", "name=x", "name=ICB999", f"name={stop}&t=1", f"t=1&name={stop}"):
            assert " 404 " in get(bad) and "no-store" in get(bad)
        assert len(asked) == before
        assert " 502 " in get("name=ICB364000578") and "no-store" in get("name=ICB364000578")
        down.clear()
        clock[0] += 100
        ok = get("name=" + stop)
        assert " 200 " in ok and "s-maxage=" in ok and "Allow-Origin: *" in ok
    finally:
        me.time, me.ask = real


def test_collect():
    now, old = time.time(), life.SITE
    replies = {"chargers": {"updated": datetime.now().astimezone().isoformat()}, "weather": {"updated": now * 1000},
               "beds": {"updated": (now - 7200) * 1000}, "clinics": {"error": "x"}}
    with tempfile.TemporaryDirectory() as tmp:
        life.SITE = Path(tmp)
        try:
            life.save("fees", {"updated": 1})
            with contextlib.redirect_stdout(io.StringIO()):  # 일부러 낸 실패가 GitHub 오류로 표시되지 않게 한다
                assert collect(lambda url, _: json.dumps(replies[url.split("name=")[1]])) == ["beds", "clinics", "fees"]
            assert life.load("weather") == replies["weather"] and life.load("fees") == {"updated": 1} and not life.load("clinics")
        finally:
            life.SITE = old


def test():
    def row(bunji, stat, **kw):
        return {"statId": "A" + bunji, "statNm": "x", "busiNm": "회사", "chgerId": "01", "output": "7",
                "addr": f"인천 연수구 컨벤시아대로274번길 {bunji}", "stat": stat, "delYn": "N"} | kw
    rows = [row("55", "2", statNm="마스터뷰 2102동 B2"), row("35", "3", location="주차장"), row("15", "1"),
            row("15", "2", chgerId="02", delYn="Y")]
    d = build(rows, datetime(2026, 1, 1).astimezone())["danji"]
    assert d["1단지"][0]["place"] == "2102동 B2" and d["2단지"][0]["place"] == ""
    assert [d[n][0]["chargers"][0]["state"] for n in d] == ["free", "busy", "unknown"]
    assert len(d["3단지"][0]["chargers"]) == 1
    try:
        build(rows[:2], datetime.now())
        raise AssertionError("빠진 단지를 통과시킴")
    except RuntimeError as e:
        assert "3단지" in str(e)
    reply = lambda items, code="00": json.dumps({"response": {"header": {"resultCode": code}, "body": {"items": items}}})
    late, soon = ({"routeno": n, "arrtime": t, "arrprevstationcnt": "3"} for n, t in ((58, "500"), ("순환46", "90")))
    assert parse_bus(reply({"item": [late, soon]})) == [{"route": "순환46", "sec": 90, "left": 3}, {"route": "58", "sec": 500, "left": 3}]
    assert parse_bus(reply({"item": soon}))[0]["sec"] == 90
    assert parse_bus(reply({"item": [{**late, "arrtime": "19"}, soon]})) == parse_bus(reply({"item": soon}))
    assert parse_bus(reply({"item": []})) == parse_bus(reply("")) == []
    for bad in (reply("", "99"), '{"OpenAPI_ServiceResponse": {}}'):
        try:
            parse_bus(bad)
            raise AssertionError("버스 오류 응답을 통과시킴")
        except RuntimeError:
            pass
    gg = lambda rows, code=0: json.dumps({"response": {"msgHeader": {"resultCode": code}, "msgBody": {"busArrivalList": rows}}})
    row = {"routeName": 3002, "predictTimeSec1": 695, "locationNo1": 7, "predictTimeSec2": "", "locationNo2": ""}
    assert parse_3002(gg([row, {**row, "routeName": 8}])) == parse_3002(gg(row)) == [{"route": "3002", "sec": 695, "left": 7}]
    assert parse_3002(gg({**row, "predictTimeSec1": ""})) == []
    for bad in (gg([], 22), '{"OpenAPI_ServiceResponse": {}}'):
        try:
            parse_3002(bad)
            raise AssertionError("경기 버스 오류 응답을 통과시킴")
        except RuntimeError:
            pass
    test_server(reply({"item": [late]}), gg(row))
    test_collect()
    print("자체 점검 통과")


if __name__ == "__main__":
    if "--test" in sys.argv:
        test()
    elif "--serve" in sys.argv:
        threading.Thread(target=loop, daemon=True).start()
        ThreadingHTTPServer(("127.0.0.1", 8321), partial(Handler, directory=SITE)).serve_forever()
    elif "--publish" in sys.argv:
        publish()
    else:
        update()
