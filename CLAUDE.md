# CLAUDE.md

이 파일은 Claude Code가 이 저장소에서 작업할 때 참고하는 컨텍스트입니다.

## 프로젝트가 뭔지

JD(채용공고)를 넣으면 마스터 프로필과 대조해서 이력서 요약/자기소개서
초안을 쓰고, 사람이 배치 단위로 한 번 승인하면 채용 플랫폼별로 병렬
에이전트를 띄워 실제 지원까지 진행하는 개인용 서비스입니다. 원래는
Typer 기반 로컬 CLI 도구였지만, 2026-08-16 세션에서 "자연어 채팅
인터페이스 + 세션/계정별 이력 메모리를 가진 서비스"로 재설계했습니다
(FastAPI 백엔드 + React 채팅 UI + SQLite DB + LangGraph
interrupt()/checkpointer). LangGraph로 오케스트레이션하고, Playwright로
브라우저를 자동화하고, Claude를 tool-use 기반 채팅 오케스트레이터와
JD 분석/작성 에이전트 양쪽에 씁니다.

기존 CLI(`cli.py`)는 DB/그래프 레이어를 직접 찌르는 얇은 로컬 dev/admin
도구로 남아있습니다 - 주 인터페이스는 웹 채팅 UI입니다. 재설계 배경과
Stage별 설계 결정, 그리고 가장 최근 계획은
`%USERPROFILE%\.claude\plans\imperative-toasting-hellman.md`에 있습니다 (이
계획 파일은 세션마다 그때그때의 최신 계획으로 덮어써집니다 - 2026-08-16
CLI→서비스 재설계, 2026-08-17 이력 원장 재설계, 2026-08-17 후반 커리어
관리 에이전트 계획 순으로 이미 여러 번 교체됐습니다. 지금 파일 내용은 가장
최근 것만 남아있고, 이전 계획들은 전부 실행 완료되어 아래 서술과 코드에
반영되어 있습니다).

**2026-08-17 방향 전환 (1차)**: 실사용 중 "플랫폼 자동 제출(Playwright로
지원하기 버튼까지 누르는 것)이 각 플랫폼이 공식 지원하는 기능이 아니고
셀렉터도 미검증 추정치라 리스크는 큰데 차별화 가치는 크지 않다"는 판단이
나왔습니다. 그래서 개발 우선순위는 제출 자동화가 아니라 **이력 원장(career
ledger)을 구조화하고, JD gaps를 근거로 에이전트가 원장을 계속 채우도록
유도하는 것**으로 옮겨갔습니다 (`src/profile_schema.py`의 `CareerLedger`,
`src/chat/tools.py`의 `update_profile_freeform`/`profile_status`). 제출
자동화 코드(`src/agents/executor.py`, `platform_agent.py`,
`src/platforms/*`) 자체는 그대로 남아있고 계속 동작합니다 - 우선순위가
옮겨간 것이지 폐기된 게 아닙니다.

**2026-08-17 방향 전환 (2차, 같은 날 후반)**: 사용자가 이 서비스의 최종
방향성을 "커리어 관리 에이전트"로 명확히 했습니다 - 구직 중이 아닐 때도
원장이 계속 채워져야 하고, 나중에 이직 시 JD별 이력서뿐 아니라 **연봉협상
근거 자료**도 뽑을 수 있어야 한다는 것. 본인이 지금까지 성과를 스스로
기록/어필하는 데 소극적이었다고 직접 밝혀서, "에이전트가 먼저 캐물어야
한다"는 요구로 이어졌습니다. 이번 세션에서 세 가지를 구현했습니다: (1)
**능동적 체크인** - `src/chat/orchestrator.py`의 `maybe_checkin()`이 WS
연결 직후, 원장이 오래(기본 7일) 안 바뀌었고 최근에 이미 물어본 적 없으면
(쿨다운 기본 24시간) 사용자가 먼저 말 걸기 전에 에이전트가 최근 업무를
물어봅니다 - 새 코드 경로 없이 기존 `run_turn()`을 합성 트리거 텍스트로
그대로 재사용합니다. (2) **성과 유도 질문**은 별도 메커니즘이 아니라 (1)의
트리거 텍스트에 `find_ledger_gaps()` 결과를 녹여 넣는 식으로 통합했습니다.
(3) **연봉협상 자료 생성** - `src/agents/negotiation_writer.py`의
`generate_negotiation_brief()`, 새 채팅 툴 `generate_negotiation_brief`.
자세한 설계는 아래 각 모듈 항목 참고.

## 절대 건드리면 안 되는 설계 원칙 (수정 요청 시 반드시 재확인)

이 원칙들은 여러 차례 사용자와 논의 끝에 명시적으로 결정된 것들입니다
(2번은 2026-08-16 서비스 재설계 세션에서 범위가 한 번 좁혀졌습니다).
"더 자동화해달라"는 요청이 와도, 아래 원칙을 깨는 방향이면 먼저 사용자에게
왜 이 원칙이 있는지 설명하고 확인을 받으세요.

1. **배치 승인 게이트 유지**: `drafted` → `approved` 전이는 반드시 사람의
   명시적 승인 행동(웹 UI의 승인 버튼, 채팅의 `approve_batch` 툴 호출, CLI의
   `approve-batch`)으로만 일어납니다. 이 전이는 오직
   `src/graphs/ingest_graph.py`의 `interrupt()`/checkpointer resume 한 곳을
   통해서만 이뤄지도록 설계되어 있습니다 - `src/db/queue_repo.py`에는
   의도적으로 `approve_batch()` 같은 직접 상태 변경 함수가 없습니다. 새
   코드를 추가할 때도 `drafted` 항목을 다른 경로로 `approved`로 바꾸지
   마세요.
2. **백그라운드/대량 자동 크롤링 금지** (2026-08-16 세션에서 범위 조정):
   여러 플랫폼을 에이전트가 알아서 스스로 순회하며 공고를 긁어모으는
   백그라운드 스케줄 작업은 여전히 금지입니다. 다만 **사용자가 채팅으로
   명시적으로 요청할 때마다** 에이전트가 Playwright로 (사용자 본인의 로그인
   세션을 재사용해) 사람처럼 브라우저 액션(검색, 클릭, 페이지 이동)을
   수행해 특정 플랫폼을 탐색/검색하는 것은 허용됩니다
   (`src/chat/browser_explore.py`의 `search_jobs`/`open_job_posting`). 경계는
   "한 번의 요청 = 한 번의 탐색 행동"입니다 - 자율 반복 실행이나 스케줄링은
   금지. `src/chat/orchestrator.py`의 시스템 프롬프트에 이 제약이 명시되어
   있습니다.
3. **봇 탐지 우회(스텔스) 기법 금지**: playwright-stealth 같은 라이브러리나
   지문 위장 기법을 추가하지 마세요. 사용자 본인의 로그인 세션(storage_state)
   을 재사용하는 것 이상의 우회는 하지 않습니다.
4. **`dry_run` 기본값은 항상 True**: `run_approved`, `PlatformAgent.run_cycle`,
   `executor_graph.run_executor`, CLI의 `run-executor`, `POST /executor/run`,
   채팅의 `run_executor` 툴 모두 기본이 dry-run이고, 실제 제출은 명시적 동의
   (CLI `--live` + confirm, 채팅 오케스트레이터의 명시적 확인 턴)가 있어야만
   일어납니다. 이 기본값을 바꾸지 마세요. **채팅 경로는 이 원칙이 시스템
   프롬프트 문구뿐 아니라 코드로도 강제됩니다** (2026-08-17 추가) -
   `src/chat/tools.py`의 `_user_confirmed_live_submission()`이 모델이 만든
   `tool_input`이 아니라 이번 턴에 사람이 실제로 입력한 원문(`user_text`)에
   "진짜로 제출" 같은 명시적 확인 문구가 있는지 직접 검사하고, 없으면
   `dry_run=false` 요청도 조용히 dry-run으로 강등합니다 - 모델이 시스템
   프롬프트를 무시하거나 착각해도 코드 레벨에서 막힙니다.

## 개발 환경 / 커맨드

```bash
# 백엔드
python -m venv venv && source venv/bin/activate   # Windows는 venv\Scripts\activate
pip install -r requirements.txt
python -m playwright install chromium
cp .env.example .env   # ANTHROPIC_API_KEY 채우기, SEED_USER_EMAIL/PASSWORD 확인

# 프론트엔드
cd frontend && npm install
cp .env.example .env   # 기본값(http://localhost:8000) 그대로 써도 됨

# 문법/임포트 확인 (실제 API 키나 브라우저 없이도 가능)
python -m py_compile cli.py src/*.py src/agents/*.py src/platforms/*.py \
  src/db/*.py src/graphs/*.py src/chat/*.py src/api/*.py src/api/routers/*.py
python -c "
import sys; sys.path.insert(0,'.')
from src.graphs.executor_graph import build_executor_graph
from src.checkpointer import open_checkpointer
build_executor_graph()
print('OK')
"
cd frontend && npx tsc -b && npm run build

# 서비스 실행 (주 인터페이스)
uvicorn src.api.main:app --reload            # 터미널 1: 백엔드 (http://localhost:8000)
cd frontend && npm run dev                    # 터미널 2: 프론트엔드 (http://localhost:5173)
# 브라우저에서 http://localhost:5173 접속, .env의 SEED_USER_EMAIL/PASSWORD로 로그인

# CLI (로컬 dev/admin 툴, README.md에 전체 흐름 있음)
python cli.py setup-profile
python cli.py login wanted
python cli.py add-jd --text "..."
python cli.py list
python cli.py approve-batch
python cli.py run-executor          # dry-run
python cli.py run-executor --live   # 실제 제출
```

