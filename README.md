# 구직 지원 자동화 에이전트

JD를 넣으면 마스터 프로필과 대조해서 이력서 요약/자기소개서 초안을 쓰고,
사람이 한 번에 배치 승인을 하면 채용 플랫폼별로 병렬 에이전트를 띄워 실제
지원까지 진행하는 개인용 서비스입니다. 자연어 채팅 웹 UI가 주 인터페이스고,
DB(SQLite)에 대기열/대화 이력/프로필을 유저별로 저장합니다. 로컬 CLI도
dev/admin 용도로 남아있습니다.

> Claude Code로 이 저장소를 열어서 이어서 개발할 계획이라면 `CLAUDE.md`를
> 먼저 읽어주세요 - 절대 깨면 안 되는 설계 원칙(배치 승인 게이트, 크롤링/봇
> 탐지 우회 금지, dry-run 기본값)과 모듈별 상세 설명이 정리되어 있습니다.

## 아키텍처 요약

```
브라우저 (React 채팅 UI, frontend/)
  ↕ WebSocket 채팅 + REST(대기열/로그인)
FastAPI 백엔드 (src/api/)
  ↕
채팅 오케스트레이터 (Claude tool-use, src/chat/)
  ↕
LangGraph: ingest_graph(interrupt 승인 게이트) + executor_graph(플랫폼별 병렬 제출)
  ↕
SQLite DB (유저별 대기열/프로필/대화 이력) + Playwright(사용자 본인 세션 재사용)
```

자세한 모듈별 설명과 설계 결정 배경은 `CLAUDE.md`에 있습니다.

## 병렬 에이전트 구조

플랫폼(원티드, 사람인, 잡코리아, 링크드인...)마다 담당 에이전트가 하나씩
있고(`PlatformAgent`), 승인된 항목이 있는 플랫폼들의 에이전트가 **동시에**
지원 사이클을 돕니다 - 원티드 5건과 사람인 3건이 큐에 있으면 두 플랫폼이
순차가 아니라 병렬로 처리됩니다. 각 에이전트는 자기 플랫폼의 로그인 세션과
큐 항목만 건드리기 때문에, 한 플랫폼에서 에러가 나도(예: 아직 미구현인
링크드인) 다른 플랫폼 진행에는 영향이 없습니다. (LangGraph의 `Send()` API로
구현했고, 실제로 동시 실행되는지 타이밍 테스트로 검증했습니다 - 자세한 건
`CLAUDE.md`와 `src/graphs/executor_graph.py` 참고.)

## 이 도구가 하지 않는 것 (설계상 의도적으로 뺀 것들)

- **백그라운드 대량 자동 크롤링 없음.** 여러 채용 사이트를 스스로 알아서
  순회하며 공고를 긁어오는 스케줄러는 없습니다. 다만 사용자가 채팅으로
  "원티드에서 백엔드 찾아줘"처럼 **그 턴에 명시적으로 요청**하면, 에이전트가
  본인 로그인 세션으로 사람처럼 브라우저를 조작해 검색/열람하는 것은
  지원합니다 (`search_jobs`/`open_job_posting` 채팅 툴). "한 번 요청 = 한 번
  탐색"이라는 경계는 유지됩니다.
- **봇 탐지 우회 없음.** playwright-stealth 같은 탐지 회피 기법은 넣지
  않았습니다. 이 도구는 사용자 본인 계정으로 로그인한 세션을 그대로 재사용해서
  "사람이 브라우저로 하는 걸 대신 클릭해주는" 정도로만 동작합니다.
- **완전 무인 자동 제출 없음.** `drafted` 상태에서 `approved`로 넘어가려면
  반드시 사람이(웹 UI 버튼, 채팅으로 명시적 승인 의사, CLI의 `approve-batch`)
  승인해야 합니다. 이게 없으면 Executor는 아무것도 건드리지 않습니다.

## 왜 이렇게 설계했는가

채용 플랫폼 대부분은 이용약관에 자동화된 대량 지원을 금지하는 조항을 두고
있고, 적발되면 계정이 정지될 수 있습니다. 또 사람이 전혀 검토하지 않은
지원서가 그대로 나가면 오탈자, 잘못된 회사명, 엉뚱한 필드 매핑 같은 사고가
나도 아무도 못 막습니다. 그래서 "초안까지는 최대한 자동화하되, 최종 게이트는
사람이 쥔다"는 원칙으로 만들었습니다. 실행 기본값도 `dry-run`이라 실제 제출
버튼은 안 누르고 스크린샷만 남기니, 처음 몇 번은 꼭 dry-run으로 결과를
확인한 뒤에 실제 제출로 넘어가세요.

## 설치

```bash
# 백엔드
python -m venv venv
source venv/bin/activate  # Windows는 venv\Scripts\activate
pip install -r requirements.txt
python -m playwright install chromium

cp .env.example .env
# .env 파일 열어서 ANTHROPIC_API_KEY 채우기 (https://console.anthropic.com)
# SEED_USER_EMAIL / SEED_USER_PASSWORD로 로그인할 계정을 정해두세요 (기본값 그대로 써도 됨)

# 프론트엔드
cd frontend
npm install
cp .env.example .env   # 기본값(http://localhost:8000) 그대로 써도 됨
cd ..
```

## 사용법 (웹 채팅 UI, 주 인터페이스)

### 1. 서버 두 개 띄우기

```bash
uvicorn src.api.main:app --reload      # 터미널 1 - 백엔드 (http://localhost:8000)
cd frontend && npm run dev              # 터미널 2 - 프론트엔드 (http://localhost:5173)
```

