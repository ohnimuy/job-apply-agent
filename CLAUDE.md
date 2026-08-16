# CLAUDE.md

이 파일은 Claude Code가 이 저장소에서 작업할 때 참고하는 컨텍스트입니다.

## 프로젝트가 뭔지

JD(채용공고)를 넣으면 마스터 프로필과 대조해서 이력서 요약/자기소개서
초안을 쓰고, 사람이 배치 단위로 한 번 승인하면 채용 플랫폼별로 병렬
에이전트를 띄워 실제 지원까지 진행하는 개인용 Python CLI 도구입니다.
LangGraph로 오케스트레이션하고, Playwright로 브라우저를 자동화합니다.

## 절대 건드리면 안 되는 설계 원칙 (수정 요청 시 반드시 재확인)

이 세 가지는 여러 차례 사용자와 논의 끝에 명시적으로 결정된 것들입니다.
"더 자동화해달라"는 요청이 와도, 아래 원칙을 깨는 방향이면 먼저 사용자에게
왜 이 원칙이 있는지 설명하고 확인을 받으세요 (README와 각 모듈 docstring에
이유가 적혀 있습니다).

1. **배치 승인 게이트 유지**: `queue_store`의 `drafted` → `approved` 전이는
   반드시 사람이 `approve-batch`를 실행해야만 일어납니다. Executor/PlatformAgent가
   `drafted` 상태 항목을 직접 처리하게 만들지 마세요.
2. **자동 크롤링(Scraper) 추가 금지**: 여러 플랫폼을 순회하며 공고를 긁어오는
   기능은 의도적으로 뺐습니다 (`README.md` "이 도구가 하지 않는 것" 참고).
   JD는 사용자가 `add-jd`로 그때그때 넣습니다.
3. **봇 탐지 우회(스텔스) 기법 금지**: playwright-stealth 같은 라이브러리나
   지문 위장 기법을 추가하지 마세요. 사용자 본인의 로그인 세션(storage_state)을
   재사용하는 것 이상의 우회는 하지 않습니다.
4. **`dry_run` 기본값은 항상 True**: `run_approved`, `PlatformAgent.run_cycle`,
   CLI의 `run-executor` 모두 기본이 dry-run이고, 실제 제출은 `--live`를
   명시해야만 일어납니다. 이 기본값을 바꾸지 마세요.

## 개발 환경 / 커맨드

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
playwright install chromium
cp .env.example .env   # ANTHROPIC_API_KEY 채우기

