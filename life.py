"""날씨, 응급실 병상, 달빛어린이병원·약국, 관리비 정보를 받아 site 폴더에 저장한다.

python life.py         갱신할 때가 된 것만 조회한다
python life.py --test  인터넷 없이 자체 점검
"""
import json
import math
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

from check_chargers import api_key, parse, reason

SITE = Path(__file__).with_name("site")
HOME = 37.3835, 126.6315  # 세 단지의 가운데
GRID = {"nx": 54, "ny": 123}  # 기상청 5km 격자에서 단지가 속한 칸 (--test에서 좌표로 검산)
KMA = "1360000/VilageFcstInfoService_2.0/"
NMC = "B552657/"
RAIN = {"1": "비", "2": "비 또는 눈", "3": "눈", "4": "소나기", "5": "빗방울", "6": "빗방울 또는 눈날림", "7": "눈날림"}
SKY = {"1": "맑음", "3": "구름 많음", "4": "흐림"}


def call(path, **params):
    query = urllib.parse.urlencode({"serviceKey": api_key(),
                                    "pageNo": 1, "numOfRows": 2000, **params})
    with urllib.request.urlopen(f"https://apis.data.go.kr/{path}?{query}", timeout=30) as res:
        rows, _ = parse(res.read())
    if not rows:
        raise RuntimeError("응답이 비어 있음")
    return rows


def grid(lat, lon):
    """기상청 활용가이드의 위경도 → 격자 변환식"""
    d = math.pi / 180
    re, s1, s2 = 6371.00877 / 5.0, 30 * d, 60 * d
    tan = lambda x: math.tan(math.pi * .25 + x * .5)
    sn = math.log(math.cos(s1) / math.cos(s2)) / math.log(tan(s2) / tan(s1))
    sf = tan(s1) ** sn * math.cos(s1) / sn
    ro = re * sf / tan(38 * d) ** sn
    ra, theta = re * sf / tan(lat * d) ** sn, (lon - 126) * d * sn
    return int(ra * math.sin(theta) + 43.5), int(ro - ra * math.cos(theta) + 136.5)


def km(row):
    try:
        lat = float(row.get("wgs84Lat") or row["latitude"])
        lon = float(row.get("wgs84Lon") or row["longitude"])
    except (KeyError, ValueError):
        return None
    x = (lon - HOME[1]) * 111.32 * math.cos(math.radians(HOME[0]))
    return round(math.hypot(x, (lat - HOME[0]) * 110.95), 1)


def build_weather(now_rows, rows):
    now = {r["category"]: r["obsrValue"] for r in now_rows}
    slots = {}
    for r in rows:
        slots.setdefault(r["fcstDate"] + r["fcstTime"], {})[r["category"]] = r["fcstValue"]
    hours, days = [], {}
    for at, v in sorted(slots.items()):
        day = days.setdefault(at[:8], {"date": at[:8], "min": None, "max": None, "pop": 0})
        day["pop"] = max(day["pop"], int(v.get("POP", 0)))
        if "TMN" in v:
            day["min"] = round(float(v["TMN"]))
        if "TMX" in v:
            day["max"] = round(float(v["TMX"]))
        if "TMP" in v:
            hours.append({"at": at, "temp": round(float(v["TMP"])), "pop": int(v.get("POP", 0)),
                          "sky": RAIN.get(v.get("PTY")) or SKY.get(v.get("SKY"), "")})
    return {"now": {"temp": float(now["T1H"]), "hum": round(float(now["REH"])), "wind": float(now["WSD"]),
                    "rain": RAIN.get(now.get("PTY"), "")},
            "hours": hours[:30], "days": [d for d in days.values() if None not in (d["min"], d["max"])]}


def weather():
    # 발표 뒤 자료가 올라올 때까지 20분 여유를 둔다. 단기예보는 02시부터 3시간마다 나온다.
    t = datetime.now() - timedelta(minutes=20)
    base = t - timedelta(hours=(t.hour - 2) % 3)
    return build_weather(call(KMA + "getUltraSrtNcst", base_date=f"{t:%Y%m%d}", base_time=f"{t:%H}00", **GRID),
                         call(KMA + "getVilageFcst", base_date=f"{base:%Y%m%d}", base_time=f"{base:%H}00", **GRID))


