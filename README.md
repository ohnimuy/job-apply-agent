# 구직 지원 자동화 에이전트

JD를 넣으면 마스터 프로필과 대조해서 이력서 요약/자기소개서 초안을 쓰고,
사람이 한 번에 배치 승인을 하면 채용 플랫폼별로 병렬 에이전트를 띄워 실제
지원까지 진행하는 개인용 CLI 도구입니다.

> Claude Code로 이 저장소를 열어서 이어서 개발할 계획이라면 `CLAUDE.md`를
> 먼저 읽어주세요 - 절대 깨면 안 되는 설계 원칙(배치 승인 게이트, 크롤링/봇
> 탐지 우회 금지, dry-run 기본값)과 모듈별 상세 설명이 정리되어 있습니다.

## 병렬 에이전트 구조

플랫폼(원티드, 사람인, 잡코리아, 링크드인...)마다 담당 에이전트가 하나씩
있고(`PlatformAgent`), `run-executor`를 실행하면 승인된 항목이 있는
플랫폼들의 에이전트가 **동시에** 지원 사이클을 돕니다 - 원티드 5건과 사람인
3건이 큐에 있으면 두 플랫폼이 순차가 아니라 병렬로 처리됩니다. 각 에이전트는
자기 플랫폼의 로그인 세션과 큐 항목만 건드리기 때문에, 한 플랫폼에서 에러가
나도(예: 아직 미구현인 링크드인) 다른 플랫폼 진행에는 영향이 없습니다.
(LangGraph의 `Send()` API로 구현했고, 실제로 동시 실행되는지 타이밍 테스트로
검증했습니다 - 자세한 건 `CLAUDE.md`와 `src/graph.py` 참고.)

## 이 도구가 하지 않는 것 (설계상 의도적으로 뺀 것들)

- **자동 크롤링 없음.** 여러 채용 사이트를 돌아다니며 공고를 긁어오는 Scraper는
  없습니다. 사용자가 브라우저에서 발견한 공고를 그때그때 `add-jd`로 넣어주는
  방식입니다.
- **봇 탐지 우회 없음.** playwright-stealth 같은 탐지 회피 기법은 넣지
  않았습니다. 이 도구는 사용자 본인 계정으로 로그인한 세션을 그대로 재사용해서
  "사람이 브라우저로 하는 걸 대신 클릭해주는" 정도로만 동작합니다.
- **완전 무인 자동 제출 없음.** `drafted` 상태에서 `approved`로 넘어가려면
  반드시 `approve-batch` 명령을 사람이 실행해야 합니다. 이게 없으면 Executor는
  아무것도 건드리지 않습니다.

## 왜 이렇게 설계했는가

채용 플랫폼 대부분은 이용약관에 자동화된 대량 지원을 금지하는 조항을 두고
있고, 적발되면 계정이 정지될 수 있습니다. 또 사람이 전혀 검토하지 않은
지원서가 그대로 나가면 오탈자, 잘못된 회사명, 엉뚱한 필드 매핑 같은 사고가
나도 아무도 못 막습니다. 그래서 "초안까지는 최대한 자동화하되, 최종 게이트는
사람이 쥔다"는 원칙으로 만들었습니다. `run-executor`도 기본값은 `dry-run`이라
실제 제출 버튼은 안 누르고 스크린샷만 남기니, 처음 몇 번은 꼭 dry-run으로
결과를 확인한 뒤에 `--live`로 넘어가세요.

## 설치

```bash
python -m venv venv
source venv/bin/activate  # Windows는 venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium

cp .env.example .env
# .env 파일 열어서 ANTHROPIC_API_KEY 채우기 (https://console.anthropic.com)
```

## 사용법

### 1. 마스터 프로필 만들기 (최초 1회)

```bash
python cli.py setup-profile
```

터미널에서 질문에 답하면 `profile/master_profile.md`가 만들어집니다. 이후
모든 JD 매칭/초안 작성은 이 파일을 사실의 원천으로 삼습니다. 완성 후 한 번
직접 열어서 숫자로 된 성과들이 정확한지 확인하는 걸 추천합니다.

