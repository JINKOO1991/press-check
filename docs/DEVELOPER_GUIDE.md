# 개발자 안내: 코퍼스 수집·구조화·번들 만들기

이 문서는 저장소를 내려받아 코퍼스를 만드는 개발자용입니다. 마켓플레이스로 플러그인을 설치하는 기자는 읽을 필요가 없습니다. 설치자는 구조화가 끝난 번들 색인만 받습니다(사용자 결정 UDEC-25, UDEC-26, `docs/DECISIONS.md`).

## 어디에 무엇이 있나

| 위치 | 내용 | 마켓플레이스 설치에 포함 |
|---|---|---|
| `plugins/press-check/` | MCP 서버, 스킬, 색인 검색 엔진, 번들 설치 명령(`install-bundle`) | 포함 |
| `devtools/engine/press_review/ingestion/` | 수집 어댑터(인터넷선거보도심의위원회·법제처·헌법재판소 API·법고을), 추출, 권리 장부, 구조화 호출 | 제외 |
| `devtools/engine/press_review/providers/deepseek.py` | DeepSeek 구조화 제공자 | 제외 |
| `devtools/engine/press_review/prompts/`, `prices/` | 구조화 프롬프트와 DeepSeek 단가 snapshot | 제외 |
| `devtools/engine/press_review/bundle_build.py` | 번들 색인 만들기 | 제외 |
| `devtools/web_plugin/` | 클로드·챗GPT 홈페이지에 올리는 플러그인 파일 만들기 | 제외 |

`devtools/engine/press_review/`에는 `__init__.py`가 없습니다. `PYTHONPATH`에 `plugins/press-check/engine`과 `devtools/engine`을 함께 두면 같은 이름(`press_review.ingestion`)으로 두 폴더가 한 패키지로 합쳐집니다(`pkgutil.extend_path`). 시험은 `tests/conftest.py`가 이 경로를 더합니다. `tests/mcp/test_plugin_isolation.py`가 플러그인 폴더에 수집·DeepSeek 파일과 import가 없음을 확인합니다.

## 코퍼스 만들기(수집·색인)


저장소에는 코퍼스가 없습니다. 실제 근거를 쓰려면 아래 순서로 로컬에 만듭니다. 각 기관 자료의 이용정책·권리 표시는 사용자가 직접 확인해야 하며, 수집물은 사용자 로컬에만 보관되고 저장소에 포함되지 않습니다. 신규 설치의 권리 기본값은 `unknown`이며 사용자가 `rights set`으로 직접 기록해야 외부 API 반출이 열립니다.