def build_beds(rows):
    # hvec는 응급실 빈 병상 수. 대기 환자가 많으면 음수로도 온다.
    return {"beds": {r["hpid"]: {"free": int(r["hvec"]), "at": r.get("hvidate", "")} for r in rows if r.get("hvec")}}


def beds():
    return build_beds(call(NMC + "ErmctInfoInqireService/getEmrrmRltmUsefulSckbdInfoInqire", STAGE1="인천광역시"))


def places(rows, tel="dutyTel1"):
    out = [{"id": r["hpid"], "name": r["dutyName"], "tel": re.sub(r"^0\d+-(1[568]\d\d-\d{4})$", r"\1",  # 032-1899-2220처럼 대표번호에 지역번호가 붙어 온다
                          r.get(tel) or r.get("dutyTel1", "")),
            "addr": r.get("dutyAddr", ""), "km": km(r),
            # 월~일, 공휴일 순서의 [여는 시각, 닫는 시각]. 쉬는 날은 null
            "time": [[s, c] if (s := r.get(f"dutyTime{i}s")) and (c := r.get(f"dutyTime{i}c")) else None
                     for i in range(1, 9)]} for r in rows]
    return sorted((p for p in out if p["km"] is not None), key=lambda p: p["km"])


def clinics():
    er = places(call(NMC + "ErmctInfoInqireService/getEgytListInfoInqire", Q0="인천광역시"), "dutyTel3")
    for p in er:
        del p["time"]
    return {"er": er[:6],
            "baby": places(call(NMC + "HsptlAsembySearchService/getBabyListInfoInqire", Q0="인천광역시"))[:5],
            "pharmacy": places(call(NMC + "ErmctInsttInfoInqireService/getParmacyListInfoInqire",
                                    Q0="인천광역시", Q1="연수구"))}


# 단지: (K-apt 단지코드, 주거전용면적 합계 ㎡). 2026-12-29 K-apt에서 확인
KAPT = {"1단지": ("A10027925", 66178.3499), "2단지": ("A10027929", 66029.6299), "3단지": ("A10027930", 45845.77)}
FEES = {"전기": "Electricity", "수도": "Water", "난방": "Heat", "온수": "HotWater"}


def month(ym, back):
    n = int(ym[:4]) * 12 + int(ym[4:]) - 1 - back
    return f"{n // 12}{n % 12 + 1:02d}"


def build_fee(body):
    """공용과 전용을 더한 단지 전체 금액. 아직 공개되지 않은 달은 None"""
    head = body["response"]["header"]
    if head["resultCode"] != "00":
        raise RuntimeError(head["resultMsg"])
    item = body["response"]["body"]["item"]
    parts = [v for k, v in item.items() if k not in ("kaptCode", "kaptName")]
    return None if None in parts else sum(map(int, parts))


def month_fees(code, ym):
    out = {}
    for name, op in FEES.items():
        query = urllib.parse.urlencode({"serviceKey": api_key(),
                                        "kaptCode": code, "searchDate": ym})
        url = f"https://apis.data.go.kr/1613000/AptIndvdlzManageCostServiceV3/getHsmp{op}CostInfoV3?{query}"
        with urllib.request.urlopen(url, timeout=30) as res:
            out[name] = build_fee(json.load(res))
        if out[name] is None:
            return None
    return out


def fees():
    out = {}
    for danji, (code, area) in KAPT.items():
        for back in range(1, 7):
            ym = month(f"{datetime.now():%Y%m}", back)
            if now := month_fees(code, ym):
                break
        else:
            raise RuntimeError(danji + " 최근 6개월 자료 없음")
        out[danji] = {"area": area, "ym": ym, "now": now,
                      "prev": month_fees(code, month(ym, 1)), "year": month_fees(code, month(ym, 12))}
    return {"danji": out}


# 파일 이름: (받는 함수, 다시 받는 간격 초). 병상은 하루 288번으로 한도 1,000번 안에 든다.
JOBS = {"weather": (weather, 1800), "beds": (beds, 300), "clinics": (clinics, 86400),
        "fees": (fees, 86400)}