브라우저에서 `http://localhost:5173`을 열고, `.env`에 설정한
`SEED_USER_EMAIL`/`SEED_USER_PASSWORD`로 로그인합니다.

### 2. 마스터 프로필 만들기 (최초 1회)

채팅창에 "프로필을 만들고 싶어요" 같이 말하면 질문을 하나씩 던지는
인터뷰가 시작됩니다. 답변을 다 하면 정리된 프로필이 DB에 저장되고, 이후
모든 JD 매칭/초안 작성이 이 내용을 사실의 원천으로 씁니다.

### 3. 플랫폼 로그인 (최초 1회, 세션 만료 시 재실행)

사이드 패널의 "플랫폼 로그인"에서 로그인 버튼을 누르면 이 컴퓨터에서
브라우저 창이 새로 열립니다 (**프론트/백엔드가 같은 머신일 때만 동작**).
그 창에서 직접 로그인하고 "로그인 완료했어요"를 누르면 세션이 저장됩니다.
비밀번호 자체는 어디에도 저장되지 않습니다.

### 4. JD 넣고, 확인하고, 승인하고, 실행하기

채팅창에 JD URL이나 본문을 붙여넣으면 초안이 만들어지고, 그 자리에서
승인/건너뛰기 버튼이 뜹니다. 사이드 패널의 대기열에서 회사/직무/적합도/부족한
점을 확인할 수 있습니다. "전부 승인해줘"처럼 말하면 배치 승인이 되고,
"실행해줘"라고 하면 승인된 항목들을 dry-run으로 제출 실행합니다 (기본값).
결과를 확인한 뒤 "진짜로 제출해줘"처럼 명시적으로 확인해야 실제 제출로
넘어갑니다.

## 사용법 (CLI, 로컬 dev/admin 툴)

웹 UI 없이 빠르게 확인하고 싶을 때 씁니다. 시딩된 단일 유저를 그대로 씁니다.

```bash
python cli.py setup-profile
python cli.py login wanted

python cli.py add-jd --url "https://www.wanted.co.kr/wd/12345"
python cli.py add-jd --text "여기에 JD 본문 붙여넣기"
python cli.py add-jd --image ./screenshot.png

python cli.py list
python cli.py list --status drafted

python cli.py approve-batch          # drafted 전부 승인
python cli.py approve-batch --id ab12cd34 --id ef56gh78   # 일부만 승인
python cli.py skip ab12cd34          # 이 건은 지원 안 함

python cli.py run-executor                       # dry-run, 승인된 항목이 있는 플랫폼 전부 병렬 처리
python cli.py run-executor --headed               # 브라우저 창 보면서 확인
python cli.py run-executor --live                  # 실제 제출
python cli.py run-executor --live --resume-file ./내이력서.pdf
python cli.py run-executor --platform wanted       # 특정 플랫폼만
```

`data/screenshots/<유저id>/`에 각 단계 스크린샷이 남으니 뭔가 이상하면
거기서 확인하세요.

## 새 플랫폼 추가하기

`src/platforms/wanted.py`(구현됨) 또는 `src/platforms/saramin.py`(스텁)를
참고해서 `PlatformAdapter`를 상속한 새 클래스를 만들고 `@register` 데코레이터만
붙이면 됩니다. `src/platforms/generic_filler.py`의 라벨 매칭 로직을 그대로
재사용할 수 있습니다. 셀렉터는 사이트마다 다르므로 `playwright codegen <url>`
로 직접 확인하고 채워 넣는 걸 권장합니다. 등록만 해두면 별도 설정 없이
자동으로 병렬 실행 대상에 포함됩니다 - `executor_graph`가 큐에서 그 플랫폼의
`approved` 항목을 발견하면 알아서 에이전트를 띄웁니다.

현재 `saramin`, `jobkorea`, `linkedin`은 레지스트리에 등록만 되어 있고
`fill_and_submit`은 `NotImplementedError`를 던지는 스텁 상태입니다 (셀렉터
미검증). 실제 사용 전에 구현이 필요합니다.

## 알려진 한계

- `wanted.py`의 셀렉터, `search_jobs`의 검색 URL/셀렉터 모두 실제 DOM을
  검증하지 않은 추정치로 시작점만 잡아둔 것입니다. 반드시 dry-run으로
  먼저 확인하세요.
- `saramin`/`jobkorea`/`linkedin` 어댑터는 아직 미구현 스텁입니다.
- 회사마다 다른 자기소개서 문항(예: "협업 경험을 서술하시오")은 라벨 매칭만으론
  자동으로 못 채웁니다. 이런 필드가 있으면 Executor가 제출을 강행하지 않고
  사람에게 넘깁니다.
- 인증이 최소 구성입니다 (시딩 유저 1명 + 서명 쿠키). 로컬호스트 전용 단계
  기준이고, 클라우드에 올리기 전에 반드시 강화해야 합니다.
- 헤드풀 브라우저 로그인은 프론트/백엔드/사용자가 전부 같은 머신에 있을 때만
  동작합니다.
- 여러 **프로세스**를 동시에 띄우는 상황(예: cron으로 겹쳐 실행)까지는 완전히
  보호되지 않습니다 (SQLite WAL+busy_timeout이 어느 정도 완화하지만, 채팅
  세션/로그인 진행 상태 같은 인메모리 상태는 프로세스 하나 전제입니다).
- 클라우드 배포(Postgres, 실제 호스팅, HTTPS)는 다음 단계로 미뤄뒀습니다 -
  지금은 로컬 SQLite + 로컬 파일시스템입니다.
