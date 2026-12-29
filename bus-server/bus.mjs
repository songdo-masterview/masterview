// 버스 서버의 정류소, 조회 간격, 자료 읽기. 규칙은 update.py의 parse_bus, parse_3002와 같다. 한쪽을 고치면 다른 쪽도 고친다.
export const STOPS = ["ICB364000578", "ICB364000561", "ICB364000695", "ICB364000697", "ICB364000714", "ICB364000700",
  "ICB364000441", "ICB364000442", "ICB364000694"];
// 24시간 내내 봐도 한도 안쪽: 9곳 x 960번 = 8,640 (한도 10,000), 2곳 x 480번 = 960 (한도 1,000)
export const TAGO_SEC = 90, GG_SEC = 180;
const GONE_SEC = 20; // 지나간 버스가 8~19초인 채 몇 분씩 남는다

const list = x => Array.isArray(x) ? x : x ? [x] : [];
const num = x => {
  if (x === "" || x == null || !Number.isFinite(Number(x))) throw new Error("숫자가 아닌 값");
  return Number(x);
};

export function parseBus(body) {
  const head = (body.response ?? body).header ?? {};
  if (head.resultCode !== "00") throw new Error(`버스 API 오류 ${head.resultCode}: ${head.resultMsg}`);
  return list(body.response.body.items?.item)
    .map(r => ({ route: String(r.routeno), sec: num(r.arrtime), left: num(r.arrprevstationcnt) }))
    .filter(b => b.sec >= GONE_SEC);
}

export function parse3002(body) {
  const head = body.response?.msgHeader ?? {};
  if (![0, 4].includes(head.resultCode)) throw new Error(`경기 버스 API 오류 ${head.resultCode}: ${head.resultMessage}`); // 4는 결과 없음
  return list(body.response.msgBody?.busArrivalList).filter(r => String(r.routeName) === "3002")
    .flatMap(r => [1, 2].filter(n => r["predictTimeSec" + n] !== "")
      .map(n => ({ route: "3002", sec: num(r["predictTimeSec" + n]), left: num(r["locationNo" + n]) })));
}
