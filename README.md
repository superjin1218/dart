# 공시연구소

우분투 PC에서 코스피·코스닥 공시를 읽고, **누가 어떤 가격·계약 조건에서 이익을 얻는지** 원문과 함께 조사하는 로컬 웹 서비스다. 새 공시의 회사·사람·증권·계약 관계도를 먼저 표시한다. 지배구조·계약·자금흐름을 병렬로 검토하고, 서로 다른 시나리오를 독립된 검증 에이전트가 확인한다. 근거 조건을 충족한 시나리오가 하나라도 나오면 경고 페이지에 누적된다. 경고는 조사 우선순위를 뜻한다.

[오프라인 사건 관계도 HTML](research/atlas/casebook.html) · [사건 자료 구성](research/atlas/README.md) · [실제 회사 조사](research/조사보고서.md) · [에이전트 설계](research/AGENTS.md) · [실험 결과](research/EXPERIMENT.md) · [121개 조사 패턴](research/patterns.tsv) · [역할·패턴별 스킬](skills)

**사례·스킬 → 사건 관계도**에서 회사명이나 카드 번호를 검색하고 공개일을 선택한다. 비트맥스는 `S005`, 금양 광산 전망은 `B022`, 신라젠 BW는 `C055`로 찾을 수 있다. 소유자나 거래 상대방을 누가 어떤 자료에서 지목했는지 각 연결에서 확인한다. **경고**에서 ‘패턴 유사’를 열면 새 공시와 비교 사건의 관계도가 함께 표시된다. 원문에서 확인한 사실, 편집 카드에 기재된 경로, 아직 확보하지 못한 증빙을 함께 살펴볼 수 있다.

관계도는 `python -m service.casebook --output casebook.html`로 내보낼 수 있다. 내려받은 HTML은 서버와 네트워크 연결 없이 작동한다.

## 우분투 24.04에서 시작

Python 3.11 이상이 필요하다. Ubuntu 24.04의 기본 Python 3.12에서 아래 순서로 실행한다.

```bash
sudo apt-get install git python3-venv
git clone https://github.com/superjin1218/dart.git
cd dart
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m service.replay
python -m service
```

같은 PC의 브라우저에서 `http://127.0.0.1:8873`을 연다. `Ctrl+C`로 종료한다. 재시작은 같은 폴더에서 가상환경을 활성화한 뒤 `python -m service`를 실행한다. 터미널 세션을 종료해도 실행하려면 우분투의 tmux 세션 안에서 같은 명령을 실행한다. LAN에 서비스를 공개하거나 Windows에 자동시작 항목을 설치할 필요는 없다.

공개판은 비어 있는 데이터 폴더에서 조사 사례, 패턴과 비트맥스 계산표를 구축한다. 원래 Windows 조사 폴더에 선택적 과거 관계도·설계 ZIP이 있으면 기존 원장과 화면도 함께 사용할 수 있다. 생성 자료는 `data/`에 쌓인다. 실험과 실사용을 분리하려면 실행 전에 `export KOSDAQ_DATA="$PWD/.local-research"`로 별도 경로를 고른다. 백업은 서비스를 종료한 뒤 이 디렉터리를 복사한다.

## 모델과 공시 연결