def load(name):
    try:
        return json.loads((SITE / f"{name}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(name, data):
    tmp = SITE / f"{name}.tmp"
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(SITE / f"{name}.json")


def due(old, every, now):
    """받은 지 every초가 지났으면 True. 실패한 뒤에는 5분(하루 자료는 1시간) 쉬어 호출 한도를 지킨다."""
    since = lambda key: now - old.get(key, 0) / 1000 + 30
    return since("updated") >= every and since("tried") >= max(300, every / 24)


def refresh():
    """때가 된 것만 받는다. 시각은 저장된 파일에서 읽으므로 매번 새로 켜지는 GitHub에서도 맞다. 실패하면 지난 자료를 둔다."""
    for name, (job, every) in JOBS.items():
        old = load(name)
        if not due(old, every, time.time()):
            continue
        try:
            save(name, {"updated": int(time.time() * 1000), **job()})
            print(name, "갱신 완료", flush=True)
        except Exception as e:
            if old:
                save(name, {**old, "tried": int(time.time() * 1000)})
            print(name, "갱신 실패, 지난 정보 유지:", reason(e), flush=True)


def test():
    assert grid(37.5665, 126.9780) == (60, 127)  # 서울시청, 가이드 예시와 같은 칸
    assert grid(*HOME) == (GRID["nx"], GRID["ny"]), grid(*HOME)
    f = lambda t, c, v: {"fcstDate": "20270101", "fcstTime": t, "category": c, "fcstValue": v}
    w = build_weather([{"category": c, "obsrValue": v} for c, v in (("T1H", "-1.2"), ("REH", "55"), ("WSD", "3"), ("PTY", "0"))],
                      [f("0600", "TMN", "-5.0"), f("0600", "TMP", "-5"), f("0600", "SKY", "1"), f("0600", "PTY", "0"),
                       f("1500", "TMX", "2.0"), f("1500", "TMP", "2"), f("1500", "PTY", "3"), f("1500", "POP", "60")])
    assert w["now"] == {"temp": -1.2, "hum": 55, "wind": 3.0, "rain": ""}
    assert [h["sky"] for h in w["hours"]] == ["맑음", "눈"]
    assert w["days"] == [{"date": "20270101", "min": -5, "max": 2, "pop": 60}]
    assert build_beds([{"hpid": "A", "hvec": "-2", "hvidate": "x"}, {"hpid": "B"}]) == {"beds": {"A": {"free": -2, "at": "x"}}}
    row = {"hpid": "A", "dutyName": "약국", "dutyTel1": "1", "dutyTime1s": "0900", "dutyTime1c": "1800"}
    p = places([row | {"wgs84Lat": "37.40", "wgs84Lon": "126.6315"}, row | {"wgs84Lat": "37.384", "wgs84Lon": "126.6315"}, row])
    assert [x["km"] for x in p] == [.1, 1.8] and p[0]["time"] == [["0900", "1800"]] + [None] * 7
    assert places([row | {"wgs84Lat": "37.4", "wgs84Lon": "126.6", "dutyTel1": "032-1899-2220"}])[0]["tel"] == "1899-2220"
    assert [month("202701", n) for n in (0, 1, 12)] == ["202701", "202612", "202601"]
    fee = lambda c, p: {"response": {"header": {"resultCode": "00"}, "body": {"item": {"kaptCode": "A", "kaptName": "B", "electC": c, "electP": p}}}}
    assert build_fee(fee("16297110", "43411680")) == 59708790 and build_fee(fee(None, None)) is None
    assert due({}, 300, 1e9) and due({"updated": 1e12 - 280e3}, 300, 1e9) and not due({"updated": 1e12 - 200e3}, 300, 1e9)
    assert not due({"updated": 0, "tried": 1e12 - 600e3}, 86400, 1e9) and due({"updated": 0, "tried": 1e12 - 3600e3}, 86400, 1e9)
    print("날씨·병원·관리비 점검 통과")


if __name__ == "__main__":
    test() if "--test" in sys.argv else refresh()
