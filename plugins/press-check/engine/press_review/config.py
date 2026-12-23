"""경로와 정책 상수. 환경변수 해석은 여기에만 둔다."""
from __future__ import annotations

import os
import shlex
import sys
from pathlib import Path

SCHEMA_VERSION = "0.1"
POLICY_VERSION = "draft-0.1"
DISPLAY_TOP_N = 5          # 첫 화면 표시 건수(D4)
DEFAULT_TTL_SECONDS = 1800  # 세션 메모리 보관 30분(D4)
REASON_MAX_CHARS = 100
MAX_STORE_ITEMS = 16        # 서버 메모리에 두는 원고·보고서 합계 상한(F2). 넘으면 가장 오래된 것부터 제거

# 번들 색인(판례·헌재·법고을 판결·선거심의 결과) 릴리스 위치(UDEC-34). 아래 고정값과 짝이 맞아야 하므로 태그를 고정한 주소만 쓴다(releases/latest 는 다음 릴리스에서 어긋난다). 끝에 '/' 포함.
# 호스트가 .invalid 이면 자리표시자로 보고 ``install-bundle`` 이 내려받지 않고 중단한다.
BUNDLE_RELEASE_BASE_URL = "https://github.com/JINKOO1991/press-check/releases/download/bundle-20261223/"
BUNDLE_INFO_NAME = "bundle-info.json"
# 번들 기대값 고정(UDEC-34). 릴리스에서 받은 bundle-info.json 의 해시는 전송 손상만 막고 릴리스 교체는 못 막으므로, 최종 번들 파일의 sha256·크기·파일 이름을
# 이 코드에 고정한다. 세 값은 모두 None(고정 전: --sha256 을 직접 주어야 설치) 이거나 모두 설정이어야 하고, 일부만 설정이면 install-bundle 이 설정 오류로 중단한다.
BUNDLE_PIN_SHA256: str | None = "20d7c69b03760148ad965edb6650863df2a0c9b0e4dbb904a3df3d0113ea76b3"
BUNDLE_PIN_SIZE: int | None = 56197120
BUNDLE_PIN_FILENAME: str | None = "corpus-idx-23cad5fc0ca15faa.sqlite"

PACKAGE_DIR = Path(__file__).resolve().parent
SCHEMAS_DIR = PACKAGE_DIR / "schemas"
FIXTURES_DIR = PACKAGE_DIR / "fixtures"


def _own_plugin_data(raw: str) -> bool:
    """CLAUDE_PLUGIN_DATA 가 이 플러그인의 것인지: 경로 구성요소 중 하나에 'press-check' 가 있어야 한다.

    Claude Code 셸에는 다른 플러그인의 CLAUDE_PLUGIN_DATA 가 상속될 수 있다(2026-10-08 실측: codex 플러그인 경로).
    """
    return any("press-check" in part for part in Path(raw).parts)


def default_data_dir() -> Path:
    """환경변수가 없을 때의 기본 데이터 위치."""
    return Path.home() / ".local" / "share" / "press-dispute-review"


def data_dir() -> Path:
    """코퍼스 등 영속 자료의 위치(저장소 밖). 만들지는 않는다. 엔진과 수집 CLI가 이 함수 하나를 쓴다.

    우선순위: PRESS_DISPUTE_DATA_DIR -> CLAUDE_PLUGIN_DATA(경로에 press-check 가 있을 때만)
    -> ~/.local/share/press-dispute-review
    """
    v = os.environ.get("PRESS_DISPUTE_DATA_DIR", "").strip()
    if v:
        return Path(v).expanduser()
    v = os.environ.get("CLAUDE_PLUGIN_DATA", "").strip()
    if v and _own_plugin_data(v):
        return Path(v).expanduser()
    return default_data_dir()


def install_command(folder) -> str:
    """이 데이터 폴더에 번들 색인을 설치하는 한 줄 명령. 터미널에는 CLAUDE_PLUGIN_DATA 가 없어 기본 폴더에 설치되므로, 서버가 보는 폴더를 명령에 적어 준다."""
    q = shlex.quote
    return f"PRESS_DISPUTE_DATA_DIR={q(str(folder))} PYTHONPATH={q(str(PACKAGE_DIR.parent))} {q(sys.executable or 'python3')} -m press_review install-bundle"


def allow_synthetic() -> bool:
    """PRESS_REVIEW_ALLOW_SYNTHETIC=1 이면 실색인이 없을 때 MCP 서버가 합성(fixture) 코퍼스 근거를 돌려준다. 기본은 거부."""
    return os.environ.get("PRESS_REVIEW_ALLOW_SYNTHETIC", "").strip() == "1"


def percentage_requested() -> bool:
    """PRESS_DISPUTE_ENABLE_PERCENTAGE가 켜져 있는지. 켜져 있어도 % 출력은 구현하지 않고 경고만 한다(D4)."""
    return os.environ.get("PRESS_DISPUTE_ENABLE_PERCENTAGE", "").strip().lower() in ("1", "true", "yes", "on")


def private_mkdir(path) -> None:
    """없는 폴더만 0700으로 만든다(F5). 이미 있는 폴더의 권한은 바꾸지 않는다."""
    p = Path(path)
    missing = []
    while not p.exists() and p not in missing:
        missing.append(p)
        if p.parent == p:
            break
        p = p.parent
    for d in reversed(missing):
        try:
            d.mkdir(mode=0o700)
        except FileExistsError:
            continue
        try:
            os.chmod(d, 0o700)
        except OSError:
            pass
