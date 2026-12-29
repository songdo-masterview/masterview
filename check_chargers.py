"""마스터뷰 1·2·3단지 충전기가 공공 API에 있는지 확인한다.

python check_chargers.py         키가 없으면 물어보고(화면에 안 보임) .key 파일에 저장
python check_chargers.py --test  인터넷 없이 자체 점검
"""
import getpass
import http.client
import io
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

URL = "https://apis.data.go.kr/B552584/EvCharger/getChargerInfo"
KEY_FILE = Path(__file__).with_name(".key")
RESULT_FILE = Path(__file__).with_name("result.txt")
PAGE_SIZE = 9999
DANJI = {"55": "1단지", "35": "2단지", "15": "3단지"}
STAT = {"1": "통신이상", "2": "사용가능", "3": "충전중", "4": "운영중지", "5": "점검중"}


def api_key():
    """GitHub에서는 비밀값(DATA_GO_KR_KEY), 이 PC에서는 .key 파일을 쓴다. 인코딩/디코딩 키 둘 다 받는다."""
    key = os.environ.get("DATA_GO_KR_KEY", "").strip() or (KEY_FILE.read_text().strip() if KEY_FILE.exists() else "")
    if not key:
        raise RuntimeError("인증키가 없음 (DATA_GO_KR_KEY 또는 .key)")
    return urllib.parse.unquote(key)


def reason(e):
    """기록에 남길 실패 이유. 403이 틀린 키인지 접속 차단인지는 응답 본문에만 나온다."""
    if not isinstance(e, urllib.error.HTTPError):
        return str(e)
    m = re.search(r"<errMsg>(\w+)", e.read(2000).decode(errors="replace"))
    return f"{e} ({m[1] if m else '공공데이터 오류 형식이 아님'})"


def get(url, timeout=20):
    """해외(GitHub)에서는 연결이 자주 끊겨 세 번까지 시도한다. 사이트가 거부한 응답(HTTPError)은 다시 묻지 않는다."""
    for left in (2, 1, 0):
        try:
            with urllib.request.urlopen(url, timeout=timeout) as res:
                return res.read()
        except urllib.error.HTTPError:
            raise
        except (OSError, http.client.HTTPException):
            if not left:
                raise
            time.sleep(2)


def danji(row):
    m = re.search(r"컨벤시아대로\s*274번길\s*(\d+)", row.get("addr", ""))
    if m and m[1] in DANJI:
        return DANJI[m[1]]
    # 주소가 지번으로만 등록된 충전소도 놓치지 않게 이름으로 한 번 더 찾는다
    return "단지 미확인" if "마스터뷰" in row.get("statNm", "").replace(" ", "") else None


def parse(xml):
    root = ET.fromstring(xml)
    code = root.findtext(".//resultCode") or root.findtext(".//returnReasonCode")
    if code != "00":
        msg = root.findtext(".//returnAuthMsg") or root.findtext(".//resultMsg")
        raise RuntimeError(f"API 오류 {code}: {msg}")
    rows = [{c.tag: (c.text or "").strip() for c in i} for i in root.iter("item")]
    return rows, int(root.findtext(".//totalCount") or 0)


def fetch(key):
    rows, page = [], 1
    while True:
        query = urllib.parse.urlencode({
            "serviceKey": urllib.parse.unquote(key),  # 인코딩/디코딩 키 둘 다 받는다
            "pageNo": page, "numOfRows": PAGE_SIZE, "zcode": "28", "zscode": "28185",
        })
        got, total = parse(get(f"{URL}?{query}", 30))
        rows += got
        if not got or len(rows) >= total:
            return rows
        page += 1


