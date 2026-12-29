// node check_bus.mjs : 버스 서버(bus-server)를 인터넷 없이 점검한다
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { GG_SEC, parse3002, parseBus, STOPS, TAGO_SEC } from "./bus-server/bus.mjs";
import * as main from "./bus-server/worker.mjs";

const { default: worker, BusCache } = main;
assert.deepEqual(Object.keys(main).sort(), ["BusCache", "default"], "Cloudflare가 거부할 수 있는 값을 내보냄");

const read = f => readFileSync(new URL(f, import.meta.url), "utf8");
const ids = text => [...new Set(text.match(/ICB\d+/g))].sort();
assert.deepEqual([...STOPS].sort(), ids(read("./site/index.html")), "화면과 버스 서버의 정류소가 다름");
assert.deepEqual([...STOPS].sort(), ids(read("./update.py")), "update.py와 버스 서버의 정류소가 다름");

const tago = item => ({ response: { header: { resultCode: "00" }, body: { items: item === "" ? "" : { item } } } });
const late = { routeno: 58, arrtime: "500", arrprevstationcnt: "3" }, soon = { ...late, routeno: "순환46", arrtime: "90" };
assert.deepEqual(parseBus(tago([late, { ...soon, arrtime: "19" }])), [{ route: "58", sec: 500, left: 3 }]);
assert.equal(parseBus(tago(soon)).length, 1);
assert.deepEqual([parseBus(tago("")), parseBus(tago([]))], [[], []]);
assert.throws(() => parseBus({ OpenAPI_ServiceResponse: {} }));
const row = { routeName: 3002, predictTimeSec1: 695, locationNo1: 7, predictTimeSec2: "", locationNo2: "" };
const gg = (rows, resultCode = 0) => ({ response: { msgHeader: { resultCode }, msgBody: { busArrivalList: rows } } });
assert.deepEqual(parse3002(gg([row, { ...row, routeName: 8 }])), [{ route: "3002", sec: 695, left: 7 }]);
assert.deepEqual(parse3002({ response: { msgHeader: { resultCode: 4 } } }), []);
assert.throws(() => parse3002(gg([], 22)));

// 하루 한도: 모든 정류소를 24시간 내내 봐도 넘지 않는다
assert.ok(STOPS.length * 86400 / TAGO_SEC < 10000 && 2 * 86400 / GG_SEC < 1000);

// 시계와 공공 API를 흉내 내 저장, 동시 요청, 실패를 본다
let now = 1e12, asked = [], down = false;
Date.now = () => now;
console.log = () => {};
globalThis.fetch = async url => {
  asked.push(url.includes("6410000") ? "gg" : "tago");
  if (down) return new Response("x", { status: 500 });
  return Response.json(url.includes("6410000") ? gg(row) : tago([late]));
};
const data = new Map(), storage = { get: async k => data.get(k), put: async (k, v) => void data.set(k, v) };
let cache = new BusCache({ storage }, { DATA_GO_KR_KEY: "k" });
const env = { BUS: { idFromName: x => x, get: () => ({ fetch: r => cache.fetch(r) }) } };
const get = (path, init) => worker.fetch(new Request("https://x" + path, init), env);
const S = "/bus/ICB364000441";

const both = await Promise.all([get(S), get(S), get(S)]);
assert.deepEqual(asked.sort(), ["gg", "tago"], "동시 요청이 여러 번 조회됨");
assert.equal(both[0].headers.get("access-control-allow-origin"), "*");
assert.deepEqual(await both[0].json(), { updated: 1e12, buses: [{ route: "58", sec: 500, left: 3 }, { route: "3002", sec: 695, left: 7 }] });
cache = new BusCache({ storage }, { DATA_GO_KR_KEY: "k" }); // 저장소가 다시 켜져도 이어 쓴다
now += 60e3; asked = [];
await get(S);
assert.deepEqual(asked, []);
now += 40e3;
assert.equal((await (await get(S)).json()).buses.find(b => b.route === "3002").sec, 595, "먼저 받은 3002번 시간을 맞추지 않음");
assert.deepEqual(asked, ["tago"]);
now += 200e3; down = true; asked = [];
assert.equal((await get(S)).status, 502);
assert.equal((await get(S)).status, 502);
assert.equal(asked.length, 2, "실패를 기억하지 않음");
asked = [];
assert.equal((await get("/bus/ICB999")).status, 404);
assert.equal((await get("/")).status, 404);
assert.equal((await get(S, { method: "POST" })).status, 405);
assert.deepEqual(asked, []);
process.stdout.write("버스 서버 점검 통과\n");
