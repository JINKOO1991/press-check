# 기사 분쟁 검토 (press-check)

기사를 내보내기 전에 분쟁이 될 만한 표현을 찾고 고칠 문장을 제안합니다. 클로드와 챗GPT 채팅에서 씁니다.

> **법률 자문이 아닙니다.** 별(★)은 먼저 살펴볼 순서이며 분쟁이나 패소 확률이 아닙니다. 마지막 판단은 기자와 편집 책임자가 합니다.

## 쓰는 법

새 채팅에 기사를 제목과 부제까지 붙여 넣고 이렇게 말하세요.

- "이 기사 내보내기 전에 검토해 줘."
- "제목이 본문보다 앞서 나간 곳이 있는지 봐 줘."
- "첫 번째 항목 자세히 설명해 줘."

문제 표현, 이유, 고칠 문장을 담은 표와 고친 기사가 나옵니다.

보도자료나 취재 메모를 붙여 넣고 "기사로 써 줘"라고 해도 됩니다. 분쟁이 될 만한 대목과 비슷한 판례를 먼저 확인하고 쓴 뒤 검토합니다. 자료에 없는 사실이나 반론은 만들지 않습니다.

## 추가하는 법

- **클로드**: [플러그인](https://claude.ai/customize/plugins) → 추가 → 마켓플레이스 추가에 `JINKOO1991/press-check`를 넣고, 목록에 나온 "기사 분쟁 검토 (채팅용)"을 추가합니다. 실행되지 않으면 설정 → 기능에서 "코드 실행 및 파일 생성"을 켭니다.
- **챗GPT**: [press-check-web.zip](https://github.com/JINKOO1991/press-check/releases/download/bundle-20261223/press-check-web.zip)을 내려받아 플러그인 메뉴에서 ZIP 파일로 추가합니다. 압축은 풀지 않습니다.
- **Claude Code**: 이 플러그인 대신 `press-check`를 설치합니다. 방법은 [첫 화면](https://github.com/JINKOO1991/press-check)에 있습니다.

## 실행하는 것과 저장하는 것

- 스킬 폴더의 Python 파일(`scripts/press_check.py`)을 클로드나 챗GPT의 실행 공간에서 돌립니다. 인터넷에 접속하지 않고 다른 프로그램을 설치하지 않습니다.
- 원고와 검토 결과는 실행 공간의 임시 폴더에 둡니다. 30분이 지난 것은 다음 실행 때 지웁니다. 개발자에게 전송되는 정보는 없습니다.
- `scripts/data/`의 파일은 판례 검색용 SQLite 데이터베이스를 xz로 압축해 나눈 것이며 실행 코드가 아닙니다. 처음 실행할 때 합쳐서 풀고 SHA-256이 맞을 때만 엽니다.
- 기사 내용은 쓰는 서비스의 회사(클로드는 Anthropic, 챗GPT는 OpenAI)로 전송됩니다. 알려지면 안 되는 취재원 정보는 지우고 넣으세요.

## 들어 있는 자료

법원 판결(법제처 국가법령정보센터, 법원도서관 법고을), 헌법재판소 결정(법제처 국가법령정보센터, 헌법재판소), 선거보도 심의결과(중앙선거관리위원회 인터넷선거보도심의위원회) 2,079건입니다. 자료에는 코드의 MIT 라이선스가 적용되지 않습니다. 선거보도 심의결과는 왜곡 없음·비영리·출처 명시·공익 목적 조건에서만 쓸 수 있고, 미세조정에는 따로 허락이 필요합니다. 여기에 적은 기관·회사와 제휴하거나 승인을 받은 관계가 아닙니다.

## 문의

[GitHub 이슈](https://github.com/JINKOO1991/press-check/issues)에 남겨 주세요. 이슈는 공개되므로 원고와 취재원 정보는 적지 마세요. 자료를 빼 달라는 요청은 [이 절차](https://github.com/JINKOO1991/press-check/blob/main/docs/TAKEDOWN_REQUESTS_KO.md)로 받아 7일 안에 조치합니다. 한계와 개발 문서는 [본 저장소](https://github.com/JINKOO1991/press-check)에 있습니다.

## In English

Reviews Korean news drafts before publication. It lists expressions that may lead to a press dispute, explains why, and suggests minimal edits, using 2,079 bundled Korean court decisions, Constitutional Court decisions and election-coverage review results. The review results are for non-commercial, public-interest use with attribution and without distortion; fine-tuning needs separate permission. It runs a bundled Python script in the chat's own sandbox, makes no network requests, installs nothing, and deletes drafts older than 30 minutes on the next run. The files in `scripts/data/` are an xz-compressed SQLite database split into parts, not code. Not legal advice.