- 실행 위치: 저장소 루트에서 `PYTHONPATH=plugins/press-check/engine:devtools/engine python3 -m press_review.ingestion <target>`. 수집물은 `<data>/corpus/`, 색인은 `<data>/index/`에 생기며 `<data>`는 `PRESS_DISPUTE_DATA_DIR`(기본 `~/.local/share/press-dispute-review`)입니다. 데이터 폴더 기본 이름은 이전 호환을 위해 press-dispute-review를 유지한다.
- 수집·추출 target: `iendc`, `lawapi`, `lawapi_body`, `fetch`, `extract`, `withhold`, `robots_check`. 상태 확인은 `status`, `export-inventory`, `export-coverage`, `admission`. 전체 목록은 `--help`로 확인하세요. 이 단계에는 DeepSeek 키가 필요하지 않습니다. PAC 수집 코드(언론중재위원회 어댑터·구조화 프롬프트)는 UDEC-37로 공개 저장소에서 뺐다.
- **권리 기록** `rights show`는 소스별 현재 권리 값과 기록자·시각·근거를 보여 줍니다. `rights set <source_family> --external-api allowed --note "근거 한 줄"`는 그 계열로 등록된 소스(수집 target을 한 번 실행해 소스가 장부에 있어야 합니다)에 결정을 기록합니다. 다른 권리 항목은 `--read`, `--store-raw`, `--create-derivatives`, `--redistribute-raw`, `--redistribute-derivatives`, `--fine-tune`이고 값은 `allowed|forbidden|permission_required|unknown`입니다. 지정하지 않은 항목은 그대로 두며, `forbidden`은 풀 수 없고, `unknown`을 허용으로 바꾸는 자동 경로는 없습니다. 이 결정은 법률 판단이 아니라 사용자의 기록이며 근거 메모에 책임이 따릅니다.
- **구조화** `PYTHONPATH=plugins/press-check/engine:devtools/engine python3 -m press_review.ingestion.structure`: 색인은 구조화가 만든 chunk만 읽으므로, 구조화 없이는 색인에 자료가 들어가지 않습니다(코드 확인, 실행해 보지는 않았습니다). 심의기준처럼 구조화 프로필이 없는 자료는 모델 호출 없이 chunk만 만들 수 있고, IENDC·판례는 `DEEPSEEK_API_KEY`가 필요합니다. PAC 구조화 프로필은 UDEC-37 후속으로 공개 저장소에서 뺐다. 이 단계는 소스의 `rights.external_api`가 `allowed`일 때만 외부로 전송하며, 신규 설치에서는 `unknown`이라 `rights set` 전에는 전송하지 않습니다.
- 디스크 가드: 쓰기가 큰 target(`--dry-run` 제외)은 시작 전에 Windows C:(`/mnt/c`) 여유를 확인합니다. 환경변수 `PRESS_DISK_MIN_FREE_GB`(기본 10), `PRESS_DISK_MARGIN_GB`(기본 5), `PRESS_DISK_PATH`(측정 경로)로 조정하고, 부족하면 종료 코드 3, 측정 불가면 4로 멈춥니다. 진행 중 부족하면 `paused_disk_*` 상태로 정지해 이어받을 수 있습니다. `--force-disk`는 이 확인을 우회하며 기본은 꺼짐입니다.
- 색인: `build_index` target은 네트워크·외부 API·비밀값을 쓰지 않습니다.
- 키: `DEEPSEEK_API_KEY`(구조화), `LAW_OPEN_DATA_OC`(법제처 목록·본문 조회)는 환경변수로만 받고 출력·Git에 넣지 마세요.
- PDF·HWP 추출에는 외부 도구(poppler-utils, tesseract, kordoc 등)가 쓰일 수 있습니다. 필요한 범위는 확인하지 못했습니다.

## 번들 만들기와 릴리스

설치자에게 줄 번들 색인은 활성 색인에서 `redistributable=1`인 passage만 담아 만듭니다. 운영 색인(`CURRENT`)은 읽기만 하고 바꾸지 않습니다.

```text
PYTHONPATH=plugins/press-check/engine:devtools/engine python3 -m press_review.bundle_build \
  --index <data>/index --out <새 폴더> [--exclude-docs 제외문서목록.txt]
```

