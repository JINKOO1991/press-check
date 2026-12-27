"""표와 상세 설명 렌더링(markdown). 별은 검토 우선순위이며 확률이 아니다."""
from __future__ import annotations

import re
from typing import Any, Callable

from . import config

STAR_NOTE = "별(★)은 실제 분쟁 발생 확률이 아니라 검토 우선순위입니다."
STAR_MEANING = {1: "★☆☆ 확인 권고", 2: "★★☆ 수정·보강 검토", 3: "★★★ 발행 전 집중 검토"}
NOTICE_LINE = STAR_NOTE + " 이 결과는 법률 자문이 아닙니다."
HEADER = "| 문제 표현 | 검토 필요도 | 이유 | 이렇게 고치세요 |"
LAST_LINE = "자동 검토라 놓친 부분이 있을 수 있습니다. 판례 근거나 자세한 이유는 물어보시면 보여 드립니다(30분 안)."
MAX_QUOTE_CELL = 60
_AUTO_CHECK = re.compile(r"\[자동검사 ([A-Z_]+)\] [a-z]")      # review 가 replace 수정안에 붙이는 영어 사유. 표에는 무엇을 볼지만 한국어로 적는다
_CHANGED = {"NUMBER_CHANGED": "숫자", "QUOTE_CHANGED": "따옴표", "STANCE_CHANGED": "입장 표현", "NEGATION_CHANGED": "부정 표현", "NEW_PROPER_NOUN": "이름"}

_DETAIL_LABELS = [
    ("applicable_issue", "적용 쟁점"),
    ("article_context", "기사 맥락"),
    ("support", "지지 근거"),
    ("differences", "사례와의 차이"),
    ("counter_arguments", "표현의 자유·공익 보도 측 근거"),
    ("required_checks", "필요한 취재 확인"),
    ("uncertainty", "불확실성"),
]


def stars(n: int) -> str:
    return "★" * n + "☆" * (3 - n)


def _cell(s: str) -> str:
    return " ".join(str(s).replace("|", "\\|").split())


def _short(s: str, n: int = MAX_QUOTE_CELL) -> str:
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _edit_cell(f: dict) -> str:
    se = f["suggested_edit"]
    notes = se.get("required_verification") or []
    if se["mode"] == "replace":
        ver = "; ".join(v for v in notes if not _AUTO_CHECK.match(v))
        auto = "·".join(dict.fromkeys(_CHANGED.get(m[1], "표현") for m in map(_AUTO_CHECK.match, notes) if m))
        return se["replacement"] + (f" (발행 전 확인: {ver})" if ver else "") + (f" (자동 반영 안 함: {auto} 확인 필요)" if auto else "")
    ver = "; ".join(notes)
    if se["mode"] == "verify_first":
        return "발행 전 확인: " + (ver or "(확인 항목 미기재)")
    return "추천 수정 없음" + (f" (확인: {ver})" if ver else "")


def _by_stars(report: dict) -> list[dict]:
    return sorted(report["findings"], key=lambda f: -f["priority_stars"])  # 안정 정렬: 같은 별은 입력 순서(원문 위치순)


def _row(f: dict, problem: str, esc: Callable[[str], str] = str) -> str:
    reason = f["reason_short"] + ("" if f["evidence"] else " [근거 미확보]")
    return "| " + " | ".join([_cell(problem), stars(f["priority_stars"]), _cell(esc(reason)), _cell(esc(_edit_cell(f)))]) + " |"


def _places(blocks: list[dict]) -> dict[str, str]:
    """블록 위치의 한국어 이름. 구조화 원고는 block_id 를 자유롭게 지으므로 구역과 순서로 센다."""
    names: dict[str, str] = {}
    seen: dict[str, int] = {}
    for b in blocks:
        s = b["section"]
        n = seen[s] = seen.get(s, 0) + 1
        names[b["block_id"]] = f"본문 {n}번째 문단" if s == "body" else {"title": "제목", "subtitle": "부제", "caption": "사진 설명"}[s] + (f" {n}" if n > 1 else "")
    return names