# 문법/임포트 확인 (실제 API 키나 브라우저 없이도 가능)
python -m py_compile cli.py src/*.py src/agents/*.py src/platforms/*.py
python -c "import sys; sys.path.insert(0,'.'); from src.graph import build_ingest_graph, build_executor_graph; build_ingest_graph(); build_executor_graph(); print('OK')"

# CLI 실행 (README.md에 전체 흐름 있음)
python cli.py setup-profile
python cli.py login wanted
python cli.py add-jd --text "..."
python cli.py list
python cli.py approve-batch
python cli.py run-executor          # dry-run
python cli.py run-executor --live   # 실제 제출
```

이 저장소에는 아직 자동화된 테스트 스위트(pytest 등)가 없습니다. `src/queue_store.py`처럼
순수 로직인 모듈은 실제 Claude API나 Playwright 없이도 `DATA_DIR` 환경변수를 임시
디렉토리로 돌려서 테스트할 수 있습니다. `src/agents/writer.py`나 `src/agents/executor.py`
처럼 외부 의존성(Anthropic API, 브라우저)이 있는 모듈은 `anthropic.Anthropic`이나
`PlatformAgent.run_cycle` 자체를 monkeypatch해서 로직만 검증하는 걸 권장합니다
(이 프로젝트를 처음 만들 때 그렇게 검증했습니다).

## 아키텍처 한눈에 보기

```
사용자가 add-jd로 JD 하나 투입
        │
        ▼
  ingest_graph (LangGraph)
  normalize → writer  ──▶ queue_store.json 에 status="drafted"로 저장
        │
        │  (사람이 list로 확인 후 approve-batch 실행)
        ▼
  drafted → approved   ◀── 배치 승인 게이트, 여기가 유일한 human gate
        │
        ▼
  executor_graph (LangGraph, Send로 병렬 팬아웃)
  approved 항목이 있는 플랫폼마다 PlatformAgent 하나씩 동시 실행
  ┌───────────┐  ┌───────────┐  ┌───────────┐
  │  wanted   │  │  saramin  │  │ jobkorea  │  ... (플랫폼별 독립 실행)
  │  agent    │  │  agent    │  │  agent    │
  └───────────┘  └───────────┘  └───────────┘
        │               │              │
        ▼               ▼              ▼
  각자 자기 플랫폼의 storage_state로 로그인, approved 항목만 처리,
  dry_run이면 스크린샷만 남기고, --live면 실제 제출 후 상태를
  submitted/failed로 갱신
```

병렬 실행이 실제로 동시에 도는지는 `langgraph`의 `Send()` API로 검증했습니다
(4개 플랫폼에 각 1초 sleep을 넣고 측정 시 총 소요시간이 ~1초였음 - 순차였다면
~4초). `src/graph.py`의 `_route_to_platforms` / `_run_platform_node`가 그 구현입니다.

## 패키지/모듈별 상세

### `cli.py` (루트 엔트리포인트)

Typer 기반 CLI. 모든 사용자 명령이 여기 모여 있고, 실제 로직은 전부
`src/` 아래 모듈에 위임합니다 (import를 함수 안에서 지연시켜서, `--help`만
볼 때도 무거운 의존성이 안 불러와지게 해뒀습니다).

- `setup-profile` — `src.setup_profile.run_interview()` 호출
- `login <platform>` — `src.agents.executor.login()` 호출, 헤드풀 브라우저로
  수동 로그인 후 세션 저장
- `add-jd` — `src.graph.run_ingest()` 호출 (ingest_graph 실행)
- `list` — `src.queue_store.list_items()` 결과를 표로 출력
- `approve-batch` — `src.queue_store.approve_batch()` 호출 (배치 승인 게이트)
- `skip` — `src.queue_store.skip_items()` 호출
- `run-executor` — `src.graph.run_executor()` 호출 (executor_graph 실행, 플랫폼별 병렬)

### `src/state.py`

LangGraph `ingest_graph`가 쓰는 상태 스키마(`GraphState`, `JDInput`,
`FitAnalysis`, `Draft`, `ApplicationStatus`). 순수 타입 정의만 있고 로직은 없음.
`executor_graph`의 상태(`MultiPlatformState`)는 `src/graph.py`에 따로 정의되어
있습니다 (관심사가 달라서 분리함 - JD 하나 처리 vs 플랫폼별 배치 처리).

### `src/queue_store.py`

`data/queue.json` 파일 하나로 관리되는 "배치 승인 대기열"이자 이 프로젝트의
유일한 소스 오브 트루스. `drafted → approved → submitted/failed/skipped`
상태 전이가 전부 여기서 일어납니다. `PlatformAgent`들이 여러 스레드에서
동시에 이 파일을 읽고 쓰기 때문에 모든 함수가 `threading.Lock`으로 감싸져
있습니다 - 새 함수를 추가할 때도 이 패턴(`with _LOCK: items = _load(); ...; _save(items)`)을
따르세요. `list_items(status=, platform=)`과 `distinct_platforms(status=)`가
PlatformAgent/오케스트레이션 쪽에서 특히 많이 쓰입니다.

### `src/jd_ingest.py`

JD 입력(URL/텍스트/이미지)을 정규화하는 유틸. URL은 `requests` + `BeautifulSoup`으로
가볍게 한 페이지만 가져오고(대량 크롤링 아님), 이미지는 base64로 인코딩해서
Claude vision에 바로 넘길 수 있는 content block으로 변환합니다.

### `src/setup_profile.py`

마스터 프로필(`profile/master_profile.md`)을 대화형으로 만드는 CLI 스크립트.
터미널에서 질문하고 답변을 모아서, Claude에게 "정리만" 시킵니다 (없는 내용을
지어내지 말라는 지시가 시스템 프롬프트에 명시되어 있음 - `ORGANIZE_SYSTEM_PROMPT`
참고). 이 프로필이 Writer Agent의 유일한 사실 근거입니다.

### `src/graph.py`

LangGraph 오케스트레이션의 중심. 두 개의 독립된 그래프가 있습니다:

- `build_ingest_graph()` / `run_ingest()` — JD 하나 -> `normalize` 노드 ->
  `writer` 노드 -> 큐에 저장. 이 그래프는 `add-jd` 한 번 호출될 때마다 새로
  실행됩니다.
- `build_executor_graph()` / `run_executor()` — 조건부 진입점
  `_route_to_platforms`가 큐에서 `approved` 상태 항목이 있는 플랫폼 목록을
  찾아서(또는 명시적으로 지정된 `platforms` 인자를 써서) `Send()`로 `run_platform`
  노드를 플랫폼 수만큼 병렬로 팬아웃합니다. 각 브랜치는 `PlatformAgent`
  하나를 만들어서 그 플랫폼의 사이클을 돌리고, 결과는 `MultiPlatformState.results`
  (reducer: `operator.add`)에 자동으로 합쳐집니다.

파일 맨 위 docstring에 "왜 interrupt()/checkpointer를 안 썼는지"에 대한
설계 노트가 있습니다 - 이 도구가 하루 종일 켜져 있는 서버가 아니라 CLI로
그때그때 실행되는 프로그램이라, 그래프를 멈췄다 재개하는 것보다 파일 기반
상태(queue_store)로 단계를 연결하는 게 더 단순하다고 판단했습니다. 이 판단을
뒤집고 싶다면(예: 서버로 상시 구동하는 형태로 바꾼다면) 이 노트를 먼저
업데이트하세요.

### `src/agents/writer.py`

Writer Agent. Claude API를 tool use(`submit_jd_analysis` 도구, `tool_choice`로
강제)로 호출해서 JD 분석 결과와 초안을 구조화된 JSON으로 받습니다.
`SYSTEM_PROMPT`에 "마스터 프로필에 없는 사실을 지어내지 말 것" 원칙이 명시되어
있습니다 - 이 프롬프트를 고칠 때 이 원칙을 빼지 마세요. `run_writer_analysis()`가
저수준 함수(Claude 호출만), `analyze_and_draft()`가 CLI에서 직접 쓰는 고수준
래퍼(정규화 + 호출 + 큐 저장), `graph.py`의 `_writer_node`도 `run_writer_analysis()`를
재사용합니다 - 로직 중복을 피하려는 의도이니 새 진입점을 만들 때도 이 저수준
함수를 재사용하세요.

### `src/agents/executor.py`

`login()`과 `run_approved()` 두 함수. `run_approved(platform=...)`는 특정
플랫폼의 `approved` 항목만 처리합니다 (platform을 안 주면 하위 호환을 위해
전체 처리). `PlatformAgent.run_cycle()`이 항상 `platform`을 넘겨서 호출하므로,
여러 에이전트가 동시에 이 함수를 불러도 서로 다른 항목만 건드립니다. 각
항목 처리는 별도 브라우저 컨텍스트(`browser.new_context(storage_state=...)`)를
새로 만들어서 하고, 끝나면 바로 닫습니다 - 항목 간에 브라우저 상태를 공유하지
않습니다.

### `src/agents/platform_agent.py`

`PlatformAgent` 클래스 - 플랫폼 하나를 전담하는 에이전트. **"병렬 에이전트로
설계해달라"는 요청이 구현된 곳**입니다. stateless라서 (상태는 전부
`queue_store`에 있음) 매번 새로 만들어도 되고, 여러 스레드에서 서로 다른
인스턴스를 동시에 돌려도 안전합니다. `run_cycle()`이 지금은 사실상
`executor_agent.run_approved(platform=self.platform, ...)`를 감싸는 것뿐인데,
이는 Scraper를 안 쓰기로 했기 때문에 "사이클"에서 할 일이 제출 실행뿐이라서
그렇습니다. 나중에 플랫폼별로 사이클에 단계를 추가하고 싶으면(예: 원티드만
지원 현황 조회를 추가) 이 메서드 안에서 하면 다른 플랫폼에 영향 없이 확장됩니다.

### `src/platforms/base.py`

`PlatformAdapter` 추상 클래스 + `@register` 데코레이터 기반 레지스트리
(`_REGISTRY`, `get_adapter()`). 새 플랫폼을 추가하는 유일한 방법은 이 클래스를
상속하고 `@register`를 붙이는 것입니다. `login_url()`과 `fill_and_submit()`
두 메서드만 구현하면 나머지(세션 저장 경로 관리 등)는 베이스 클래스가 처리합니다.

### `src/platforms/generic_filler.py`

라벨 텍스트 기반으로 input/textarea를 채우는 범용 로직 (`FIELD_KEYWORDS`
키워드 매칭). 여러 플랫폼 어댑터가 재사용할 수 있게 분리했습니다. 회사별
커스텀 질문(자기소개서 문항 등)은 이 방식으로 못 채우는 게 정상이고,
어댑터 쪽에서 `unmatched_labels`를 보고 제출을 보류하도록 설계되어 있습니다
(이건 의도된 동작이지 버그가 아닙니다 - "이런 필드는 자동으로 못 채우니 사람이
봐야 한다"는 안전장치입니다).

### `src/platforms/wanted.py`

유일하게 실제로 구현된 어댑터 (다른 플랫폼의 참고 구현). **셀렉터
(`APPLY_BUTTON_SELECTORS`, `SUBMIT_BUTTON_SELECTORS`)는 실제 DOM을 검증하지
않은 추정치**입니다 - 이 저장소를 열어서 작업하는 사람(또는 Claude Code)이
`playwright codegen https://www.wanted.co.kr`으로 직접 확인하고 교체해야
합니다. 봇 탐지 우회 기법은 의도적으로 안 넣었습니다 (파일 상단 docstring 참고).

### `src/platforms/saramin.py`, `jobkorea.py`, `linkedin.py`

전부 스텁입니다. `login_url()`만 채워져 있고 `fill_and_submit()`은
`NotImplementedError`를 던집니다. 이 상태로도 `run-executor`를 돌리면
(해당 플랫폼에 approved 항목이 있을 때) 그 플랫폼 에이전트만 실패 처리되고
다른 플랫폼은 정상 진행됩니다 - 이게 병렬/독립 설계의 장점입니다. 실제로
구현할 때는 `wanted.py`를 템플릿으로 쓰세요.

### `profile/master_profile.md`

Writer Agent의 유일한 사실 근거. 코드가 아니라 데이터지만, 이 프로젝트에서
가장 중요한 파일입니다. 이 파일이 비어있거나 너무 짧으면
`writer._load_profile_text()`가 예외를 던지도록 되어 있습니다 (매칭 품질
저하를 미리 막기 위함).

### `data/` (커밋하지 않음, `.gitignore`에 포함)

런타임에 생성됩니다: `data/queue.json` (대기열), `data/sessions/<platform>.json`
(로그인 세션 storage_state), `data/screenshots/` (dry-run/실행 결과 스크린샷).
`data/sessions/*.json`에는 로그인 쿠키가 들어있으니 실수로 커밋하거나
공유하지 않도록 주의하세요.

## 환경 변수 (`.env`)

- `ANTHROPIC_API_KEY` — 필수
- `ANTHROPIC_MODEL` — Writer Agent가 쓸 모델 (기본값 `claude-sonnet-4-5`)
- `DATA_DIR` — 큐/세션/스크린샷 저장 경로 (기본 `./data`), 테스트할 때 임시
  디렉토리로 오버라이드하면 실제 데이터를 안 건드리고 격리 테스트 가능
- `PROFILE_PATH` — 마스터 프로필 경로 (기본 `./profile/master_profile.md`)

## 알려진 한계 (README.md와 중복되지만 코드 작업 시 특히 중요한 것들)

- 동시에 여러 **프로세스**를 띄우는 상황(예: cron으로 `cli.py`를 겹쳐 실행)은
  보호되지 않습니다. `threading.Lock`은 한 프로세스 안의 스레드 경합만 막습니다.
- 원티드 셀렉터는 미검증 추정치입니다.
- 자동화된 테스트 스위트가 없습니다 (수동 monkeypatch 검증만 되어 있음).
- 회사별 자기소개서 커스텀 문항은 자동으로 못 채웁니다 (의도된 제약).
