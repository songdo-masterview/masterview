# 마스터뷰 생활정보

송도 더샵 마스터뷰 1, 2, 3단지 주민을 위한 모바일 웹입니다. 관리사무소나 건설사의 공식 서비스가 아닙니다.

- 자료: 한국환경공단, 기상청, 국립중앙의료원, 국토교통부, 경기도 (공공데이터포털), 인천1호선 시간표
- `site/`만 공개됩니다. 자료는 `.github/workflows/update.yml`이 5분마다 갱신합니다.
- 인증키는 저장소 Settings > Secrets and variables > Actions의 `DATA_GO_KR_KEY`에만 넣습니다.
- 버스는 `bus-server/`를 Cloudflare Workers에 올려 조회합니다. 인증키는 그곳의 비밀값 `DATA_GO_KR_KEY`에도 넣고, 받은 주소를 `site/index.html`의 `BUS_SERVER`에 적습니다.
- 이 PC에서 보기: `python update.py --serve` 후 http://localhost:8321