def _plain(text: str, beside: str = "") -> str:
    """원고의 기호가 채팅 화면에서 서식으로 바뀌지 않게 한다(물결표 두 개는 취소선이 되고 '[사진]: …' 줄은 사라진다).

    복사 단추는 역슬래시까지 옮길 수 있으므로, 서식이 될 수 있는 모양이 문단에 있을 때만 그 기호를 문단 안에서 모두 막는다.
    어느 자리가 서식이 되는지 화면의 규칙을 따라 계산하지 않는다(표와 겹친 대괄호에서 글자가 사라진 적이 있다).
    beside 는 표의 한 칸에 이어 쓰는 글 전체다. 기호의 짝이 옆 구절에 있을 수 있어 막을지는 이 글로 정한다."""
    text = re.sub(r"(?m)^[ \t]+", "", re.sub(r"\r\n?", "\n", text)).strip().replace("\\", "\\\\")
    for mark, risky in (("~", "~[^~]*~"), ("*", r"\*[^*]*\*"), ("`", "`[^`]*`"), ("[", r"\][(:]"), ("|", r"\n")):
        if re.search(risky, beside or text):
            text = text.replace(mark, "\\" + mark)
    text = re.sub(r"(?<![^\W_])_|_(?![^\W_])|<(?=[!-~])|&(?=#?\w+;)", r"\\\g<0>", text)
    return re.sub(r"(?m)^(?:\d{1,9}(?=[.)](?:\s|$))|(?=>|[#+=:*-](?:\W|$)))", r"\g<0>\\", text)      # 줄머리의 제목·목록·인용·표 기호


def _inline(text: str, beside: str = "") -> str:
    return _plain(" ".join(str(text).split()), " ".join(beside.split()))


def _answer_row(f: dict, places: dict[str, str]) -> str:
    """답에 넣는 표의 한 줄. 같은 구절을 같은 말로 고치는 곳은 위치를 합치고, 함께 고치는 구절이 다르면 위치마다 따로 적는다."""
    se = f["suggested_edit"]
    spots: dict[tuple, dict[str, None]] = {}
    for e in ({"span": f["span"], "replacement": se.get("replacement")}, *(se.get("related_edits") or [])):
        spots.setdefault((e["span"]["quote"], e["replacement"]), {})[places[e["span"]["block_id"]]] = None
    if len(spots) > 1:
        f = {**f, "suggested_edit": {**se, "replacement": " / ".join(f"{', '.join(at)}: {new or '(삭제)'}" for (_, new), at in spots.items())}}
    cell = " ".join(_short(quote) for quote, _ in spots)
    return _row(f, " / ".join(f"**{', '.join(at)}**: {_inline(_short(quote), cell)}" for (quote, _), at in spots.items()), _inline)


def render_answer(report: dict, revision: dict, top_n: int = config.DISPLAY_TOP_N) -> str:
    """채팅에 그대로 보여 줄 답: 표, 고친 기사, 마지막 줄. 모델이 다시 쓰면 번역되거나 다른 절이 붙어서 여기서 완성한다."""
    findings = _by_stars(report)
    missed = [n.strip() for n in report.get("coverage_notes") or [] if "검토하지 못" in n]      # 모델이 적은 미검토 구간(SKILL 2단계의 문구). 서버가 붙이는 안내에는 이 말이 없다
    if not findings:
        if report["overall_status"] == "insufficient_information":
            return "원고만으로는 판단하지 못했습니다. 문제가 없다는 뜻이 아닙니다."
        return " ".join([*missed, ("나머지에서는 " if missed else "") + "분쟁이 될 만한 표현을 찾지 못했습니다. 법적으로 안전하다는 뜻은 아닙니다."])
    places = _places(revision["revised_blocks"])

    def where(ids: set[str]) -> str:
        """지적들의 위치. 함께 고치는 구절(related_edits)도 넣는다."""
        spans = [s for f in report["findings"] if f["finding_id"] in ids for s in (f["span"], *(r["span"] for r in f["suggested_edit"].get("related_edits") or []))]
        return ", ".join(dict.fromkeys(places[s["block_id"]] for s in spans))

    shown = findings[: max(0, top_n)]
    hidden = {f["finding_id"] for f in findings[len(shown):]}
    out = [NOTICE_LINE, "\n".join([HEADER, "|---|---|---|---|", *(_answer_row(f, places) for f in shown)])]
    if hidden:
        out.append(f"검토 필요도가 낮은 항목 {len(hidden)}건이 더 있습니다({where(hidden)}).")
    out += missed
    if not revision["applied"]:
        return "\n\n".join([*out, "자동으로 고친 곳은 없습니다. 표를 보고 직접 고쳐 주세요.", LAST_LINE])
    left = {p["finding_id"] for p in revision["proposals"]}
    if left:
        out.append(f"아래 기사는 완성본이 아닙니다. 자동으로 고치지 않은 곳: {where(left)}. 표를 보고 직접 확인해 주세요.")
    for a in revision["applied"]:
        if a["finding_id"] in hidden:
            checks = "; ".join(a["required_verification"])
            out.append(f"표에 없지만 고친 곳: {where({a['finding_id']})}" + (f" (발행 전 확인: {checks})" if checks else ""))
    if any(w["code"].startswith("STAGE_MISMATCH") for w in revision["flow_warnings"]):
        out.append("고친 제목·부제와 본문의 절차 단계(수사, 기소, 판결 등)가 서로 맞는지 확인해 주세요.")
    return "\n\n".join([*out, "**고친 기사**", *(_plain(b["text"]) for b in revision["revised_blocks"]), "---", LAST_LINE])


