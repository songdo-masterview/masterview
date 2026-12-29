// node check_clinic.mjs : 약국 영업 여부 계산을 심야·공휴일 경계에서 점검한다
import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
const html = readFileSync("site/index.html", "utf8");
const openNow = new Function(html.match(/const minOf.*/)[0] + "\n" + html.match(/const clock.*/)[0] + "\n" + html.match(/const slotOf.*/)[0] + "\n" + html.match(/function openNow[\s\S]*?\n}/)[0] + "; return openNow;")();
const t = [["0900", "1800"], ["0900", "2600"], ["2000", "0100"], ["0000", "2400"], ["0900", "1830"], null, null, ["1000", "1300"]];
const at = d => openNow(t, ["2027-01-01"], new Date(d + ":00+09:00"));
assert.equal(at("2027-01-04T17:59"), "18시까지");
assert.equal(at("2027-01-04T18:00"), "");
assert.equal(at("2027-01-06T01:59"), "2시까지");   // 화요일 26시까지
assert.equal(at("2027-01-07T00:30"), "24시간");
assert.equal(at("2027-01-06T23:00"), "1시까지");
assert.equal(at("2027-01-01T12:00"), "13시까지");  // 공휴일인 금요일
assert.equal(at("2027-01-02T12:00"), "");
console.log("약국 시간 점검 통과");
