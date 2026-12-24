"""draft 스킬 지침의 구조 회귀 테스트: 도구 이름, 고정 머리말, 쓰기 도구 미허용."""
import re

import pdr_engine_paths as paths

SKILL = paths.REPO / "plugins" / "press-check" / "skills" / "draft" / "SKILL.md"
PREFIX = "mcp__plugin_press-check_press-review__"
SERVER_TOOLS = ("prepare_article", "search_cases", "submit_report", "explain_finding", "corpus_status", "build_revision")


def _parts():
    text = SKILL.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, flags=re.S)
    assert m, "frontmatter 없음"
    return m.group(1), m.group(2)


def _allowed_tools():
    fm, _ = _parts()
    m = re.search(r"^allowed-tools:\s*(.+)$", fm, flags=re.M)
    assert m, "allowed-tools 없음"
    return m.group(1).split()


def test_draft_frontmatter_name():
    fm, _ = _parts()
    assert re.search(r"^name:\s*draft\s*$", fm, flags=re.M)
    assert re.search(r"^description:\s*\S", fm, flags=re.M)


def test_draft_allowed_tools_has_all_server_tools():
    tools = _allowed_tools()
    for t in SERVER_TOOLS:
        assert PREFIX + t in tools
    assert PREFIX + "build_revision" in tools


def test_draft_allowed_tools_has_no_write_or_edit():
    tools = _allowed_tools()
    for t in tools:
        assert t.split("(")[0] not in ("Write", "Edit", "MultiEdit", "NotebookEdit")


def test_risk_check_comes_before_writing():
    """쓰기 전 점검(판례 검색 포함)이 작성 규칙과 원고 등록보다 앞에 있어야 한다."""
    _, body = _parts()
    guide = (SKILL.parent / "writing.md").read_text(encoding="utf-8")
    step = body[body.index("## 2. "):body.index("## 3. ")]
    assert "(writing.md)" in step and step.index("search_cases") < step.index("prepare_article")
    assert guide.index("## 나. 쓰기 전 점검") < guide.index("search_cases") < guide.index("## 다. 작성 규칙")
    assert 'stance: "support"' in guide and 'stance: "counter"' in guide


def test_writing_guide_puts_source_protection_first():
    """익명 요청은 실명 규칙보다 앞에 있고, 쓸 사실이 없으면 기사를 쓰지 않는다."""
    _, body = _parts()
    guide = (SKILL.parent / "writing.md").read_text(encoding="utf-8")
    assert guide.index("**익명 요청이 먼저다.**") < guide.index("이름과 직함을 쓴다") < guide.index("실명을 유지한다")
    first = next(ln for ln in guide.split("\n") if ln.startswith("**익명 요청이 먼저다.**"))
    assert "익명이나 비공개를 조건으로 말한 취재원은" in first and '기사, "기자 확인 필요" 목록, 검색 질의 어디에도 쓰지 않는다' in first
    assert "받은 재료를 모두 합해도 기사에 쓸 사실이 하나도 남지 않으면" in guide
    assert "주제만 받았거나 불명이면 최종 응답 첫 줄은 7단계의 미완료 머리말이다" in body and "| 기사 재료 없음 |" in body


def test_draft_body_has_fixed_headers():
    _, body = _parts()
    assert "`[press-check 검토 완료] report_id=<id> 적용 <n>건 미해결 <m>건 흐름경고 <k>건`" in body
    assert "`[press-check 검토 미완료] 사유=<짧은 사유>`" in body