- `--index`는 색인 파일(`corpus-idx-*.sqlite`) 또는 색인 폴더입니다. 폴더이면 `CURRENT`가 가리키는 색인을 엽니다. `--out`은 없거나 빈 폴더여야 합니다. 이전 판이 섞여 올라가지 않도록 파일이 있으면 거부합니다.
- `--exclude-docs`: 제외할 문서 id를 한 줄에 하나씩 적은 파일(`#` 줄은 주석, id는 색인 passage의 `source_id`, 예 `lawgo_prec:900001`). 자연인 실명이 남은 판례·헌재 문서를 전수 검수해 이 목록으로 뺍니다(UDEC-26). 실명을 치환하지 않습니다. 치환하면 인용 원문 일치 검증이 깨지기 때문입니다. 목록의 id 중 색인에 없는 것이 있으면 만들지 않고 멈춥니다. 확인한 뒤 그대로 진행하려면 `--allow-unmatched`를 붙입니다.
- 출력: `corpus-<snapshot>.sqlite`, `corpus-<snapshot>.sqlite.sha256`, `bundle-info.json`(파일 이름, sha256, 크기, 건수, 자료군별 통계). 새 파일에 행을 복사해 제외한 본문이 빈 페이지에 남지 않습니다. 원본 색인 이름과 제외 건수 같은 내부 집계는 공개 파일에 넣지 않고 화면 출력에만 보여 줍니다.
- `cases_by_authority_type`은 색인에 사건 키가 없어 담은 passage의 서로 다른 사건번호 수로 셉니다(사건번호 없는 사건이 빠지는 하한). 이 방식은 `bundle-info.json`의 `cases_count_method`와 색인 meta의 `bundle_cases_method`에 적힙니다.
- 번들은 Git 이력 밖의 교체 가능한 릴리스 자산으로 올립니다(UDEC-26). 삭제 요청은 7일 이내에 조치합니다(UDEC-27). 새 번들을 낼 때는 새 태그의 릴리스에 세 파일을 올리고 `plugins/press-check/engine/press_review/config.py`의 `BUNDLE_RELEASE_BASE_URL`(태그를 고정한 주소)과 `BUNDLE_PIN_SHA256`·`BUNDLE_PIN_SIZE`·`BUNDLE_PIN_FILENAME`을 함께 바꿉니다. 자산을 먼저 올리고 내려받기를 확인한 뒤 코드를 푸시합니다.
- `plugins/press-check`의 동작을 바꿔 올릴 때는 `plugin.json`의 `version`과 `press_review/__init__.py`의 `__version__`을 함께 올립니다. Claude Code는 번호가 같으면 이미 설치한 사람에게 새 파일을 주지 않습니다. 0.1.0은 2026-10-17부터 12-24까지 번호가 그대로여서, 그사이 설치한 사람은 0.2.0으로 업데이트해야 뒤에 바뀐 내용을 받습니다.
- 번들에 언론중재위원회 자료는 넣지 않습니다(UDEC-36). 인터넷선거보도심의위원회 심의결과는 회신이 밝힌 조건으로 넣습니다(UDEC-38). 제3자의 글을 300자 이상 옮긴 판결은 뺍니다(UDEC-40).
- 설치자가 쓰는 명령은 `python3 -m press_review install-bundle`입니다. 판본 정보를 읽고 색인 파일을 받아 sha256과 크기를 확인한 뒤에만 `CURRENT`를 바꾸며, 받기 실패와 해시 불일치에서는 기존 색인을 건드리지 않습니다.

## 홈페이지용 파일 만들기

클로드와 챗GPT의 채팅은 로컬 MCP 서버를 쓰지 않습니다. 그래서 스킬 폴더 안의 실행 파일이 같은 엔진을 돌리는 별도 플러그인 파일을 만듭니다(UDEC-42).

```text
python3 devtools/web_plugin/build.py --bundle <번들 폴더> --out press-check-web.zip --folder plugins/press-check-web
```

