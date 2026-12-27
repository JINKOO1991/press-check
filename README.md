# press-check

기사를 내보내기 전에 분쟁이 될 만한 표현을 찾고 고칠 문장을 제안합니다.

> **법률 자문이 아닙니다.** 별(★)은 먼저 살펴볼 순서이며 분쟁이나 패소 확률이 아닙니다. 마지막 판단은 기자와 편집 책임자가 합니다.

## 클로드·챗GPT·제미나이 홈페이지에서 쓰기

1. 플러그인을 추가합니다. 한 번만 하면 됩니다.
   - 클로드: [플러그인](https://claude.ai/customize/plugins) → 추가 → 마켓플레이스 추가에 `JINKOO1991/press-check`를 넣고, 목록에 나온 "기사 분쟁 검토 (채팅용)"을 추가합니다. 실행되지 않으면 설정 → 기능에서 "코드 실행 및 파일 생성"을 켭니다.
   - 챗GPT: [press-check-web.zip](https://github.com/JINKOO1991/press-check/releases/download/bundle-20261223/press-check-web.zip)을 내려받아 플러그인 메뉴에서 ZIP 파일로 추가합니다. 압축은 풀지 않습니다.
   - 제미나이: [press-check-gemini.zip](https://github.com/JINKOO1991/press-check/releases/download/bundle-20261223/press-check-gemini.zip)을 내려받습니다. 컴퓨터에서 [제미나이](https://gemini.google.com)를 열고 맞춤설정 → 스킬 → 만들기 → 업로드에서 이 파일을 넣은 뒤, 계속과 만들기를 누릅니다. 압축은 풀지 않습니다. 만 18세 이상의 개인 구글 계정으로 쓰고, 제미나이 활동 기록을 켜 둡니다.
2. 새 채팅에 기사를 붙여 넣고 "검토해 줘"라고 보냅니다. 제미나이에서는 입력 칸 아래의 **태스크**를 먼저 누르고, `@`를 입력해 press-check를 고른 뒤 붙여 넣습니다.

문제 표현, 이유, 고칠 문장을 담은 표와 고친 기사가 나옵니다. 근거가 궁금하면 "첫 번째 항목 자세히 설명해 줘"라고 물어보세요.

## Claude Code에서 쓰기

컴퓨터에 Python이 있어야 합니다.

```text
/plugin marketplace add JINKOO1991/press-check
/plugin install press-check@press-check
```

Claude Code를 다시 시작한 뒤 기사를 붙여 넣고 "검토해 줘"라고 입력합니다. 보도자료나 취재 메모를 붙여 넣고 "기사로 써 줘"라고 하면, 분쟁이 될 만한 대목을 먼저 확인하고 기사를 씁니다. 처음 쓸 때 판례 자료(약 56MB)를 설치할지 묻습니다. 막히면 [처음 쓰는 분을 위한 안내](docs/USER_GUIDE_KO.md)를 보세요.

## Codex에서 쓰기

컴퓨터에 Python이 있어야 합니다. 터미널에 두 줄을 차례로 입력합니다.

```text
codex plugin marketplace add JINKOO1991/press-check
codex plugin add press-check-web@press-check
```

Codex를 새로 연 뒤 기사를 붙여 넣고 "검토해 줘"라고 입력합니다.

## 알아 둘 것

- 기사 내용은 쓰는 서비스의 회사(클로드는 Anthropic, 챗GPT와 Codex는 OpenAI, 제미나이는 Google)로 전송됩니다. 알려지면 안 되는 취재원 정보는 지우고 넣으세요.
- 근거는 판결, 헌법재판소 결정, 선거보도 심의결과 2,079건에서 찾습니다. 제미나이용에는 이 가운데 언론 분쟁과 가까운 것을 골라 담았습니다.
- 지적이 없어도 법적으로 안전하다는 뜻은 아닙니다. [검증 범위와 한계](plugins/press-check/README.md#한계와-사용-범위)
- 자료를 빼 달라는 요청은 [이 절차](docs/TAKEDOWN_REQUESTS_KO.md)로 받아 7일 안에 조치합니다.

<details>
<summary>개인정보·출처·면책 고지</summary>

- **전송과 보관**: 원고는 미국 소재 제공자(클로드·Claude Code는 Anthropic, 챗GPT·Codex는 OpenAI, 제미나이는 Google)의 모델로 전송됩니다. 요금제별 학습·보존 조건은 제공자 정책을 따릅니다. 홈페이지에서는 원고가 대화 기록에 남고, 검토하는 동안 그 회사의 실행 공간에도 저장됩니다. 제미나이에서는 활동 기록에도 남을 수 있으며, 태스크가 저장한 실행 자료는 태스크 설정에서 지울 수 있습니다. Claude Code에서는 플러그인이 원고를 서버 메모리에 30분만 둡니다. 이와 별개로 Claude Code 로컬 기록(`~/.claude/projects/` 아래 평문, 기본 30일)에 원고가 남을 수 있습니다. Codex에서는 원고가 컴퓨터의 임시 폴더(30분이 지난 것은 다음 실행 때 지움)와 Codex 기록(`~/.codex/sessions/`)에 남을 수 있습니다. [자세히](docs/USER_GUIDE_KO.md#5-개인정보보안-안내)
- **판례 자료 출처**: 법제처 국가법령정보센터, 헌법재판소, 법원도서관 법고을, 중앙선거관리위원회 인터넷선거보도심의위원회. 자료 이용 조건은 [플러그인 설명](plugins/press-check/README.md#근거-자료-설치)에 있습니다.
- **제휴 관계 아님**: 법제처, 법원, 헌법재판소, 언론중재위원회, 인터넷선거보도심의위원회, Anthropic, OpenAI, Google 등 여기에 적은 어떤 기관·회사와도 제휴하거나 승인을 받은 관계가 아닙니다.
- **면책**: 소프트웨어는 있는 그대로 제공되며 결과의 정확성이나 특정 목적에 대한 적합성을 보증하지 않습니다. 영문 [LICENSE](LICENSE)가 우선하며 이 고지는 라이선스를 바꾸지 않습니다. 이 고지는 법이 허용하지 않는 범위(고의 또는 중과실 등)의 책임까지 배제하려는 것이 아닙니다.

</details>

[플러그인 설명](plugins/press-check/README.md) · [개발 문서](docs/DEVELOPER_GUIDE.md) · 코드 라이선스 [MIT](LICENSE)
