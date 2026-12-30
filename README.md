# 마스터뷰 생활정보

송도 더샵 마스터뷰 1, 2, 3단지 주민을 위한 모바일 웹입니다. 관리사무소나 건설사의 공식 서비스가 아닙니다.

- 자료: 한국환경공단, 기상청, 국립중앙의료원, 국토교통부, 경기도 (공공데이터포털), 인천1호선 시간표
- 화면은 `site/`를 GitHub Pages로 공개합니다.
- 자료는 `api/data.py`(Vercel 서울 서버)가 받아 줍니다. 서버가 안 되면 `.github/workflows/update.yml`이 하루 네 번 저장한 자료를 씁니다.
- 인증키는 Vercel 환경변수와 GitHub Actions 비밀값의 `DATA_GO_KR_KEY`에만 넣습니다.
- 이 PC에서 보기: `python update.py --serve` 후 http://localhost:8321