- Claude Code용과 같은 번들을 넣습니다(UDEC-51). 색인이 `config.py`의 고정값과 다르면 만들지 않으므로, 새 번들을 내면 이 파일도 다시 만듭니다.
- 색인은 압축해 4MiB씩 나누어 넣고, 처음 실행할 때 이어 풀어 sha256을 확인합니다. 클로드 공식 목록은 5MiB 이상인 파일이 있으면 검증을 멈춥니다.
- `--folder`는 zip과 같은 내용을 폴더로 씁니다. 클로드에서 `JINKOO1991/press-check`를 주소로 추가하면 `plugins/press-check-web/`을 읽습니다(UDEC-50). 엔진이나 스킬, 빌더를 고치면 이 폴더를 지우고 다시 만들어 함께 커밋합니다. 다시 만들지 않으면 시험이 실패합니다. 두 회사의 공식 목록에는 등록하지 않습니다(UDEC-49).
- 이 폴더에는 판례 자료가 들어 있습니다. 삭제 요청으로 자료를 뺄 때는 다시 만든 뒤 저장소의 커밋 기록을 하나로 새로 만들어 강제 푸시하고, 예전 커밋을 가리키는 태그도 옮깁니다. 바꾸기 전 커밋은 GitHub에 얼마간 남을 수 있어 GitHub 고객지원에 캐시 삭제도 요청합니다.
- 스킬 문서는 `plugins/press-check/skills/review/SKILL.md`에서 만듭니다. 바꿔야 할 문장이 원본에서 정확히 한 번 나오지 않으면 멈추므로, 원본을 고친 뒤에는 이 명령이 되는지 확인합니다.
- 원고와 보고서는 실행 공간의 `/tmp/press-check-<uid>/`에 본인만 읽을 수 있는 권한으로 두고 30분이 지나면 지웁니다. 지우는 시점은 다음 실행입니다. 모델이 만드는 원고·인자 파일도 이 안의 `input/`에 두게 하고, 도구가 성공하면 바로 지웁니다. 저장하는 순간에 실행이 끊겨 남은 파일은 다음 실행이 바로 지웁니다. 홈페이지용 첫 판(0.1.0, 2026-12-24 오전에 받은 zip과 저장소)에는 이 수정이 없어, 쓰다 만 파일 안의 앞선 원고가 최대 30분 더 남을 수 있습니다. 0.3.0부터는 고쳐져 있습니다.
- 압축을 푼 색인은 `data/<색인 sha256 앞 16자>/`에 둡니다. 다른 판의 색인이 남아 있어도 열지 않습니다.
- 클로드는 `.claude-plugin/plugin.json`을, 챗GPT는 `.codex-plugin/plugin.json`을 읽습니다. 둘 다 넣습니다.
- 초안 작성(`draft`) 스킬과 훅은 들어가지 않습니다. 대신 `skills/draft/writing.md`(쓰기 전 점검과 작성 규칙)를 그대로 넣고, 빌더가 스킬 문서에 15단계(새 기사 쓰기)를 더합니다. 이 문서에는 MCP 도구의 전체 이름이나 "Claude Code"를 쓰지 않습니다. 쓰면 빌드가 멈춥니다.
- `--skill-zip press-check-gemini.zip`을 더하면 제미나이용 스킬 zip도 만듭니다. 제미나이는 압축 파일과 이진 파일을 받지 않아 판례를 글 파일(.txt)로 넣고, 검색 색인은 처음 실행할 때 만듭니다. 빌더는 판례 목록(`cases.txt`)의 해시를 묶음 안의 실행 파일에 적어 넣습니다. 목록에는 열 이름과 차례, 판례 파일의 해시가 들어 있어, 목록이 없거나 한 글자라도 다르면 멈춥니다. 만든 색인은 `data/<cases.txt sha256 앞 16자>-text/`에 둡니다. 실제 서비스에서 끝까지 돌려 보기 전에는 README에 지원한다고 적지 않습니다. 제미나이는 2026-12-27에 태스크에서 가상 기사를 끝까지 검토했고, 같은 지적을 개발 컴퓨터의 도구에 넣어 만든 답과 글자까지 같았습니다. 일반 채팅은 스킬의 코드를 실행하지 않고, 스킬 문서의 멈춤 지시와 달리 모델이 스스로 쓴 답을 냈습니다. 그래서 안내에는 태스크에서 쓰는 방법을 적습니다.
- 제미나이 도움말에는 크기 한도가 100MB로만 적혀 있지만, 2026-12-27에 올려 보니 푼 크기 1,543,376바이트는 받고 2,612,115바이트는 "Couldn't upload the skill"로 거절했습니다. 그래서 `SKILL_MAX_BYTES`(1,545,000)에 맞춰 판례를 고릅니다. 스킬 문서에 번호가 나오는 사건, `ALSO`의 쟁점, 언론 분쟁 낱말이 많은 판결 순서로 담고 선거보도 심의결과에 10%를 씁니다. 목록과 파일 구분에 6,000바이트(`LISTING_BYTES`)를 남긴 뒤 판례가 모두 들어가면 몫을 나누지 않고 전부 담습니다. 자료 안내의 건수와 날짜, 판본 번호(`snapshot_id`)도 담은 것으로 다시 만듭니다. 빌더는 zip을 풀어 한 번 실행하고, 다시 만든 색인의 표 정의와 담은 판례의 모든 줄이 원래 색인과 같을 때만 파일을 남깁니다.
- `tests/mcp/test_web_plugin.py`가 합성 색인으로 전체 흐름을 확인합니다.

## 검색 색인과 원문 인용 상한