def render_table(report: dict, top_n: int = config.DISPLAY_TOP_N) -> str:
    findings = _by_stars(report)
    shown = findings[: max(0, top_n)]
    hidden = len(findings) - len(shown)
    lines = [NOTICE_LINE]
    if report.get("execution_mode") == "synthetic_example":
        lines.append("합성(예제) 실행입니다. 근거 passage는 실제 판결·결정이 아니며 법적 판단에 쓸 수 없습니다.")
    lines.append("")
    if shown:
        lines += [HEADER, "|---|---|---|---|"]
        for f in shown:
            sp = f["span"]
            lines.append(_row(f, f"{_short(sp['quote'])} ({sp['block_id']} {sp['start']}-{sp['end']}) [{f['finding_id']}]"))
        if hidden:
            lines += ["", f"숨김 {hidden}건: 더 보기를 요청하면 나머지를 표시합니다(finding_id로 상세 설명도 요청할 수 있습니다)."]
    else:
        lines.append(f"표시할 검토 항목이 없습니다 (상태: {report['overall_status']}).")
        if report["overall_status"] == "no_actionable_findings":
            lines.append("이는 법적 안전을 보장한다는 뜻이 아닙니다.")
    notes = report.get("coverage_notes") or []
    if notes:
        lines += ["", "범위 안내:"] + [f"- {n}" for n in notes]
    return "\n".join(lines)


def _as_lines(v: Any) -> list[str]:
    if isinstance(v, str):
        return [v]
    if isinstance(v, list):
        return [str(x) for x in v]
    return [str(v)]


def render_detail(report: dict, finding_id: str, explanation: dict | None) -> str:
    f = next((x for x in report["findings"] if x["finding_id"] == finding_id), None)
    if f is None:
        raise KeyError(finding_id)
    sp, se = f["span"], f["suggested_edit"]
    out = [
        f"## {f['finding_id']}: {f['issue_category']}",
        "",
        f"- 문제 구절: “{sp['quote']}” ({sp['block_id']}, code point {sp['start']}-{sp['end']})",
        f"- 검토 필요도: {STAR_MEANING[f['priority_stars']]}",
        f"- 근거 확신도: {f['review_confidence']} / 검증 상태: {f['validation_status']}",
        f"- 위험 채널: {', '.join(f['risk_channels']) or '(없음)'}",
        f"- 사유: {f['reason_short']}",
        "",
        "### 추천 수정안",
        _edit_cell(f),
        "",
        NOTICE_LINE,
    ]
    for r in se.get("related_edits", []):
        rs = r["span"]
        out.append(f"- 연결 수정 ({rs['block_id']} {rs['start']}-{rs['end']}): “{rs['quote']}” -> {r['replacement']}")
    out += ["", "### 근거"]
    if f["evidence"]:
        for e in f["evidence"]:
            out.append(f"- {e['authority_type']} {e['source_id']}/{e['passage_id']} ({e['locator']['kind']}: {e['locator']['value']}) {e['url']}")
    else:
        out.append("- 근거 미확보 (확신도 low, 추가 정보 필요)")
    if f["counter_considerations"]:
        out += ["", "### 반대 고려"] + [f"- {c}" for c in f["counter_considerations"]]
    out += ["", "### 상세 설명"]
    if not explanation:
        out.append("상세 설명이 제출되지 않았습니다.")
    else:
        known = {k for k, _ in _DETAIL_LABELS}
        for key, label in _DETAIL_LABELS:
            if key in explanation:
                out.append(f"**{label}**")
                out += [f"- {x}" for x in _as_lines(explanation[key])]
        for key in explanation:
            if key not in known:
                out.append(f"**{_cell(key)}**")
                out += [f"- {x}" for x in _as_lines(explanation[key])]
    return "\n".join(out)