이 저장소에는 아직 pytest 같은 형식적 테스트 스위트가 없습니다. 매 Stage마다
`DATA_DIR`/`CHECKPOINTER_DB_PATH` 환경변수를 임시 디렉토리로 돌리는 일회성
검증 스크립트로 확인해왔습니다 (`writer.run_writer_analysis`나 오케스트레이터의
`anthropic.AsyncAnthropic`을 monkeypatch해서 실제 API 키 없이 로직만 검증 -
이 프로젝트를 서비스로 재설계할 때 그렇게 검증했습니다). **중요**: 독립
스크립트(`asyncio.run()` 최상위)로 통과한 검증이 실제 FastAPI/uvicorn 서버
안에서도 똑같이 동작한다고 가정하지 마세요 - `src/graphs/executor_graph.py`의
sync Playwright 노드가 정확히 이 이유로 한 번 깨졌었습니다 (아래 "알려진
한계" 참고). UI 변경은 실제로 프론트엔드/백엔드를 둘 다 띄우고 브라우저로
클릭해서 확인하세요.

## 아키텍처 한눈에 보기

```
브라우저(React, frontend/)
  │  로그인(쿠키 세션) + WebSocket 채팅 + REST(대기열 카드, 로그인 버튼)
  ▼
FastAPI (src/api/)
  ├─ routers/auth.py      쿠키 세션 로그인/로그아웃
  ├─ routers/chat.py      POST/GET /chat/sessions, WS /chat/ws/{id}
  ├─ routers/queue.py     대기열 CRUD, JD 인입, 승인/스킵 (전부 그래프 경유)
  ├─ routers/executor.py  POST /executor/run (dry_run 기본 True)
  ├─ routers/platforms.py 로그인 상태/시작/확인
  └─ routers/profile.py   마스터 프로필 조회/수정
        │
        ▼
채팅 오케스트레이터 (src/chat/orchestrator.py)
  Claude tool-use 루프 (anthropic.AsyncAnthropic) - src/chat/tools.py의 툴들을
  Stage 1~3 함수로 직접 디스패치 (내부 HTTP 없음)
        │
        ▼
  ┌─────────────────────────────┐     ┌──────────────────────────────────┐
  │ ingest_graph (interrupt())   │     │ executor_graph (Send() 팬아웃)     │
  │ normalize → writer →         │     │ 플랫폼마다 PlatformAgent 하나씩    │
  │ approval_gate(멈춤) →        │     │ 동시 실행, DB에서 approved 항목    │
  │ mark_approved/skipped        │     │ 자동 감지                          │
  │ (src/graphs/ingest_graph.py) │     │ (src/graphs/executor_graph.py)    │
  └─────────────────────────────┘     └──────────────────────────────────┘
        │                                       │
        ▼                                       ▼
  src/checkpointer.py               src/agents/{writer,executor,platform_agent}.py
  (AsyncSqliteSaver,                src/platforms/{base,generic_filler,wanted,...}.py
   승인 게이트 상태 저장)                  │
        │                                       ▼
        ▼                          Playwright (사용자 본인 세션 재사용,
  src/db/ (SQLAlchemy, SQLite)      user_id별 storage_state/screenshot 디렉토리)
  User/Profile/QueueItem/
  PlatformSession/Conversation/
  Message - QueueItem.id가
  ingest_graph의 thread_id 역할도 겸함
```

**ingest_graph와 executor_graph는 의도적으로 분리된 그래프입니다.**
`interrupt()`/checkpointer는 오직 `drafted → approved` 승인 게이트에만 쓰고,
"지금 뭐가 대기 중인지" 조회하는 용도로는 절대 쓰지 않습니다 - `QueueItem`
테이블(DB)이 유일한 진실 공급원이고, checkpointer는 `QueueItem.id == thread_id`
로만 연결됩니다. 배치 승인("전부 승인해줘")은 DB에서 `drafted` id들을 조회한
뒤, 각 id에 대해 `ingest_graph`를 `Command(resume="approved")`로 동시에
(`asyncio.gather`) 재개하는 식으로 구현됩니다. 승인이 자동으로 제출까지
이어지지 않습니다 - "배치 승인"과 "실제 제출"은 여전히 분리된 두 액션입니다
(오늘의 웹 UI/채팅에서도 승인 따로, 실행 따로 - 이전 CLI의
approve-batch/run-executor 2단계 흐름과 같은 모델).

`executor_graph`의 플랫폼별 병렬 실행이 실제로 동시에 도는지는 `Send()` API로
검증했습니다 (4개 플랫폼에 각 1초 sleep을 넣고 측정 시 총 소요시간이 ~1초 -
순차였다면 ~4초). 다만 **이 검증은 반드시 실제 FastAPI/uvicorn 서버 컨텍스트
(TestClient 이상)에서 재확인해야 합니다** - 독립 스크립트에서의 결과가
그대로 옮겨간다고 가정하면 안 됩니다 (아래 "알려진 한계" 참고).

**브라우저 자동화 도구로 이 프론트엔드를 테스트할 때 주의**: chrome-devtools-mcp의
`fill` 툴이 이 앱의 React controlled input(예: `LoginScreen`의 이메일/비밀번호
필드)에 값을 넣어도 React state가 갱신되지 않아 실제로는 빈 값으로 남는 게
2026-08-17 이력 원장 재설계 검증 중 관찰됐습니다 (스크린샷/스냅샷 모두 성공
응답을 반환하지만 실제 화면엔 placeholder만 보임). 대신 `evaluate_script`로
네이티브 `HTMLInputElement.prototype.value` setter를 직접 호출한 뒤
`dispatchEvent(new Event('input', {bubbles: true}))`로 React의 합성 이벤트를
발생시키면 정상 동작합니다 (버튼 클릭도 `element.click()`으로 직접 트리거하는
편이 더 안정적이었음). claude-in-chrome 확장이 연결 안 돼 있을 때의 대체
경로로도 chrome-devtools-mcp를 씁니다.

## 패키지/모듈별 상세

### `cli.py` (루트 엔트리포인트, 로컬 dev/admin 툴)

Typer 기반 CLI. 시딩된 단일 유저(`_current_user_id()` → `src.db.bootstrap`)를
항상 기본으로 씁니다. 모든 커맨드가 async 그래프/DB 함수를 `asyncio.run()`으로
감싸서 호출합니다. `add-jd`/`approve-batch`/`skip`은 매번 새
`AsyncSqliteSaver`를 열어서(`src.checkpointer.open_checkpointer()`) 그래프를
재개하므로, 서로 다른 CLI 프로세스 호출 사이(`add-jd` 지금, `approve-batch`
며칠 뒤)에도 승인 대기 상태가 체크포인터 SQLite 파일에 그대로 남아 이어집니다.

- `setup-profile` — `src.setup_profile.run_interview(user_id)` 호출 (DB에 저장)
- `login <platform>` — `src.agents.executor.login(user_id, platform)` 호출,
  헤드풀 브라우저로 수동 로그인 후 세션 저장 (블로킹 `input()` 방식, 웹의
  `start_login`/`confirm_login`과는 별개 - 아래 executor.py 참고)
- `add-jd` — `src.graphs.ingest_graph.start_ingest()` 호출 (interrupt까지 실행)
- `list` — `src.db.queue_repo.list_items()` 결과를 표로 출력
- `approve-batch`/`skip` — `src.graphs.ingest_graph.resume_ingest()`를
  drafted 항목들에 동시 호출 (배치 승인 게이트)
- `run-executor` — `src.graphs.executor_graph.run_executor()` 호출 (플랫폼별 병렬)

### `src/state.py`

LangGraph `ingest_graph`가 쓰는 상태 스키마(`GraphState`, `JDInput`,
`FitAnalysis`, `Draft`, `ApplicationStatus`). `GraphState`에 `user_id`(DB/조회
스코핑용)와 `decision`(approval_gate의 interrupt 재개값)이 추가되었습니다.
`executor_graph`의 상태(`MultiPlatformState`)는 `src/graphs/executor_graph.py`에
따로 정의되어 있습니다.

### `src/db/` (SQLAlchemy, SQLite - 로컬 우선 단계)

- `models.py` — `User`, `Profile`, `QueueItem`, `PlatformSession`,
  `Conversation`, `Message`, `CheckinState`(2026-08-17 후반 신규). 전부
  `user_id`로 스코핑됨. `QueueItem.id`가 LangGraph의 `thread_id`도 겸합니다.
  `QueueItem`은 `reasoning`/`matched_strengths`/`gaps`도 저장합니다 (예전
  `queue_store.json`에는 없던 필드 - 웹 승인 UI가 근거를 보여줘야 해서
  추가). `Profile.data`는 `JSON` 컬럼(예전엔 `markdown_text: Text`) -
  `src/profile_schema.py`의 `CareerLedger.model_dump(mode="json")` 결과를
  통째로 저장합니다. 정규화된 여러 테이블이 아니라 단일 JSON 컬럼을 쓰는
  이유는 `profile_repo.py` 상단 docstring 참고 (사용자 1명, 쓰기 빈도 낮음,
  갭 탐지도 파이썬에서 전체 객체를 순회하면 되므로 FK/CRUD 복잡도가 실익이
  없음). **`CheckinState`(user_id PK/FK, `last_checkin_at`)는 능동적
  체크인의 재알림 쿨다운 기록용 - `Profile`에 컬럼을 추가하지 않고 새
  테이블로 분리했습니다.** `bootstrap.create_all()`은
  `Base.metadata.create_all(bind=engine)`이라 없는 테이블만 새로 만들고
  있는 테이블에 컬럼을 추가(ALTER)하지 않습니다 - `Profile`에 컬럼을
  얹었다면 사용자의 기존 `data/app.db`엔 조용히 반영이 안 되고 그 컬럼을
  읽는 순간 `OperationalError: no such column`이 났을 겁니다. 새 테이블은
  `create_all()`이 정상적으로 만들어줍니다 (기존 `data/app.db` 복사본으로
  실측 검증함 - 기존 테이블/데이터 그대로, `checkin_states`만 새로 생김).
- `engine.py` — sync 엔진(`SessionLocal`, LangGraph 노드/CLI용)과 async
  엔진(`AsyncSessionLocal`, FastAPI 라우트용)이 같은 `./data/app.db` 파일
  하나를 가리킵니다. `PRAGMA journal_mode=WAL` + `busy_timeout`으로 동시
  쓰기를 보호합니다 - 예전 `queue_store.py`의 `threading.Lock`을 대체하는
  지점입니다.
- `queue_repo.py` — `queue_store.py`(삭제됨)와 같은 함수 시그니처 +
  `user_id` 인자. **`approve_batch()`가 의도적으로 없습니다** - 승인은 오직
  `ingest_graph`의 checkpoint resume을 통해서만 일어나야 배치 승인 게이트가
  한 곳에서만 지켜집니다.
- `profile_repo.py` — `get_ledger(user_id) -> CareerLedger`(항상 값 반환,
  가드 없음), `get_profile_text(user_id) -> str`(writer.py용 - 원장이
  실질적으로 비어있으면 `FileNotFoundError`, `is_ledger_effectively_empty()`
  기준), `save_ledger(user_id, ledger)`. 2026-08-17 이력 원장 재설계 전에는
  `markdown_text`(자유 텍스트) + `get_profile_text_raw()`였습니다 - 지금은
  `src/profile_schema.py`의 `CareerLedger`를 구조화 저장하고,
  `render_ledger_as_text()`(순수 포매터, LLM 호출 없음)로 텍스트를 만듭니다.
  **2026-08-17 후반 추가**: `get_profile_updated_at()`/`get_last_checkin_at()`
  /`mark_checkin_sent()`(능동적 체크인용, `orchestrator.maybe_checkin()`이
  씀). `_as_utc()` 헬퍼가 중요합니다 - SQLite는 타임존 정보를 안 보존해서,
  tz-aware(`datetime.now(timezone.utc)`)로 쓴 값도 읽으면 naive datetime으로
  돌아옵니다. `datetime.now(timezone.utc)`와 그냥 뺄셈하면
  `TypeError: can't subtract offset-naive and offset-aware datetimes`가
  나는데, 실제로 스크래치 검증 스크립트에서 이 에러를 만나서
  `get_profile_updated_at()`/`get_last_checkin_at()` 둘 다 반환 전에
  `_as_utc()`로 naive면 UTC로 간주해 tzinfo를 붙이도록 고쳤습니다.
- `chat_repo.py` — `Conversation`/`Message` CRUD. `Message.content`는
  Anthropic content-block 리스트를 그대로 저장합니다 (요약 텍스트 아님) -
  대화 재개 시 `tool_use`/`tool_result` 페어링이 정확해야 하기 때문.
- `bootstrap.py` — `create_all()`(스키마 생성, migrations 없음) +
  `seed_user()`(단일 유저 시딩, bcrypt 해시 - `passlib`가 아니라 `bcrypt`를
  직접 씀, 최신 `bcrypt`와 `passlib`의 호환성 문제 때문).

### `src/checkpointer.py`

`open_checkpointer()` - `AsyncSqliteSaver`를 `CHECKPOINTER_DB_PATH`
(기본 `./data/checkpoints.sqlite`)로 여는 팩토리. FastAPI는 lifespan에서
한 번 열어서 앱 수명 동안 재사용하고, CLI는 커맨드마다 새로 엽니다.

### `src/graphs/` (LangGraph 오케스트레이션의 중심)

- `ingest_graph.py` — `normalize → writer → approval_gate(interrupt()) →
  mark_approved/mark_skipped → END`. **핵심 제약**: `_approval_gate_node`는
  `interrupt()` 호출과 결과 반환 외에 절대 다른 로직을 넣으면 안 됩니다 -
  LangGraph는 재개 시 멈춰 있던 노드를 처음부터 다시 실행하므로, writer(비싼
  Claude 호출 + DB 삽입)와 한 노드에 있으면 재개할 때마다 중복 실행됩니다.
  `start_ingest(graph, user_id, jd_input) -> item_id`,
  `resume_ingest(graph, item_id, decision)`이 진입점입니다.
- `executor_graph.py` — 승인된 항목이 있는 플랫폼마다 `Send()`로
  `run_platform` 노드를 병렬 팬아웃. checkpointer가 필요 없습니다 (멈추지
  않는 그래프). **`run_executor()`는 `app.ainvoke()`를 직접 쓰지 않고
  `src/async_utils.py`의 `run_in_fresh_thread()`로 sync `app.invoke()` 전체를
  완전히 새 스레드에서 감쌉니다** - 실제 uvicorn 서버 안에서 `ainvoke()`를
  쓰면 내부 sync Playwright 노드가 `playwright._impl._errors.Error: ... Sync
  API inside the asyncio loop`로 깨지는 걸 실제 브라우저 테스트로 발견했기
  때문입니다 (아래 "알려진 한계" 참고).

### `src/async_utils.py` (Playwright ↔ asyncio 경계 유틸)

`run_in_fresh_thread(func, *args, **kwargs)` - Playwright의 sync API를 건드리는
모든 async 진입점(`executor_graph.run_executor()`, `chat/tools.py`의
`search_jobs`/`open_job_posting`, `platforms.py`/`chat/tools.py`의
`start_login`/`confirm_login` 바깥쪽 디스패치)이 `asyncio.to_thread()` 대신
이 함수를 씁니다. `asyncio.to_thread()`의 공유 스레드풀은 스레드를 재사용하는데,
아직 안 끝난 Playwright 인스턴스가 있는 스레드가 재사용되면 다른 Playwright
호출과 충돌합니다 - `run_in_fresh_thread()`는 매번 완전히 새
`threading.Thread`를 만들어서 이 충돌을 피합니다.

**단, `start_login()`/`confirm_login()`처럼 서로 다른 시점에 별도로 호출되는데
같은 브라우저를 계속 다뤄야 하는 경우는 `run_in_fresh_thread()`만으로는
부족합니다** - Playwright 객체는 자신을 만든 스레드에서만 조작 가능해서,
`start_login()`이 연 브라우저를 나중에(다른 스레드에서 실행되는)
`confirm_login()`이 건드리면 `cannot switch to a different thread` 에러가
납니다. 이런 "여러 호출에 걸쳐 같은 Playwright 객체를 계속 써야 하는" 경우는
`src/chat/login_sessions.py`의 `LoginWorker`(로그인 하나당 전담 스레드 +
작업 큐)처럼, 그 객체를 다루는 모든 작업을 항상 같은 하나의 스레드로
라우팅하는 별도 패턴이 필요합니다. 새 기능에서 이 패턴이 또 필요해지면
`LoginWorker`를 참고하세요.

옛 `src/graph.py`(두 그래프가 한 파일에 있었고, interrupt() 없이 JSON 상태값
방식이었던 버전)는 삭제되었습니다. 그 파일 상단의 "왜 interrupt()를 안
썼는지" 설계 노트가 스스로 "서버로 바꾸면 이 노트부터 업데이트하라"고 했던
것에 대한 답이 지금의 `src/graphs/`입니다.

### `src/chat/` (채팅 오케스트레이터 - cli.py를 대체하는 주 인터페이스)

- `orchestrator.py` — Claude tool-use 루프. **`anthropic.AsyncAnthropic`을
  씁니다** (`writer.py`/`setup_profile.py`의 sync `Anthropic`과 다름) - 이
  오케스트레이터는 FastAPI WebSocket 핸들러 안에서 직접 await되므로, sync
  클라이언트를 쓰면 Claude 응답을 기다리는 동안 이벤트 루프 전체(다른 채팅
  세션 포함)가 막힙니다. `writer.py`는 LangGraph가 sync 노드를 스레드풀로
  돌려주므로 sync 클라이언트로 둬도 괜찮습니다. 시스템 프롬프트에 이 파일
  맨 위의 "절대 건드리면 안 되는 설계 원칙" 4가지가 행동 제약으로 명시되어
  있습니다. 2026-08-17 이력 원장 재설계로 `add_jd` 결과의 `gaps`를 보고
  자연스럽게 프로필 보완을 유도하고, 사용자가 새 정보를 언급하면
  `update_profile_freeform`으로 반영하라는 가이드가 추가됐습니다 (스스로
  지어내거나 먼저 나서서 고치러 가지 않는다는 제약도 함께 명시 - 실제 채팅
  테스트로 이 가이드에 따라 자연스럽게 툴을 호출하는 것까지 확인함).
  사용자가 이력서 URL을 주면 `import_resume_from_url`로 가져오라는 가이드도
  같은 날 추가됐습니다. 파일 첨부(`ChatWindow.tsx`의 클립 버튼)가 접어
  넣는 `[첨부 파일: ...]` 형식을 인식해서 `update_profile_freeform`으로
  반영하되, 그 내용이 "텍스트를 추출하지 못했습니다" 안내 문구면(추출
  실패/빈 결과) 툴을 호출하지 말고 사용자에게 자연스럽게 설명하라는
  가이드도 있습니다 - 이 부분은 처음에 REST 레이어(`POST
  /chat/attachments`)가 직접 422로 실패시키는 방식이었다가, "결국
  LLM한테 보내야 하는데 왜 백엔드가 막냐"는 피드백을 받고 "REST는 항상
  성공하고, 실패 여부 판단과 설명은 전부 Claude에게 맡긴다"로
  바뀌었습니다 (`src/api/routers/chat.py` 참고).
  같은 날, `github.com/shareAI-lab/learn-claude-code`(에이전트 하네스
  교육 자료)의 s01/s03/s04/s08 챕터를 참고해 두 가지를 더 추가했습니다:
  (1) `_is_real_user_turn()`/`_compact_messages()` - `run_turn()`의 루프
  안에서 매 Claude API 호출 직전에 대화 이력이 `_COMPACT_CHAR_THRESHOLD`
  (6만자)를 넘으면 오래된 메시지를 트리밍합니다. **반드시 "진짜 사용자
  턴"(도구 결과가 아닌, 사람이 직접 입력한 새 메시지) 시작점에서만 잘라야**
  Anthropic API의 tool_use/tool_result 페어링 요구사항이 안 깨집니다 -
  아무 지점에서나 자르면 400 에러가 납니다. DB에 저장하는 전체 이력
  (`chat_repo`)은 그대로 두고, Claude에 보내는 지역 `messages` 변수만
  압축합니다. (2) `run_turn()`이 `chat_tools.dispatch()`에 `user_text`
  (이번 턴 사용자 원문)를 넘기기 시작했습니다 - 아래 `tools.py` 항목의
  dry_run 게이트가 이 값을 씁니다.

  **2026-08-17, 파일 첨부 기능 직후 추가**: `run_turn()`이
  `client.messages.create()`(비스트리밍) 대신 `client.messages.stream()`을
  씁니다. 실사용 중 "파일 첨부했는데 멈춘 것 같다"와 "이렇게 느릴 리가
  없는데 왜 느린지 모르겠다"는 연속된 두 피드백을 받고 원인을 추적한
  결과였다 - 둘 다 근본 원인이 같았다: 비스트리밍 호출은 모델이 응답
  전체(설명 텍스트 + 툴 호출 JSON)를 다 만들 때까지 프론트엔드가 아무
  이벤트도 못 받는데, 채팅창에는 이 "무응답 구간"을 사용자에게 보여줄
  방법이 전혀 없었다. 총 소요시간 자체는 스트리밍으로 바꿔도 크게 안
  줄지만(모델이 텍스트를 다 생성해야 하는 건 똑같으므로), 첫 토큰이
  오기까지의 체감 시간은 훨씬 짧아진다. `run_turn()`은 이제
  `{"type": "text_delta", "text": ...}` 이벤트를 토큰 단위로 yield하고
  (`stream.text_stream`), 툴 호출은 기존처럼 `stream.get_final_message()`로
  받은 완성된 메시지에서 처리한다 - `text_stream`은 text 타입 콘텐츠
  블록의 델타만 주고 tool_use 파라미터(input_json_delta)는 안 주므로,
  "언제 툴 호출 JSON이 완성됐는지"를 직접 파싱할 필요가 없다. 예전
  `{"type": "text", ...}` 이벤트(완성된 텍스트 블록 통째로)는 없앴다 -
  프론트가 델타를 받아서 직접 이어붙인다 (`ChatWindow.tsx`의
  `streamingIdRef` 참고). 같은 진단에서 프론트엔드에도 "보내고 나서 첫
  이벤트가 오기 전까지 아무 표시가 없는" 공백을 발견해서, 메시지 전송
  직후 첫 이벤트(`text_delta`/`tool_call`/`done` 아무거나)가 올 때까지
  타이핑 인디케이터(점 3개 애니메이션)를 보여주고 입력창/보내기 버튼을
  비활성화하도록 함께 고쳤다 - "지금 뭔가 처리 중"이라는 신호가 하나도
  없어서 전체가 멈춘 것처럼 보인다는 지적을 반영한 것.

  **능동적 체크인 (`maybe_checkin()`, 2026-08-17 후반, "커리어 관리
  에이전트" 방향 전환의 첫 구현)**: `routers/chat.py`의 `chat_ws()`가
  `websocket.accept()` 직후, 메인 루프 진입 전에 호출한다. 게이트 4개를
  전부 통과해야 발동한다 - (1) 원장이 비어있지 않음
  (`is_ledger_effectively_empty`), (2) `profile_repo.get_profile_updated_at()`
  이 `CHECKIN_THRESHOLD_DAYS`(기본 7일)보다 오래됨, (3)
  `profile_repo.get_last_checkin_at()`이 `CHECKIN_COOLDOWN_HOURS`(기본
  24시간)보다 오래됨 - **이게 없으면 재알림 버그가 생긴다**: `updated_at`만
  보고 게이팅하면 사용자가 체크인을 무시할 때마다(=`updated_at`이 계속
  stale로 남음) 새로고침(=지금 구조상 항상 새 빈 대화)마다 계속 다시
  물어보게 된다. (4) 이 대화(`conversation_id`)에 메시지가 아직 하나도
  없음 - 지금은 새로고침마다 새 빈 세션이 생겨서 항상 참이지만, 나중에
  세션 재사용이 생겨도 진행 중인 대화 중간에 체크인이 끼어들지 않게 하는
  안전장치. 4개 다 통과하면 `profile_repo.mark_checkin_sent()`를 호출하고
  `run_turn(user_text=<합성 트리거 텍스트>, ...)`을 **그대로** 호출한다 -
  새 코드 경로를 안 만든 이유: 합성 텍스트도 다른 사용자 턴과 똑같이
  `chat_repo.append_message(..., "user", ...)`로 저장되므로
  `_compact_messages()`의 `_is_real_user_turn()` 불변식이 안 깨지고,
  프론트엔드(`ChatWindow.tsx`)는 애초에 "사용자가 뭘 보냈는지"를 서버로부터
  받지 않고 자기가 보낸 걸 로컬에만 렌더링하므로 - `text_delta`/`tool_call`/
  `tool_result`/`done` 이벤트만 오가는 기존 프로토콜 그대로 **프론트 수정
  없이** 렌더링된다(합성 사용자 말풍선은 프론트에 아예 안 보임). 합성
  트리거 텍스트는 `[첨부 파일: ...]` 접두사와 같은 컨벤션으로
  `"[시스템: 능동적 체크인..."`으로 시작하고, `find_ledger_gaps()` 결과 중
  1~2개만 자연스럽게 녹여 넣는다(전부 나열 안 함) - SYSTEM_PROMPT에 이
  접두사 해석법을 안내하는 문단이 있다. 실 서버로 라이브 검증함:
  `profiles.updated_at`을 8일 전으로 세팅 → 로그인하니 assistant 말풍선
  하나로만 자연스럽게 먼저 말을 걺 → 새로고침해도 쿨다운 때문에 재발동
  안 함, 둘 다 확인.

  DB 컬럼을 추가하지 않고 새 테이블 `CheckinState`(`src/db/models.py`)로
  쿨다운을 관리하는 이유는 아래 "알려진 한계" 근처의 마이그레이션 안전성
  설명 대신 `models.py`의 `CheckinState` docstring 참고 -
  `bootstrap.create_all()`은 없는 테이블만 새로 만들고 있는 테이블에 컬럼을
  추가(ALTER)하지 않으므로, `Profile`에 컬럼을 얹으면 이미 만들어진
  `data/app.db`엔 조용히 반영이 안 되고 첫 접근 시 깨진다 - 실제로
  스크래치 스크립트로 기존 `data/app.db` 복사본에 대고 `create_all()`을
  돌려서 기존 테이블/데이터는 그대로고 `checkin_states`만 새로 생기는 것까지
  확인했다.

  **연봉협상 자료 생성 안내 문단**: SYSTEM_PROMPT에 사용자가 "연봉협상
  자료 만들어줘" 같은 요청을 하면 `generate_negotiation_brief` 툴을
  호출하라는 안내가 있다 (`src/agents/negotiation_writer.py` 항목 참고).

  **가입 직후 자동 온보딩 (`maybe_onboard()`, 2026-08-17 후반, 회원가입
  기능과 함께 추가)**: `maybe_checkin()`과 정확히 같은 패턴 - WS 연결
  직후 `routers/chat.py`가 `maybe_checkin` 다음에 이어서 호출한다. 게이트가
  `maybe_checkin`과 상호 배타적이다: `maybe_checkin`의 1번 게이트가
  "원장이 비어있지 않음"이라, 원장이 비어있으면 `maybe_checkin`은 이미
  아무것도 안 하고 반환한다 - `maybe_onboard`는 정반대(원장이 비어있음) +
  대화 이력이 비어있음, 이 두 조건만 본다. 통과하면
  `"[시스템: 신규 가입 온보딩..."` 합성 트리거로 `run_turn()`을 그대로
  호출한다 - **forced tool-use가 아니라 지시문 방식**을 의도적으로 골랐다
  (SYSTEM_PROMPT에 "환영 인사 후 update_profile을 answer 없이 호출"로
  안내). forced `tool_choice`를 썼다면 응답이 툴 호출 하나로만 나가서
  "환영합니다!" 같은 인사 텍스트가 같은 턴에 못 나왔을 것 - `update_profile`
  자체가 원래 "question이 오면 자연스럽게 물어보라"는 지시문 기반 계약이라
  (`tools.py`의 `update_profile` 항목 참고), 체크인/`[첨부 파일: ...]`과
  같은 대괄호 컨벤션을 그대로 따르는 게 자연스러웠다.

  **부수 효과(의도된 것, 버그 아님)**: 신규 가입자뿐 아니라 `data/app.db`를
  처음 만들 때 시딩되는 `SEED_USER_EMAIL` 유저도 원장이 비어있으면 로그인
  즉시 온보딩이 자동 시작된다 - 게이트가 "원장이 비어있는가"만 보지
  "신규 가입인가"를 안 보기 때문. 별도 코드 경로를 안 만든 데서 나오는
  자연스러운 결과라 그대로 뒀다. 실 서버로 라이브 검증함: 새 이메일로
  회원가입 → 폼이 사라지고 바로 채팅 화면 진입(별도 로그인 없음) → 사용자가
  아무 말도 안 했는데 "안녕하세요! 함께 커리어를 관리해 나갈 수 있게 되어
  기쁩니다 😊 먼저 기본 정보부터 여쭤볼게요..."로 자연스럽게 첫 부트스트랩
  질문을 물어보는 것까지 확인.
- `tools.py` — 툴 스키마(`writer.ANALYSIS_TOOL`과 같은 패턴) + `dispatch()`.
  `approve_batch`/`skip_items`는 항상 `status=="drafted"`로 먼저 필터링한
  뒤 `ingest_graph.resume_ingest()`를 거칩니다 (REST 레이어와 같은 안전장치).
  `update_profile`(최초 인터뷰 전용)과 `update_profile_freeform`(그 이후
  수시 업데이트용 - 대화 중 언급된 새 정보나 JD gaps에 대한 답변)이 분리되어
  있습니다. `profile_status`는 현재 원장 요약+gaps를 조회합니다
  (`find_ledger_gaps` 재사용). `import_resume_from_url`(2026-08-17 추가)은
  `src/resume_ingest.py`로 이력서 URL을 텍스트로 뽑아 `asyncio.to_thread`로
  블로킹 `requests` 호출을 감싼 뒤(이벤트 루프 안 막으려고 - Playwright가
  아니라 순수 HTTP라 `run_in_fresh_thread`/`LoginWorker`까지는 필요 없음)
  `profile_interview.merge_freeform()`으로 넘깁니다 - URL 전용이고, 파일
  첨부는 `ChatWindow.tsx`의 클립 버튼 + `routers/chat.py`의
  `POST /chat/attachments`가 처리합니다 (별도 툴 없음 - 아래 참고).
  `dispatch()`는 `user_text` 인자를 필수로
  받습니다(2026-08-17 추가) - `run_executor` 분기가
  `_user_confirmed_live_submission(user_text)`로 "모델이 만든 tool_input"이
  아니라 "사람이 이번 턴에 실제로 입력한 원문"에 명시적 확인 문구가 있는지
  코드로 직접 검사합니다 (원칙 4 참고). 위험한 툴이 하나뿐이라 별도 훅
  레지스트리(`PreToolUse` 이벤트 목록 같은 것)는 아직 만들지 않았고, 이
  분기 상단 체크 패턴을 그대로 씁니다 - 위험한 툴이 더 늘어나면 레지스트리로
  승격을 고려하라고 모듈 docstring에 남겨뒀습니다.
  `generate_negotiation_brief`(2026-08-17 후반 추가)는
  `negotiation_writer.generate_negotiation_brief()`를 그대로 호출하는
  얇은 래퍼입니다 - `add_jd`(이직용 JD 매칭)와는 다른 결과물이라는 걸
  description에 명시해서 JD 연봉조건 관련 질문과 안 헷갈리게 했습니다.
- `browser_explore.py` — `search_jobs()`/`open_job_posting()`. 원칙 2번의
  범위 조정으로 추가된 기능 - Playwright 기반(claude-in-chrome 아님, 백엔드
  헤드리스 프로세스가 독립적으로 호출 못 하는 도구라서). `search_jobs`의
  URL/셀렉터는 `wanted.py`처럼 미검증 추정치입니다.
- `profile_interview.py` — 진입점이 두 개입니다. `advance()`는
  `setup_profile.py`의 `QUESTIONS`/`BOOTSTRAP_SYSTEM_PROMPT`를 재사용해서
  채팅 턴 단위로 최초 부트스트랩 인터뷰를 진행합니다 (진행 상태는
  `conversation_id` → 몇 번째 질문인지를 담은 인메모리 딕셔너리 - 단일
  프로세스 전제, 재시작하면 진행 중이던 인터뷰는 날아갑니다).
  `merge_freeform(user_id, text)`는 기존 `CareerLedger` 전체 + 새 텍스트를
  Claude에게 주고 **원장 전체를 다시 구조화해서 통째로 반환**받아 저장합니다
  (부분 패치가 아님 - JSON patch/리스트 아이템 매칭 로직을 직접 구현할
  필요가 없고, 개인 원장 규모에서 토큰 비용 차이는 무의미하다는 판단).
  둘 다 `_call_ledger_tool()`(forced tool-use + `CareerLedger.model_validate()`)
  을 공유합니다.

  **`advance()`의 마지막 저장 단계, `_organize()`가 기존 원장을 병합한다
  (2026-08-17 후반, 회원가입 이름 미리 채우기 기능과 함께 추가/수정)**:
  회원가입 시 `routers/auth.py`의 `register()`가 이름이 있으면
  `contact.name`/`contact.email`만 채운 원장을 미리 저장해두는데,
  `advance()`가 인터뷰 완료 시 `_organize(answers)`만 호출해 처음부터
  새로 원장을 만들면 이 사전 정보가 통째로 사라진다. 그래서
  `advance()`가 `profile_repo.get_ledger(user_id)`로 기존 원장을 가져와
  `_organize(answers, existing)`에 같이 넘기고, `_organize()`는 `existing`
  이 있으면 `[이미 알고 있는 정보 (JSON)]` 블록으로 프롬프트에 포함시킨다
  (`merge_freeform()`과 같은 패턴). **주의**: 이 "비어있지 않음" 판정에
  `is_ledger_effectively_empty()`를 쓰면 안 된다 - 그 함수는 "JD 매칭에
  쓸 수 있는가"(pitch/경력/프로젝트 유무) 기준이라, 이름만 채워진 원장은
  그 기준으로 "비어있음"으로 잡혀서 사전 정보가 조용히 버려진다(실제로
  처음 구현했을 때 이 버그로 이름이 안 남는 걸 스크립트 검증 중
  발견했다). 대신 `existing != CareerLedger()`(진짜 완전 기본값과의
  비교)로 판정한다.
- `login_sessions.py` — `executor.start_login()`이 띄운, 아직
  `confirm_login()`을 안 받은 헤드풀 브라우저 핸들을 담아두는 인메모리
  레지스트리. 역시 단일 프로세스 전제.

### `src/api/` (FastAPI 백엔드)

- `main.py` — 앱 팩토리. lifespan에서 `bootstrap.create_all()` +
  `seed_user()` + `AsyncSqliteSaver`를 한 번 열어서 컴파일된 `ingest_graph`와
  함께 `app.state`에 보관 (요청마다 새로 안 만듦). `FRONTEND_ORIGIN`에 대해
  `allow_credentials=True`로 CORS 허용 (쿠키 인증이라 필요).
- `security.py`/`deps.py` — `itsdangerous` 서명 쿠키 기반 최소 인증
  (OAuth/CSRF/이메일 인증/레이트리밋 없음 - 로컬호스트 전용 단계 한정,
  클라우드 노출 전 반드시 강화). `get_current_user_id()`가 사실상 모든
  라우터의 인증 게이트입니다. 둘 다 `user_id` 문자열만 다루는 범용
  코드라 `bootstrap.seed_user()`가 만든 유저든 `POST /auth/register`로
  새로 가입한 유저든 구분 없이 그대로 동작합니다 - 회원가입 추가 시
  이 두 파일은 손 안 댔습니다.
- `schemas.py` — Pydantic 요청/응답 모델 (`requirements.txt`에는 있었지만
  실제로는 안 쓰이던 pydantic이 여기서 처음 실사용됨).
- `routers/` — `auth`(로그인/로그아웃/`GET /me` + `POST /register` -
  2026-08-17 후반 추가. `login()`과 거의 같은 모양: `AsyncSessionLocal`+
  `select`로 이메일 중복 확인 → 400(빈 값/8자 미만 비밀번호) 또는
  409(중복) → `bcrypt.hashpw(...)`로 해시(`bootstrap.seed_user()`와 정확히
  같은 방식, passlib 아님) → `User` 행 생성(`IntegrityError`로 중복확인-
  insert 사이 레이스 가드) → 가입과 동시에 `create_session_token()`+
  `set_cookie()`로 바로 로그인 처리(별도 로그인 단계 없음). 비밀번호
  검증을 Pydantic `Field(min_length=...)`가 아니라 핸들러 안에서 수동
  `HTTPException(400, detail="문자열")`로 하는 이유: Pydantic 검증 실패는
  `detail`이 문자열이 아니라 에러 객체 리스트라서, `client.ts`의
  `request()`가 그대로 `Error(detail.detail)`로 던지면 프론트에
  `[object Object]`가 뜬다 - 이 프로젝트의 다른 모든 `HTTPException`과
  같은 패턴(문자열 detail)을 맞춘 것. `TestClient`로 가입 성공/자동로그인/
  중복 409/짧은 비밀번호 400/bcrypt 해시 검증까지 실측함), `chat`(세션
  관리 + WebSocket + `POST /chat/attachments` - 아래 참고),
  `queue`(대기열 CRUD/JD 인입/승인/스킵, 전부 그래프 경유 -
  `/queue/jd/image`가 파일 업로드 엔드포인트의 원조 템플릿:
  `UploadFile` → `tempfile.NamedTemporaryFile` → 처리 → `finally`에서
  `os.unlink()`), `executor`(dry_run 기본 True), `platforms`(로그인
  상태/시작/확인), `profile`(조회/수정 - `GET`은 `{ledger, rendered_text,
  gaps}`를 반환, 프론트 원장 뷰어가 씀. `PUT`은 구조만 맞춰 유지했고 이
  라우트를 호출하는 프론트 편집 UI는 없습니다 - 원장 수정은 계속 채팅으로만).
  `queue.py`의 스크린샷 엔드포인트는 `filename`에 `/`, `\`, `..`가 있으면
  400을 반환합니다 (path traversal 방지).

  **`POST /chat/attachments`(2026-08-17, 두 번 수정됨)** — 채팅에 첨부한
  파일(이력서 등)에서 텍스트만 뽑아 `{filename, text}`로 돌려준다. DB
  접근/병합 없음 - `chat_repo`에 아무것도 안 쓰고 프로필도 안 건드림.
  처음엔 `POST /profile/import-resume`(업로드하면 백엔드가 바로
  `merge_freeform()`까지 호출)로 만들었는데, 실사용 중 두 가지 문제가
  드러나서 지금 형태로 바뀌었다: (1) 추출된 텍스트가 비어있어도(스캔
  이미지 PDF 등) `merge_freeform()`이 "새 정보 없음"으로 조용히 원장을
  그대로 반환해서, 사용자에게는 "성공했다는데 아무 일도 안 일어난"
  것처럼 보이는 버그가 있었다. (2) 이 문제를 "추출 텍스트가 비어있으면
  422로 실패시킨다"로 처음 고쳤더니, 사용자가 "파일도 결국 LLM한테
  보내야 하는데 왜 백엔드가 중간에서 하드코딩된 규칙으로 막냐"고
  지적했다 - 맞는 지적이라 **REST 레이어에서는 절대 실패시키지 않도록
  다시 고쳤다**: 추출이 실패하거나 결과가 비었으면 그 사실을 설명하는
  안내 문구(`_EXTRACTION_FAILED_NOTE`)를 `text`에 담아 200으로 돌려주고,
  이 문구가 그대로 채팅 메시지에 실려 Claude에게 전달되어 Claude가
  사용자에게 자연스럽게 설명하게 만들었다 (판단과 설명 둘 다 LLM에게
  맡김 - "언제 실패로 볼지"를 백엔드가 미리 정의하지 않는다는 이 프로젝트
  전체의 방향과도 일치). 파일 업로드는 이제 `ProfilePanel.tsx`가 아니라
  `ChatWindow.tsx`의 클립(📎) 버튼에서 시작된다 - 아래 프론트엔드 섹션
  참고.

  **이어서 바로 발견된 세 번째 문제**: pypdf가 텍스트를 못 찾은 PDF를
  "추출 실패"로 넘겨버렸는데, 사용자가 "그 파일 클로드(Claude.ai)는
  읽던데 왜 이 앱은 못 읽냐"고 지적했다 - 스캔 이미지 PDF는 pypdf(순수
  텍스트 레이어 파싱)로는 못 읽지만 Claude는 PDF를 네이티브 문서
  타입으로 받아 필요하면 페이지를 이미지로도 해석(vision)하기 때문에
  훨씬 강력하다. 그래서 pypdf 결과가 비어있고 확장자가 `.pdf`면
  `resume_ingest.extract_pdf_text_via_claude()`로 한 번 더 시도하도록
  추가했다 - PDF를 base64로 인코딩해 `{"type": "document", "source":
  {"type": "base64", "media_type": "application/pdf", "data": ...}}`
  콘텐츠 블록으로 Claude에게 직접 보낸다. `resume_ingest.py`에서 이
  함수만 유일하게 `anthropic`을 import한다 (나머지는 순수 로컬
  라이브러리). 실 API 호출로 이 document 콘텐츠 블록 메커니즘 자체가
  정상 동작하는 것까지 확인함.

### `src/agents/writer.py`

Writer Agent. Claude API를 tool use(`submit_jd_analysis` 도구, `tool_choice`로
강제)로 호출해서 JD 분석 결과와 초안을 구조화된 JSON으로 받습니다.
`SYSTEM_PROMPT`에 "마스터 프로필에 없는 사실을 지어내지 말 것" 원칙이 명시되어
있습니다 - 이 프롬프트를 고칠 때 이 원칙을 빼지 마세요. `_load_profile_text(user_id)`
가 `src/db/profile_repo.py`의 `get_profile_text()`에서 프로필을 읽습니다
(예전엔 전역 `PROFILE_PATH` 파일, 그다음엔 `Profile.markdown_text` - 지금은
`CareerLedger`를 `render_ledger_as_text()`로 렌더링한 텍스트). `writer.py`
자체는 이 텍스트 하나만 받으므로 2026-08-17 이력 원장 재설계에서 전혀
수정되지 않았습니다 - 구조화 스키마가 이 경계 뒤에 완전히 가려져 있습니다.
`run_writer_analysis()`는 순수 함수(JD/이미지 in → Claude 결과 out)라
`src/graphs/ingest_graph.py`의 writer 노드가 그대로 재사용합니다. 예전에
있던 `analyze_and_draft()`/`__main__`(두 번째 JD 인입 경로)은 제거했습니다 -
`_load_profile_text`가 `user_id`를 요구하게 되면서 호출자가 없어졌고, `cli.py`
와 채팅 오케스트레이터 둘 다 `ingest_graph.start_ingest()`라는 하나의 경로로
통일됐습니다.

### `src/agents/negotiation_writer.py` (2026-08-17 후반 신규)

writer.py와 자매 모듈이지만 결과물이 다릅니다 - JD 하나가 아니라 지금 다니는
회사에 낼 연봉협상/승진 근거 자료. `writer.py`는 sync `anthropic.Anthropic()`
을 쓰는데(LangGraph 노드가 스레드풀에서 돌려줌), 이 모듈은 채팅
`dispatch()`(비동기 경로)에서 바로 호출되므로
`profile_interview.py`처럼 `AsyncAnthropic()`을 씁니다. `get_profile_text()`
를 그대로 쓰면 원장이 비어있을 때 `FileNotFoundError`가 `run_turn()`의
dispatch 루프까지 전파돼 턴 전체가 깨지므로(전역 try/except 없음),
`get_ledger()` + `is_ledger_effectively_empty()`를 직접 호출해서 비어있으면
정상적인 `{"error": ...}`를 반환합니다. `submit_negotiation_brief` 스키마의
`impact_highlights`는 단순 문자열 배열이 아니라
`{highlight, evidence_source, quantified}` 객체 배열입니다 - 어느
회사/기간/프로젝트에서 나온 근거인지 원장 표현을 그대로 인용하게 해서
사용자가 직접 사실 확인을 할 수 있게 했습니다. `quantified` 판정용
휴리스틱을 새로 안 만들고, `generate_negotiation_brief()`가 반환 직전에
`find_ledger_gaps(ledger)`를 호출해 `remaining_gaps`로 결과에 합칩니다 -
"이 자료를 더 설득력 있게 만들려면 원장에서 뭘 더 보완해야 하는지"가
자연스럽게 같이 나옵니다(성과 유도 질문 기능과 여기서 연결됨). 일부러
엉성한 가짜 원장(정량화된 성과 하나 + 안 된 성과 하나)으로 실 API 호출
검증함 - `quantified` 플래그가 실제와 정확히 맞고, 정량 지표가 없는
성과에는 문서 자체에 "(정량 지표는 프로필에 미기재 - 추가 보완 필요)"라고
정직하게 표시하는 것까지 확인했다(숫자를 지어내지 않음). 실 서버 라이브
검증도 함 - 채팅에 "연봉협상 자료 좀 만들어줘" 입력 → 툴 호출 →
`document_markdown`이 `Markdown.tsx`로 잘 렌더링되는 것까지 확인.

### `src/agents/executor.py`

`login()`, `run_approved()`(예전부터 있던 sync/블로킹 함수들, `user_id` 인자
추가) + `start_login()`/`confirm_login()`(웹용 async 2단계 플로우, Stage 3에서
추가). `login()`은 cli.py 전용으로 블로킹 `input()` 방식을 그대로 유지합니다 -
로컬 관리자용 단일 세션에 원격/멀티세션용 async 프로토콜을 억지로 씌울
이유가 없다고 판단했습니다 (의도된 중복). `run_approved()`는
`status == 'approved'` 인 것만 처리하고(drafted는 절대 안 건드림),
`queue_store` 대신 `src/db/queue_repo.py`를 씁니다. `DRY_RUN` 기본값 True는
그대로입니다.

### `src/agents/platform_agent.py`

`PlatformAgent` 클래스 - 플랫폼 하나를 전담하는 에이전트, `user_id`도
받습니다. stateless라서 (상태는 전부 DB에 있음) 매번 새로 만들어도 되고,
여러 스레드에서 서로 다른 인스턴스를 동시에 돌려도 안전합니다 (SQLite
WAL + busy_timeout이 동시 쓰기 보호).

### `src/platforms/base.py`

`PlatformAdapter` 추상 클래스 + `@register` 데코레이터 기반 레지스트리.
`__init__(self, user_id, storage_state_dir=None, screenshot_dir=None)` -
`storage_state_path`/`screenshot_dir`가 `{디렉토리}/{user_id}/` 로
네임스페이스됩니다 (한 서비스에 여러 유저가 생겨도 세션/스크린샷이
안 섞이게). `get_adapter(platform, user_id)`, `list_registered_platforms()`.

### `src/platforms/generic_filler.py`, `wanted.py`, 나머지 스텁들

기본 골격(라벨 매칭, 미검증 셀렉터, `jobkorea.py`/`saramin.py`/`linkedin.py`는
아직 스텁)은 이전과 동일합니다. `wanted.py`의 스크린샷 저장이
`self.screenshot_dir`(user 네임스페이스)를 씁니다.

**2026-08-17, "제출까진 자동화 안 해도 지원용 이력서 작성까진 자동화돼야
한다"는 피드백으로 폼 채움 자체를 확장함** (구직자 입장 테스트 중 "결국
플랫폼마다 이력서를 직접 써야 하는데 그 과정이 없다"는 지적을 받고 진행 -
`fill_and_submit()`이 여전히 `dry_run` 기본값 뒤에서 제출 버튼은 안 누른다는
경계는 그대로 유지, "폼을 얼마나 완전하게 채우는가"만 확장했다):
- `generic_filler.FIELD_KEYWORDS`가 이름/이메일/전화 3개 + 자기소개/경력요약
  2개(총 5개)뿐이었는데, 포트폴리오/깃허브/링크드인·기술스택 키워드를
  추가했다. `wanted.py`가 이제 `profile_repo.get_ledger(self.user_id)`로
  원장을 읽어 `applicant_name`/`applicant_email`/`applicant_phone`/
  `portfolio_url`/`skills`까지 `values`에 채워 넘긴다 - 예전엔
  `FIELD_KEYWORDS`에 이름/이메일/전화 키가 정의만 되어 있고 호출부가 값을
  준 적이 없어서 사실상 죽은 코드였다.
- **회사별 자소서 커스텀 문항("지원 동기를 서술하시오" 등)은 고정 키워드
  테이블로 매칭이 안 되는 게 당연해서, 새 모듈
  `src/agents/question_answerer.py`(`answer_application_question()`)를
  추가했다** - writer.py와 같은 "마스터 프로필/이미 작성된 초안에 없는
  사실은 지어내지 않는다" 원칙으로, 매칭 안 된 문항 하나하나에 대해 즉석
  Claude 호출로 답을 짧게 생성한다. `generic_filler.fill_form()`이
  `answer_question` 콜백(옵션)을 받아서, 키워드 매칭에 실패한 필드가
  **textarea일 때만** 이 콜백에 라벨을 넘겨 채운다 - select/checkbox 같은
  선택형 입력은 잘못 추측하면 되돌리기 번거로운 상태(약관 동의 등)를 만들 수
  있어서 의도적으로 자동 답변 대상에서 제외하고 여전히 UNMATCHED로 사람에게
  넘긴다. 콜백이 없으면 기존과 동일하게 동작해서(`jobkorea.py` 등 나중에
  구현될 스텁이 아직 이 콜백을 안 써도 무방), `wanted.py`만 실제로 이
  콜백(`profile_repo.get_profile_text()` 스냅샷 + JD + 이미 만든 초안을
  근거로 사용)을 넘긴다. 자동 답변된 필드는 `FillReport.auto_answered_labels`
  로 추적되고, `fill_and_submit()`의 반환 메시지에 "자소서 문항 N개는 AI가
  답변을 생성했습니다 - 제출 전 꼭 검토하세요"로 노출된다 - 사람이 리뷰할 때
  어떤 텍스트가 이미 대화에서 본 초안 그대로인지, 어떤 게 이번에 즉석으로
  새로 생성된 내용이라 더 꼼꼼히 봐야 하는지 구분할 수 있게.
- 로컬 HTML 픽스처(이름/이메일/자기소개 input + 커스텀 문항 textarea +
  체크박스) + 실제 Claude API 호출로 키워드 매칭/AI 자동 답변/미매칭 처리
  세 경로 전부 검증함 - 특히 AI가 근거 없는 "지원 동기"(회사 정보가
  테스트 JD에 없었음)에 대해 지어내지 않고 "정보를 찾을 수 없어 정직하게
  답변하기 어렵다"고 답한 것까지 확인했다 (원칙이 실제로 지켜지는지까지
  실측).

### `src/jd_ingest.py`

무수정. JD 입력(URL/텍스트/이미지)을 정규화하는 순수 유틸.

### `src/resume_ingest.py` (이력서 파일/URL → 텍스트 - 2026-08-17 신규)

`jd_ingest.py`와 같은 역할(그 문서 하나를 텍스트로 바꾸는 것까지만) - 그
뒤의 "원장에 반영"은 새로 안 만들고 `profile_interview.merge_freeform()`을
그대로 씁니다. `extract_text_from_pdf_bytes()`(`pypdf`), `extract_text_from_
docx_bytes()`(`python-docx`, 문단+표 셀 텍스트까지 - 이력서가 표 레이아웃을
자주 씀), `extract_resume_text_from_file()`(확장자로 분기),
`fetch_resume_text_from_url()`(URL이 `.pdf`/`.docx`로 끝나면 다운로드해서
위 추출기로, 아니면 `jd_ingest.fetch_jd_text_from_url()`을 그대로 호출 -
HTML 케이스 중복 구현 안 함). PDF/DOCX 판별은 URL 확장자만 본다(Content-Type
스니핑 안 함) - 확장자 없는 다운로드 링크는 실패할 수 있음. `requirements.txt`
에 `pypdf`/`python-docx`가 이때 처음 추가됨.

`extract_pdf_text_via_claude(data)`(2026-08-17, 첨부 파일 기능 직후 추가) -
pypdf가 텍스트 레이어를 못 찾는 PDF(스캔 이미지 등)를 위한 대체 경로. PDF를
base64로 인코딩해 Claude에게 `document` 콘텐츠 블록으로 직접 보낸다 - Claude는
필요하면 페이지를 이미지로도 해석(vision)하므로 pypdf보다 훨씬 강력하게
읽어낸다. `resume_ingest.py`에서 이 함수만 `anthropic`을 import한다(나머지는
순수 로컬 라이브러리) - `routers/chat.py`의 `POST /chat/attachments`가
pypdf 결과가 비어있고 확장자가 `.pdf`일 때만 이 함수를 호출한다(매번 API를
쓰지 않음).

`fetch_resume_text_from_url()`은 Playwright 브라우저 자동화가 아니라
`jd_ingest.fetch_jd_text_from_url()`과 같은 선상의 "사용자가 준 URL 하나를
가져오는" 가벼운 `requests` 요청이라 CLAUDE.md 원칙 2(자동 크롤링 금지)의
적용 대상이 아닙니다 - jd_ingest.py가 이미 하는 구분과 동일.

### `src/profile_schema.py` (이력 원장 스키마 - 2026-08-17 신규)

`anthropic`을 import하지 않는 순수 Pydantic + stdlib 모듈. `CareerLedger`
(contact/pitch/work_experiences/projects/skills/education/preferences)가
이력 원장의 구조화 스키마입니다. `LEDGER_TOOL`(`CareerLedger.model_json_schema()`
기반 tool-use 스키마, 중첩 `$defs`/`$ref` 사용 - 실 API 호출로 신뢰성
확인함)을 `src/setup_profile.py`의 부트스트랩 인터뷰와
`src/chat/profile_interview.py`의 수시 병합이 공유합니다.
`render_ledger_as_text(ledger) -> str`는 순수 포매터(LLM 호출 없음)로
`writer.py`가 읽는 텍스트를 만들고, `find_ledger_gaps(ledger) -> list[str]`
는 정량화 안 된 성과/빈 스킬 같은 휴리스틱 갭을 찾아 채팅 툴
`profile_status`와 프론트 원장 뷰어 둘 다에서 재사용됩니다.
`is_ledger_effectively_empty()`가 예전 ">200자" 가드를 대체합니다
(렌더링이 결정론적이라 글자수 기준은 더 이상 의미가 없음).

**`WorkExperience.is_current: bool`(2026-08-17 후반 추가)**: 연봉협상
자료(`negotiation_writer.py`)나 이력서 초안이나 결국 "지금 다니는 회사가
어딘지" 알아야 하는데, `period`가 자유 텍스트("2021.03 ~ 현재" 같은)라
그걸 파싱해서 추론하는 건 깨지기 쉽다는 지적을 받고 명시적 필드로
뺐습니다. Pydantic 기본값(`False`)이 있어서 `Profile.data`가 JSON
컬럼이라 마이그레이션도 필요 없습니다 (기존 원장은 로드 시 전부
`is_current=False`로 채워짐 - 실제로 아래에서 이 상태가 그대로
`find_ledger_gaps()`의 새 gap으로 이어지는 것까지 확인함).
`render_ledger_as_text()`가 해당 경력 옆에 "(현재 재직 중)"을 붙이고,
`find_ledger_gaps()`는 `work_experiences`가 하나라도 있는데 그중
`is_current=True`가 하나도 없으면 "현재 재직 중인 회사가 표시되어 있지
않습니다" gap을 추가합니다 (경력이 아예 없는 경우의 기존 gap과는 배타적 -
`elif`). `setup_profile.py`의 `BOOTSTRAP_SYSTEM_PROMPT`와
`profile_interview.py`의 `MERGE_SYSTEM_PROMPT` 둘 다 "동시에 두 개 이상
true로 두지 말 것", "이직/퇴사 언급 시 기존 항목은 false로, 새 항목은
true로 갱신할 것"을 명시합니다. 실 API 호출로 검증함: 기존 원장에 일부러
틀리게 `is_current=True`를 심어둔 회사가 있는 상태에서 "이직했어" freeform
업데이트를 보내니, 새 회사가 `is_current=True`로, 예전 회사는 `False`로
정확히 갱신되는 것까지 확인.

### `src/setup_profile.py`

`QUESTIONS`(7개 섹션 인터뷰 질문), `BOOTSTRAP_SYSTEM_PROMPT`(예전
`ORGANIZE_SYSTEM_PROMPT`에서 이름 변경)는 자유 텍스트 마크다운이 아니라
`LEDGER_TOOL`을 강제 호출해 `CareerLedger`로 구조화합니다. 둘 다
`src/chat/profile_interview.py`가 재사용합니다. `run_interview(user_id)`가
`profile_repo.save_ledger()`로 DB에 저장합니다. 블로킹 `input()` 루프는
`cli.py setup-profile` 전용으로 남아있습니다.

**2026-08-17 후반 두 가지 추가**: (1) `QUESTIONS`의 "career" 질문에
"지금 재직 중인 곳이 있다면 어느 회사인지도 알려주세요"를 명시적으로
추가했습니다 - `WorkExperience.is_current`를 모델이 기간 텍스트("~현재"
등)에서 알아서 추론하게만 두면 사용자가 안 말해줄 수도 있어서, `is_current`
필드를 명시 필드로 뺐던 것과 같은 이유로 질문 자체에도 명시적으로
물어보게 했습니다. (2) `BOOTSTRAP_SYSTEM_PROMPT`에 원칙 6 추가 - 입력에
"[이미 알고 있는 정보]"가 있으면(회원가입 폼에서 미리 받은 이름 등)
버리지 말고 최종 원장에 포함시키라는 지시. `src/chat/profile_interview.py`
의 `_organize()` 항목 참고.

### `profile/master_profile.md`

더 이상 실제로 읽히지 않습니다 (레거시 파일 - 프로필은 이제 DB `Profile.data`
컬럼에 `CareerLedger` JSON으로 저장됩니다). 예전 파일 기반 워크플로를 참고할
때만 보세요.

### `frontend/` (React + Vite + TypeScript, 웹 채팅 UI)

- `src/api/client.ts` — 쿠키 인증 fetch 래퍼 (`credentials: "include"`
  필수) + WebSocket 베이스 URL.
- `src/App.tsx` — 인증 화면(`AuthScreen`) → 채팅 세션 생성 → `채팅 컬럼 +
  사이드 패널` 레이아웃. `AuthScreen`(2026-08-17 후반, 예전
  `LoginScreen`을 대체)은 로그인/가입 폼을 하나로 합치고
  `mode: "login" | "signup"` state로 토글한다 - 두 폼이 레이아웃/에러/busy
  상태를 100% 공유하고 차이는 제목/버튼 라벨/비밀번호 확인 필드/호출하는
  API(`api.login` vs `api.register`)뿐이라 별도 컴포넌트 파일로 안
  쪼갰다(로그인 화면은 원래도 `ApprovalPrompt.tsx`/`QueuePanel.tsx` 같은
  사이드바 패널과 달리 `App.tsx`에 인라인으로 있었음). 가입 후 프로필
  정보 수집은 별도 폼을 안 만들고 `orchestrator.maybe_onboard()`(서버
  쪽, 위 `orchestrator.py` 항목 참고)가 가입 직후 자동으로 시작하는 채팅
  인터뷰로 처리한다 - 프론트는 이 온보딩 시작에 대해 아무것도 몰라도
  된다(서버가 먼저 말 거는 턴도 기존 `text_delta` 등 이벤트로 그대로
  렌더링됨).
- `src/components/ChatWindow.tsx` — WebSocket 메시지 스트림. `tool_result`
  이벤트에서 `add_jd`가 `status: "drafted"` 항목을 반환하면 그 자리에서
  `ApprovalPrompt`를 띄웁니다 (별도의 서버 푸시 `approval_prompt` 이벤트
  타입은 없음 - 프론트에서 기존 `tool_result` 이벤트로부터 유도).
  **클립(📎) 버튼으로 파일 첨부**(2026-08-17 추가, 원래 `ProfilePanel.tsx`에
  있던 업로드 버튼을 여기로 이전 - "파일도 결국 LLM한테 보내는 건데
  다른 에이전트들처럼 채팅창 클립 아이콘이 낫지 않냐"는 피드백을 받고
  옮김). 파일 선택 시 `api.extractAttachmentText()`로 즉시
  `POST /chat/attachments`를 호출해 텍스트를 미리 뽑아 칩(`📎 파일명 ✕`)
  으로 보여준다 - 채팅 WebSocket이 순수 문자열만 주고받으므로(JSON
  아님), 보내기를 누르면 화면에는 파일명 칩만 보이는 채로 실제 전송
  문자열에는 `{입력 텍스트}\n\n[첨부 파일: 파일명]\n{추출된 텍스트 전문}`
  형태로 접어 넣어서 보낸다 - `chat.py`/`orchestrator.py` 시그니처는 하나도
  안 바꿈. 숨긴 `<input type="file">`은 `display:none`이 아니라
  `position:absolute;opacity:0`으로 숨겨야 한다 - `display:none`은 접근성
  트리에서 요소 자체가 빠져서 스크린 리더뿐 아니라 chrome-devtools-mcp
  같은 접근성 트리 기반 자동화 도구도 그 입력을 못 찾는다 (실제로 이
  방식으로 바꾼 뒤에야 업로드 자동화 테스트가 됐음).
  **스트리밍 렌더링(2026-08-17, 오케스트레이터 스트리밍 전환과 함께 추가)**:
  `text_delta` 이벤트가 오면 `streamingIdRef`(지금 스트리밍 중인 말풍선의
  id)가 `null`이면 새 assistant 말풍선을 만들고, 아니면 그 말풍선 텍스트에
  이어붙인다. `tool_call`/`tool_result`/`done`을 받으면 `streamingIdRef`를
  `null`로 리셋해서 다음 텍스트가 이전 말풍선에 안 이어붙게 한다. 메시지를
  보낸 직후부터 첫 이벤트가 오기 전까지는 `waiting` 상태로 타이핑
  인디케이터(점 3개, `.typing-indicator`)를 보여주고 입력창/보내기 버튼을
  비활성화한다 - "처리 중인지 알 방법이 없어서 멈춘 것처럼 보인다"는
  피드백에 대한 대응.
- `src/components/LoginPanel.tsx` — 플랫폼 로그인 상태/버튼(REST 직접 호출).
- `src/components/QueuePanel.tsx` — 대기열 카드(REST 직접 호출).
  **2026-08-17, 앱 셸 레이아웃 수정 직후 추가**: `submitted`/`skipped`
  상태(`HISTORY_STATUSES`)는 이미 결론이 난 항목이라 더 이상 액션이 필요
  없는데, 계속 쌓이기만 해서 실제로 신경 써야 할 `drafted`/`approved`/
  `failed`가 그 사이에 파묻히는 문제가 있었다 - 대기열을 20개까지 채워
  재현했을 때 체감한 문제(위 앱 셸 항목 참고)가 레이아웃 버그 하나가
  아니라 "JD가 늘어날수록 사이드바 가독성 자체가 떨어지는 구조" 문제라는
  지적을 받고 카드 밀도 자체를 손봤다. `active`(결론 안 난 항목)는 기존과
  똑같이 전체 카드(부족한 점 포함)로 보여주고, `history`는 기본적으로
  접혀 있는 `지난 기록 N개 보기` 토글 뒤에 숨긴다 - 펼치면 상태뱃지 +
  회사·직무 한 줄 + 점수만 보이는 압축된 행(`.queue-history-row`)으로
  렌더링하고, 그 목록 자체도 `max-height: 240px` + 내부 스크롤이라 지난
  기록이 아무리 쌓여도 사이드바를 지배하지 않는다.
- `src/components/ApprovalPrompt.tsx` — 승인/스킵 버튼(REST 직접 호출).
  **2026-08-17, 아래 "구직자 입장에서 직접 써보고 피드백" 항목에서 추가**:
  마운트 시 `GET /queue/{item_id}`(`api.getQueueItem`)로 항목 전체를 불러와
  `draft_resume_summary`/`draft_cover_letter`를 `Markdown`으로 렌더링해서
  승인 버튼 위에 스크롤 가능한 미리보기(`.approval-draft`, 최대 높이
  320px)로 보여준다. 그 전엔 적합도 점수/부족한 점만 보고 "승인"을 눌러야
  했는데, 실제 지원자 입장에서 브라우저로 직접 써보니 자기 이름으로 나갈
  자기소개서 전문을 한 번도 안 읽고 승인하는 셈이라는 게 제일 크게
  걸렸다 - 두 필드 다 백엔드엔 이미 있었고(writer.py가 항상 채움)
  프론트에만 안 나오고 있었어서, 새 엔드포인트 없이 프론트만 고쳐서
  해결됐다.
- `src/components/ProfilePanel.tsx` (2026-08-17 신규, 같은 날 파일 업로드
  UI는 `ChatWindow.tsx`로 이전됨) — 사이드바 진입점 버튼 + 읽기 전용
  모달. `GET /profile`의 `rendered_text`/`gaps`를 그대로 보여줍니다.
  편집 폼 없음(원장 수정은 채팅으로만) - 이번 재설계 전까지 프론트엔드에
  프로필 화면이 전혀 없었습니다.
- `src/components/Markdown.tsx` (2026-08-17 신규) — `react-markdown` +
  `remark-gfm`을 감싼 공용 컴포넌트, `.markdown` CSS 클래스로 통일된
  타이포그래피(App.css)를 적용한다. `ChatWindow.tsx`의 assistant 말풍선
  (`m.role === "assistant"`일 때만 - user/tool 말풍선은 그대로 평문),
  `ProfilePanel.tsx`의 `rendered_text`, `ApprovalPrompt.tsx`의 초안
  미리보기 세 곳이 공유한다. 구직자 입장에서 직접 써보니 Claude 응답도
  프로필 원장도 `##`/`**`/`-` 마크다운 문법이 날것 텍스트로 그대로 보여서
  (렌더링이 아예 없었음) 추가함 - 이 전엔 `.chat-bubble`/`.profile-rendered-text`
  둘 다 `white-space: pre-wrap`을 건 `<pre>`/평문 렌더링뿐이었다.
- `client.ts`의 `requestMultipart()`(Content-Type 헤더를 아예 안 줘서
  브라우저가 boundary를 자동으로 채우게 함) - 기존 `request()`는 JSON
  전용이라 그대로 못 씀. 지금은 `extractAttachmentText()` 하나가 씀.
- 상태관리는 `useState`+fetch뿐입니다 (Redux/라우터 없음, 한 페이지라 충분).
- **앱 셸 높이 체인(`index.css`/`App.css`, 2026-08-17 수정)**: `body`/`#root`/
  `.app-layout`이 전부 `height: 100svh`(천장 있음)로 고정되어 있고,
  `.app-main`/`.app-sidebar`는 `min-height: 0`을 명시해서(flex item의
  `min-height: auto` 기본값이 내용 크기만큼 안 줄어드는 걸 막는 표준 트릭)
  각자 안에서만(`.chat-messages`, `.app-sidebar`) 스크롤한다 - `body`엔
  `overflow: hidden`까지 걸어서 페이지 자체는 절대 안 늘어나게 한다. **예전엔
  `min-height`(바닥값만 지정, 천장 없음) 체인이라 사이드바 대기열 카드가
  늘어나면 `#root`/`.app-layout` 전체가 그만큼 늘어났는데, `.chat-window`는
  `height: 100svh`(뷰포트 고정값)를 그대로 썼다** - 그래서 대기열이 길어질수록
  `.app-main`은 수천 px로 늘어나는데 `.chat-window`는 여전히 뷰포트 높이에
  묶여 있어서 레이아웃이 어긋났다 (실사용 중 "사이드바 내용이 길어지면 왼쪽
  채팅 레이아웃이 깨진다"는 피드백을 받고, 대기열에 카드를 20개 더 채워
  재현 - `.app-layout` height가 뷰포트 674px에서 4750px까지 늘어나는 것을
  측정으로 확인함). `.chat-window`도 `height: 100%`로 바꿔서 항상 실제
  부모(`.app-main`) 높이를 그대로 채우게 했다. 800px 이하 모바일 폭에서는
  반대로 이 고정 셸을 풀고(`body`/`#root`/`.app-layout`을 `height: auto` +
  `overflow: visible`로) 칼럼을 세로로 쌓아 페이지 자체가 스크롤되게 한다
  (좁은 화면에서 두 칼럼 각자 내부 스크롤은 부자연스러움) - 이 미디어 쿼리
  블록은 반드시 `.chat-window`의 기본 규칙보다 CSS 파일에서 뒤에 와야 한다
  (캐스케이드 순서상 앞에 있으면 뒤에 오는 `height: 100%`에 덮여쓰임).

**2026-08-17, "구직자 입장에서 직접 써보고 피드백" 세션**: 브라우저로 실제
JD를 하나 넣어서 승인 직전까지 끝까지 사용해보고 나온 피드백 중 두 가지
(초안 미리보기, 마크다운 렌더링)를 바로 반영했다. 나머지는 아직 미반영
상태로 남아있다 - 필요하면 참고: (1) 새로고침하면 매번 새 채팅 세션이
생성되고 이전 대화로 돌아갈 방법이 없음(`GET /chat/sessions`는 있지만
프론트에서 세션 목록/재개 UI가 없음), (2) 도구 호출(`tool_call`) 이벤트가
오는 순간 `ChatWindow.tsx`의 `waiting`이 꺼져서 입력창/버튼이 다시
활성화되는데, `add_jd`처럼 실제로 20~30초 넘게 걸리는 도구 호출 중엔 그
동안 "처리 중"이라는 살아있는 신호(애니메이션 등)가 없음 - `waiting`을
`done`까지 유지하도록 고쳐야 함, (3) 대기열 사이드바 카드와 채팅 인라인
승인 프롬프트가 적합도/부족한 점을 중복 표시.

### `data/` (커밋하지 않음, `.gitignore`에 포함)

런타임에 생성됩니다: `data/app.db`(SQLite, 전체 앱 상태),
`data/checkpoints.sqlite`(LangGraph checkpointer), `data/sessions/<user_id>/<platform>.json`
(로그인 세션 storage_state), `data/screenshots/<user_id>/`. 세션 파일에는
로그인 쿠키가 들어있으니 실수로 커밋하거나 공유하지 않도록 주의하세요.

## 환경 변수 (`.env`, 루트) / `frontend/.env`

루트:
- `ANTHROPIC_API_KEY` — 필수
- `ANTHROPIC_MODEL` — Writer Agent/오케스트레이터가 쓸 모델 (기본값 `claude-sonnet-4-5`)
- `DATA_DIR` — DB/세션/스크린샷 저장 경로 (기본 `./data`)
- `DATABASE_URL` — SQLite 경로 (기본 `sqlite:///./data/app.db`, Postgres로 옮길 때 이 값만 바꾸면 됨)
- `CHECKPOINTER_DB_PATH` — LangGraph checkpointer SQLite 경로 (기본 `./data/checkpoints.sqlite`)
- `SEED_USER_EMAIL` / `SEED_USER_PASSWORD` — 로컬 단일 유저 시딩
- `SECRET_KEY` — 세션 쿠키 서명용 (로컬호스트 전용 단계라 최소 구성 - 클라우드 배포 전 반드시 교체)
- `FRONTEND_ORIGIN` — CORS 허용 origin (기본 `http://localhost:5173`)
- `CHECKIN_THRESHOLD_DAYS` — 능동적 체크인이 발동하는 원장 미갱신 기준 일수 (기본 `7`)
- `CHECKIN_COOLDOWN_HOURS` — 체크인을 무시해도 재알림까지의 최소 간격 (기본 `24`)

`frontend/.env`:
- `VITE_API_BASE_URL` — 백엔드 주소 (기본 `http://localhost:8000`)

## 알려진 한계

- **sync Playwright + asyncio는 계속 함정이 있었습니다 (세 번 겪음).**
  (1) 독립 `asyncio.run()` 스크립트에서는 sync Playwright 노드가 LangGraph
  `ainvoke()` 아래에서도 문제없이(그리고 병렬로) 도는 것처럼 보였지만, 실제
  uvicorn/FastAPI 서버 안에서 트리거하면 `Sync API inside the asyncio loop`로
  깨졌습니다 → `run_in_fresh_thread()`로 `app.invoke()` 전체를 새 스레드에서
  돌리도록 수정. (2) `asyncio.to_thread()`(공유 스레드풀, 스레드 재사용)로
  했더니, 아직 안 끝난 Playwright 인스턴스가 있는 스레드가 재사용되면서 다른
  Playwright 호출과 충돌해 같은 에러가 재발 → `run_in_fresh_thread()`(매번
  완전히 새 스레드)로 교체. (3) 그런데 `start_login()`/`confirm_login()`처럼
  서로 다른 시점에 별도 호출되면서 같은 브라우저를 계속 다뤄야 하는 경우는
  "매번 새 스레드"가 오히려 문제였습니다 - Playwright 객체는 자신을 만든
  스레드에서만 조작 가능해서, 다른 스레드에서 조작하면 `cannot switch to a
  different thread`가 났습니다 → `LoginWorker`(로그인 하나당 전담 스레드를
  계속 살려두고 모든 조작을 그 스레드로 라우팅)로 최종 수정. 자세한 내용은
  `src/async_utils.py`와 `src/chat/login_sessions.py`의 모듈 docstring 참고.
  **새로 추가하는 코드가 Playwright 같은 asyncio-민감 라이브러리를 쓴다면,
  독립 스크립트 검증만 믿지 말고 반드시 실제 서버(TestClient 이상)로
  재확인하고, "한 번의 호출로 끝나는가" vs "여러 호출에 걸쳐 같은 객체를
  계속 쓰는가"를 구분해서 각각 `run_in_fresh_thread()`/`LoginWorker` 패턴
  중 맞는 쪽을 쓰세요.**
- 동시에 여러 **프로세스**를 띄우는 상황(예: cron으로 uvicorn/cli.py를 겹쳐
  실행)은 SQLite의 WAL+busy_timeout이 어느 정도 완화하지만, `login_sessions.py`
  /`profile_interview.py`의 인메모리 진행 상태는 여전히 프로세스 하나 전제입니다.
- 원티드 셀렉터, `search_jobs`의 검색 URL/셀렉터 모두 미검증 추정치입니다.
- 자동화된 테스트 스위트가 없습니다 (Stage별 monkeypatch 검증 스크립트만 있음,
  "개발 환경 / 커맨드" 참고).
- 회사별 자기소개서 커스텀 문항(`wanted.py`)은 2026-08-17부터
  `src/agents/question_answerer.py`가 textarea에 한해 즉석으로 답을
  생성해서 채웁니다 (위 `generic_filler.py`/`wanted.py` 항목 참고) - 다만
  select/checkbox 같은 선택형 필드는 여전히 자동 채움 대상이 아니고
  UNMATCHED로 사람에게 넘어갑니다 (의도된 제약 - 잘못 추측하면 되돌리기
  번거로운 상태를 만들 수 있어서). `jobkorea.py`/`saramin.py`/`linkedin.py`
  는 아직 스텁이라 이 개선이 적용된 건 `wanted.py`뿐입니다.
- 인증이 최소 구성입니다 (시딩 유저 + `POST /auth/register` 자체 가입,
  서명 쿠키, OAuth/CSRF/이메일 인증/레이트리밋 없음) - 로컬호스트 전용
  단계이므로 지금은 괜찮지만 클라우드에 노출하기 전에 반드시 강화해야
  합니다. `bootstrap.seed_user()`는 그대로 남아있고(로컬 관리자 계정),
  자체 가입은 그 위에 추가된 것이라 둘이 공존합니다 - 둘 다 그냥 `User`
  행이라 구분 없이 동일하게 취급됩니다.
- 헤드풀 브라우저 로그인(`start_login`/`login`)은 FastAPI 서버(또는 CLI)와
  사용자가 같은 머신에 있을 때만 동작합니다 - 원격 배포 시 다른 방식(원격
  브라우저 스트리밍 또는 수동 쿠키 export)이 필요합니다. 아직 풀지 않은
  알려진 한계입니다.
- 클라우드 배포(Postgres, 실제 호스팅, HTTPS, 오브젝트 스토리지)는 다음
  단계로 미뤄뒀습니다 - 지금은 로컬 SQLite + 로컬 파일시스템 세션/스크린샷
  저장입니다.