def report(rows):
    groups = defaultdict(list)
    for r in rows:
        if r.get("delYn") != "Y" and (d := danji(r)):
            groups[d, r.get("busiNm", "?"), r.get("statId", "?"), r.get("statNm", "?")].append(r)
    lines = [f"연수구 전체 {len(rows)}대 조회"]
    for (d, busi, stat_id, name), items in sorted(groups.items()):
        stats = Counter(STAT.get(r.get("stat"), "상태미확인") for r in items)
        detail = ", ".join(f"{k} {v}" for k, v in stats.items())
        updated = max(r.get("statUpdDt", "") for r in items)
        lines.append(f"{d} | {busi} | {name} ({stat_id}) | {len(items)}대 | {detail} | 최근 {updated}")
    if not groups:
        lines.append("마스터뷰 충전기를 찾지 못했습니다.")
    return "\n".join(lines)


def test():
    item = ("<item><statNm>{}</statNm><statId>A</statId><busiNm>플러그링크</busiNm>"
            "<addr>{}</addr><stat>{}</stat><delYn>N</delYn></item>")
    xml = ("<response><header><resultCode>00</resultCode></header><body><totalCount>4</totalCount><items>"
           + item.format("22BL", "인천 연수구 컨벤시아대로274번길 35", 2)
           + item.format("22BL", "인천 연수구 컨벤시아대로274번길 35", 9)
           + item.format("다른 곳", "인천 연수구 컨벤시아대로274번길 350", 2)
           + item.format("송도 더샵 마스터뷰", "인천 연수구 송도동 111", 3)
           + "</items></body></response>")
    rows, total = parse(xml)
    out = report(rows)
    assert total == 4 and "2단지 | 플러그링크 | 22BL (A) | 2대 | 사용가능 1, 상태미확인 1" in out
    assert "단지 미확인" in out and "다른 곳" not in out
    try:
        parse("<r><returnReasonCode>30</returnReasonCode><returnAuthMsg>BAD</returnAuthMsg></r>")
        raise AssertionError("오류 응답을 통과시킴")
    except RuntimeError as e:
        assert "30" in str(e)
    err = lambda body: urllib.error.HTTPError("u?serviceKey=비밀", 403, "Forbidden", {}, io.BytesIO(body))
    assert reason(err(b"<errMsg>SERVICE_KEY_IS_NOT_REGISTERED_ERROR</errMsg>")).endswith("(SERVICE_KEY_IS_NOT_REGISTERED_ERROR)")
    assert "아님" in reason(err(b"<html>")) and "비밀" not in reason(err(b""))
    real, tries, pause = urllib.request.urlopen, [], time.sleep
    def flaky(url, timeout):
        tries.append(url)
        if url == "403":
            raise err(b"")
        if len(tries) < 3:
            raise http.client.RemoteDisconnected("끊김")
        return io.BytesIO(b"ok")
    urllib.request.urlopen, time.sleep = flaky, lambda s: None
    try:
        assert get("u") == b"ok" and len(tries) == 3
        tries.clear()
        try:
            get("403")
            raise AssertionError("거부 응답을 통과시킴")
        except urllib.error.HTTPError:
            assert len(tries) == 1
    finally:
        urllib.request.urlopen, time.sleep = real, pause
    print("자체 점검 통과")


def main():
    if "--test" in sys.argv:
        return test()
    saved = KEY_FILE.exists()
    while True:
        key = KEY_FILE.read_text().strip() if saved else getpass.getpass("인증키를 붙여넣고 Enter (화면에 안 보임): ").strip()
        if not saved and not re.fullmatch(r"[A-Za-z0-9+/=%]{40,}", key):
            print(f"인증키 모양이 아닙니다 ({len(key)}글자 입력됨). 키를 다시 복사해 붙여넣어 주세요.")
            continue
        try:
            rows = fetch(key)
            break
        except urllib.error.HTTPError as e:
            msg = f"접속 거부 (HTTP {e.code}). 키가 맞는지, 활용신청이 승인됐는지 확인해 주세요."
        except (RuntimeError, OSError, ET.ParseError) as e:
            msg = f"조회 실패: {e}"
        if saved:
            sys.exit(msg)
        print(msg)
    if not saved:
        KEY_FILE.write_text(key)
    out = report(rows)
    RESULT_FILE.write_text(out, encoding="utf-8")
    print(out)


if __name__ == "__main__":
    main()
