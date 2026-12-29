// node check_subway.mjs : 화면의 다음 열차 계산을 자정·공휴일 경계에서 점검한다
import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
const html = readFileSync("site/index.html", "utf8"), table = JSON.parse(readFileSync("site/subway.json", "utf8"));
const nextTrains = new Function(html.match(/function nextTrains[\s\S]*?\n}/)[0] + "; return nextTrains;")();
const at = d => { const r = nextTrains(table, new Date(d + ":00+09:00")); return [r.holiday, ...r.ways.map(w => w.next[0]?.t)]; };
assert.deepEqual(at("2026-12-29T11:25"), [false, 693, 685]);
assert.deepEqual(at("2027-01-01T12:00"), [true, 724, 723]);      // 공휴일인 금요일
assert.deepEqual(at("2027-01-04T00:14"), [true, 1454, 1460]);    // 월요일 새벽은 일요일 시간표
assert.deepEqual(at("2027-01-04T00:59"), [true, undefined, undefined]);
assert.deepEqual(at("2027-01-04T03:01"), [false, 335, 352]);
console.log("지하철 점검 통과");