- 검색 순서는 사건번호·조문 정확 검색, FTS5 trigram BM25, 2글자 질의어 보완입니다. 벡터 검색은 하지 않습니다. `stance=counter`는 같은 질의 결과 중 청구 배척·면책 표지가 있는 자료를 앞에 둡니다.
- 재배포 허락(`redistribute_raw`·`redistribute_derivatives`)이 `allowed`가 아닌 소스는 사용자 화면에 보이는 인용(`display_text`)을 300자 이내로 자릅니다(`DISPLAY_QUOTE_MAX_CP`). 내부 판단용 `text`는 전문입니다. `display_text`가 `text`와 같으면 응답에서 생략합니다. `limit`이 6 이상이면 1,200자를 넘는 passage는 `text` 대신 원문 조각(`excerpts`)을 줍니다.
- 색인 기준일(구축일·최신 결정일)과 분석 기준일(`legal_as_of`, 기사 발행 예정일)은 따로 표시합니다.
- 색인은 데이터 폴더의 `index/`에서 찾습니다. 순서는 `PRESS_DISPUTE_DATA_DIR`, `CLAUDE_PLUGIN_DATA`, 기본 위치입니다. `--plugin-dir`로 직접 로드하면 `CLAUDE_PLUGIN_DATA`가 잡히므로 기본 위치의 색인을 쓰려면 `PRESS_DISPUTE_DATA_DIR`을 지정합니다. 색인을 새로 설치하면 MCP 서버(Claude Code)를 다시 시작해야 합니다.

## 수정안 검사의 남은 한계

수정안을 고친 기사에 넣을지는 `edit_checks.py`와 `edit_checks_context.py`가 정합니다(UDEC-45). 둘 가운데 하나를 고치면 `tests/engine/test_eng_edit_checks.py`의 사례가 모두 그대로 걸리는지 확인합니다.

- 놓칠 수 있는 것: 한글로 쓴 수(`두 명`), 숫자 앞뒤에서 뜻을 바꾸는 말(`약`·`영하`·`넘는`), 목록에 없는 입장·취재 표현, 입장 표현에서 두 어절 넘게 떨어진 서술어, 발언 주체나 새 인명의 교체, 숫자·인용·입장 표현이 없는 문장의 삭제.
- 뜻이 같은데 보류하는 것: 날짜와 단위의 표기만 바꾼 수정, 숫자 뒤 조사만 바꾼 수정, `이상 징후`처럼 비교 표현과 글자가 같은 일반 단어. 빈칸 개수만 다른 것은 같은 것으로 봅니다.
- `check_replacement`를 위치 없이 부르면 같은 구절이 수천 번 나오는 글에서 느립니다. 제출 경로는 위치를 넘깁니다.
- 평가 도구(`evals/evalkit.py`)의 패소 확률 표현 검사는 `패소율은 5%` 꼴을 찾습니다. `5%의 패소율`처럼 순서가 다르면 놓치고, `배상액이 5% 늘어날 가능성`은 잘못 잡습니다.

## 채팅용 답의 남은 한계

채팅용 답은 `render.py`의 `render_answer`가 완성합니다. 원고의 기호가 화면에서 서식으로 바뀌지 않도록 `_plain`이 역슬래시를 붙입니다. 이 함수를 고치면 표, 겹친 대괄호, 빈 줄, 들여쓰기, HTML 표기, 이메일을 섞은 무작위 글을 마크다운 변환기로 그려 원문과 견줍니다.

- 복사 단추가 마크다운 원문을 옮기는 화면에서는 역슬래시가 함께 복사될 수 있습니다. 파일로 저장할 때는 원문 글자를 그대로 씁니다.
- 검토하지 못한 구간은 `coverage_notes`에서 "검토하지 못"이 들어 있는 항목을 통째로 답에 옮깁니다. 색인 규모를 같은 말로 적으면 그 항목도 나옵니다.
- 모델이 확인 사항을 `[자동검사 …] 영어 설명` 꼴로 직접 적으면 서버의 자동검사 문구로 보고 표에서 뺍니다.
- '일정 확정'처럼 절차 단계와 글자가 같은 말이 제목에 있으면 절차 단계를 확인하라는 안내가 붙을 수 있습니다.
