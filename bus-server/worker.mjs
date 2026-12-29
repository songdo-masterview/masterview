// 버스 도착 정보를 대신 조회해 주는 Cloudflare Worker. 인증키는 비밀값 DATA_GO_KR_KEY에만 둔다.
// Cloudflare는 이 파일이 내보내는 값을 모두 실행 대상으로 보므로 상수와 함수는 bus.mjs에 둔다.
import { GG_SEC, parse3002, parseBus, STOPS, TAGO_SEC } from "./bus.mjs";

const TAGO = "https://apis.data.go.kr/1613000/ArvlInfo/GetSttnAcctoArvlPrearngeInfoList";
const GYEONGGI = "https://apis.data.go.kr/6410000/busarrivalservice/v2/getBusArrivalListv2";
const GG_STOPS = { ICB364000441: "164000441", ICB364000442: "164000442" };

// 전 세계에 하나만 떠 있는 저장소. 모든 이용자가 같은 조회 결과를 나눠 쓴다
export class BusCache {
  constructor(state, env) {
    this.storage = state.storage;
    this.env = env;
    this.asking = new Map();
  }

  // {at, buses}. 실패하면 buses가 null이고, 실패도 sec초 기억해 한도를 아낀다
  async cached(name, sec, url, params, parse) {
    const old = await this.storage.get(name);
    if (old && Date.now() - old.at < sec * 1000) return old;
    if (!this.asking.has(name)) this.asking.set(name, this.ask(name, url, params, parse).finally(() => this.asking.delete(name)));
    return this.asking.get(name); // 동시에 온 요청은 한 번만 조회한다
  }

  async ask(name, url, params, parse) {
    const got = { at: Date.now(), buses: null }, key = decodeURIComponent((this.env.DATA_GO_KR_KEY ?? "").trim());
    try {
      if (!key) throw new Error("인증키가 없음");
      const res = await fetch(`${url}?${new URLSearchParams({ serviceKey: key, ...params })}`, { signal: AbortSignal.timeout(10000) });
      if (!res.ok) throw new Error("HTTP " + res.status);
      got.buses = parse(await res.json());
      got.at = Date.now();
    } catch (e) {
      console.log(name, "조회 실패:", key ? String(e.message).replaceAll(key, "***") : e.message);
    }
    await this.storage.put(name, got);
    return got;
  }

  async fetch(request) {
    const stop = new URL(request.url).pathname.slice(5), gg = GG_STOPS[stop];
    const [incheon, gyeonggi] = await Promise.all([
      this.cached(stop, TAGO_SEC, TAGO, { _type: "json", pageNo: 1, numOfRows: 50, cityCode: 23, nodeId: stop }, parseBus),
      gg && this.cached("gg" + gg, GG_SEC, GYEONGGI, { format: "json", stationId: gg }, parse3002)]);
    if (!incheon.buses) return Response.json({ error: "버스 도착 정보를 받지 못함" }, { status: 502 });
    // 화면은 updated부터 지난 시간을 빼므로, 받은 때가 다른 3002번은 그 차이만큼 맞춰 준다
    const extra = (gyeonggi?.buses ?? []).map(b => ({ ...b, sec: b.sec + Math.round((gyeonggi.at - incheon.at) / 1000) }));
    return Response.json({ updated: incheon.at, buses: [...incheon.buses, ...extra].sort((a, b) => a.sec - b.sec) });
  }
}

export default {
  async fetch(request, env) {
    const headers = { "Access-Control-Allow-Origin": "*", "Cache-Control": "no-store" }, { pathname } = new URL(request.url);
    if (request.method !== "GET") return Response.json({ error: "GET만 됩니다" }, { status: 405, headers });
    // 우리 정류소가 아니면 저장소도 공공 API도 부르지 않는다
    if (!pathname.startsWith("/bus/") || !STOPS.includes(pathname.slice(5))) return Response.json({ error: "없는 정류소" }, { status: 404, headers });
    const res = await env.BUS.get(env.BUS.idFromName("all"), { locationHint: "apac" }).fetch(request);
    return new Response(res.body, { status: res.status, headers: { ...headers, "Content-Type": "application/json; charset=utf-8" } });
  },
};