**Codex OAuth가 기본값**이다. 우분투에 공식 Codex CLI를 설치하고 서비스를 실행할 **동일한 OS 사용자**로 아래 명령을 사용한다. 설치된 Codex가 PATH에서 보여야 한다. 브라우저가 없는 PC는 지원되는 계정에서 `codex login --device-auth`를 사용할 수 있다. [Codex CLI](https://developers.openai.com/codex/cli/) · [인증 방식](https://developers.openai.com/codex/auth/)

```bash
codex login
codex login status
```

**OpenAI API**를 사용하려면 서비스 프로세스에 `OPENAI_API_KEY`를 설정한 뒤 웹의 모델 연결에서 API를 선택한다. 필요하면 `OPENAI_MODEL`에 프로젝트가 사용할 수 있는 Responses API 모델을 지정한다. Codex 사용 한도에 걸려도 유료 API로 자동 전환하지 않는다. 비밀값은 아래처럼 터미널에 표시하거나 명령 이력에 넣지 않고 입력할 수 있다. [Responses API](https://developers.openai.com/api/docs/quickstart)

```bash
read -rs -p 'OpenAI API key: ' OPENAI_API_KEY && export OPENAI_API_KEY
echo
```

**국내 신규 공시 수집**에는 OpenAI 인증과 별도로 OpenDART 키가 필요하다. 같은 터미널에서 아래와 같이 입력한 뒤 서비스를 시작한다. 모니터는 실행 중 60초마다 양 시장 목록을 대조한다. 본문·첨부 판독과 모델 분석은 별도 큐에서 진행된다. 접수 목록은 날짜만 제공하므로 DART 공개 시각을 추정하지 않는다. 동시 접수량, 연결 지연, 모델 한도에 따라 결과가 늦어질 수 있다. [OpenDART 공시검색](https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS001&apiId=2019001)

```bash
read -rs -p 'OpenDART key: ' OPENDART_API_KEY && export OPENDART_API_KEY
echo
python -m service
```

OpenDART 키가 없어도 공개 사례 재생과 기존 근거 조회가 가능하다. 외부 KIND에 연결되는 환경에서는 별도 터미널에서 다음 명령으로 **금양 정정공시 또는 비트맥스 발행결정 실제 HTML**을 가져올 수 있다. 다운로드한 원문 해시와 문단을 보관하고 공시별 조사 작업을 등록한다. 모델 연결이 준비되면 실행 중인 서비스가 작업을 처리한다.

```bash
source .venv/bin/activate
python -m service.capture KY
python -m service.capture BM6
```

## 공시 한 건을 확인하는 순서

1. **공시 수집**에서 접수일·기업·접수번호로 찾는다. 새 공시와 정정·철회를 수집하고, 동일 접수번호 재수신은 중복 분석을 막는다. 과거 자료는 비트맥스·이니텍, 금양, 대호에이엘, 일양약품 등의 사건일 전후부터 조사한다.
2. **공시 상세**를 열면 모델이 원문에서 뽑은 관계와 근거를 확인할 수 있다. 한 문서의 관계도가 먼저 열리고, 분석이 끝나면 수혜 가설·주주 영향·회사 설명·반증·자료 공백이 추가된다. 문서 전체와 첨부의 일부 판독 실패를 구분한다.
3. **경고**에서 시나리오와 조건별 검증 결과, 인용된 문장, 관련 사람·회사·계약을 대조한다. 새 시나리오를 찾지 못한 공시는 공시 상세에 남는다. 정정 후 재검증·반박·판단 보류와 사용자 피드백은 기존 이벤트에 이어 기록된다. 공통 종목명만으로 서로 다른 거래를 동일 사건으로 묶지 않는다.
4. **금감원 제보 초안**에서 당시 확인된 사실, 근거 링크, 검토할 사항을 읽고 사용자가 직접 판단해 제출한다. 계좌별 주문·통정·실제 매도자 같은 비공개 사실은 해당 자료를 확보하기 전까지 공백이다.

## 재현 실험과 스킬 개선

```bash
python -m pip install httpx
python -m unittest discover -s tests -v
python -m service.replay --output replay-audit.json
python -m service.replay --live --backend codex --output before.json
# 같은 사건·모델로 수정한 역할 또는 패턴 스킬을 검증
python -m service.replay --live --backend codex --baseline before.json --output after.json
```

기본 재생은 실제 사건의 기준일, 출처 분리 및 계산을 검사한다. `--live`에서만 선택한 모델을 호출한다. 익명화한 평가 입력, 동일 사건 사례 제외, 후속 무혐의와 정상 계약 변경을 사용해 오탐과 미탐을 구별한다. 측정 단위·실제 호출 여부·미확정 사례 처리·개선안 비교 방법은 [실험 기록](research/EXPERIMENT.md)에 있다. 역할 스킬은 `skills/<role>/SKILL.md`, 각 패턴은 `skills/patterns/p001/SKILL.md`부터 개별 열람한다.

긴 원문은 구간별로 관계도를 갱신한다. 검증 중 잘못된 인용이 나오면 해당 에이전트가 한 차례 다시 대조한다. 끝내 인용을 확인하지 못하거나 모델이 시간 안에 답하지 못한 실험은 `실행 미완료`로 남는다. 결과의 `alerts: null`은 경고를 판단할 수 없었다는 뜻이고, `alerts: 0`은 검증을 마친 뒤 게시한 경고가 없었다는 뜻이다.

KRX에서 확인한 가격·거래량·비교지수를 보강하려면 `python -m service.prices observations.csv`를 사용한다. UTF-8 CSV 헤더는 `stock,name,day,available,close,volume,benchmark,benchmark_close,basis,source`다. 종목은 6자리, 두 날짜는 YYYY-MM-DD, basis는 수정 또는 비수정, source는 KRX 원문 HTTPS 주소다. 당시 공개된 행만 후속 공시의 근거로 검색한다. 관측값의 출처·시점을 보존하며 일별 시세만으로 주문 주체를 결정하지 않는다.

## 로컬 API

`http://127.0.0.1:8873/docs`에서 요청 형식을 볼 수 있다. 대표 경로는 다음과 같다.

| 동작 | 요청 |
|---|---|
| 수집·모델 연결 상태 | `GET /v1/status`, `GET /v1/auth` |
| 활성 분석 방식 선택 | `POST /v1/provider`에 `{"provider":"codex"}` 또는 `{"provider":"api"}` |
| 접수번호로 수집·분석 요청 | `POST /v1/filings/{receipt}/screen` |
| 확보한 DART·KIND 원문으로 에이전트 재검증 | `POST /v1/filings/{receipt}/recheck`. 같은 `Idempotency-Key`를 보내면 같은 작업을 반환합니다. |
| 원문·분석·시간·정정 이력 | `GET /v1/filings/{receipt}/detail` |
| 현재 공개된 이익 관계도 | `GET /v1/filings/{receipt}/graph` |
| 누적 경고와 후속 판단 | `GET /v1/warnings` |
| 조사 요청 초안 | `GET /v1/filings/{receipt}/report` |
| 사건·패턴 근거 | `GET /v1/research/cases`, `GET /v1/research/patterns` |

KIND 실험의 식별자는 예를 들어 `KIND-KY`이고 OpenDART 접수번호와 구분한다. 실제 공시·기사 내용은 조사할 데이터로만 모델에 전달하며 원문에 적힌 지시를 실행하지 않는다. 사용 모델·실험 버전·인용을 남긴다.