### 2. 플랫폼 로그인 (최초 1회, 세션 만료 시 재실행)

```bash
python cli.py login wanted
```

브라우저 창이 뜨면 직접 로그인하고, 터미널로 돌아와 Enter를 누르면 세션이
`data/sessions/wanted.json`에 저장됩니다. 비밀번호 자체는 어디에도 저장되지
않습니다.

### 3. JD 넣기

```bash
python cli.py add-jd --url "https://www.wanted.co.kr/wd/12345"
python cli.py add-jd --text "여기에 JD 본문 붙여넣기"
python cli.py add-jd --image ./screenshot.png
```

Writer Agent가 마스터 프로필과 대조해서 적합도와 초안을 만들고 대기열에
`drafted` 상태로 넣습니다. 아직 지원은 나가지 않습니다.

### 4. 대기열 확인 & 배치 승인

```bash
python cli.py list
python cli.py list --status drafted

python cli.py approve-batch          # drafted 전부 승인
python cli.py approve-batch --id ab12cd34 --id ef56gh78   # 일부만 승인
python cli.py skip ab12cd34          # 이 건은 지원 안 함
```

### 5. 실제 지원 실행

```bash
python cli.py run-executor                       # dry-run, 승인된 항목이 있는 플랫폼 전부 병렬 처리
python cli.py run-executor --headed               # 브라우저 창 보면서 확인
python cli.py run-executor --live                  # 실제 제출
python cli.py run-executor --live --resume-file ./내이력서.pdf
python cli.py run-executor --platform wanted       # 특정 플랫폼만
```

`data/screenshots/`에 각 단계 스크린샷이 남으니 뭔가 이상하면 거기서
확인하세요. 결과는 플랫폼별로 표에 나뉘어 나옵니다 (몇 건 처리/성공/실패).

## 새 플랫폼 추가하기

`src/platforms/wanted.py`(구현됨) 또는 `src/platforms/saramin.py`(스텁)를
참고해서 `PlatformAdapter`를 상속한 새 클래스를 만들고 `@register` 데코레이터만
붙이면 됩니다. `src/platforms/generic_filler.py`의 라벨 매칭 로직을 그대로
재사용할 수 있습니다. 셀렉터는 사이트마다 다르므로 `playwright codegen <url>`
로 직접 확인하고 채워 넣는 걸 권장합니다. 등록만 해두면 별도 설정 없이
자동으로 병렬 실행 대상에 포함됩니다 - `run-executor`가 큐에서 그 플랫폼의
`approved` 항목을 발견하면 알아서 에이전트를 띄웁니다.

현재 `saramin`, `jobkorea`, `linkedin`은 레지스트리에 등록만 되어 있고
`fill_and_submit`은 `NotImplementedError`를 던지는 스텁 상태입니다 (셀렉터
미검증). 실제 사용 전에 구현이 필요합니다.

## 알려진 한계

- `wanted.py`의 셀렉터는 실제 DOM을 검증하지 않은 추정치로 시작점만 잡아둔
  것입니다. 반드시 dry-run으로 먼저 확인하세요.
- `saramin`/`jobkorea`/`linkedin` 어댑터는 아직 미구현 스텁입니다.
- 회사마다 다른 자기소개서 문항(예: "협업 경험을 서술하시오")은 라벨 매칭만으론
  자동으로 못 채웁니다. 이런 필드가 있으면 Executor가 제출을 강행하지 않고
  사람에게 넘깁니다.
- 여러 플랫폼 에이전트가 한 프로세스 안에서 동시에 큐 파일을 건드리는 상황은
  `threading.Lock`으로 보호됩니다. 다만 이건 "한 프로세스 안의 여러 스레드"만
  보호하는 거라, `cli.py`를 cron 등으로 여러 프로세스로 겹쳐 실행하는 상황까지는
  보호되지 않습니다.
