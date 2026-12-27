"""수정안(replacement) 결정적 검사: 새 사실이 들어갔는지 기계적으로 가려낸다.

판정은 경고(warning)가 기본이다. 의미 판단은 호스트 모델과 사람의 몫이고, 이 모듈은 흔한 사고만 막는다.
다음 둘은 오류(error)다: 원문에 없는 숫자 추가, 직접인용 구간 내부 변경(새 따옴표 인용 포함).

이식(숫자 검사 부분): 작성자 소유 코드(비공개)의 ``_nocomma`` 를 가져왔다.
같은 원본 파일의 ``norm``/``check_e2``의 인용 포함 검사는
NFKC·공백·따옴표를 지우는 느슨한 검사라서 위치·인용 일치(정규화 금지)에는 쓰지 않는다.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from typing import Any

from .textspan import find_all

# --- 이식: 작성자 소유 코드(비공개) -----------------------------
def _nocomma(s):
    return re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", unicodedata.normalize("NFKC", s or ""))      # 세 자리 구분 쉼표만 지운다('10,11일' 같은 나열은 그대로)

# --- 이식 끝 -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Issue:
    code: str
    level: str  # "error" | "warning"
    message: str


def has_errors(issues: list[Issue]) -> bool:
    return any(i.level == "error" for i in issues)


# ---------------------------------------------------------------- 인용 구간

_PAIRS = {"“": ("”", "direct"), "「": ("」", "direct"), "『": ("』", "direct"), "〝": ("〞", "direct"), "«": ("»", "direct"), "‘": ("’", "single")}
_SYMMETRIC = ('"', "＂")                       # 열고 닫는 글자가 같은 직접인용 부호(ASCII 와 전각)
_DIRECT_CLOSERS = frozenset(v[0] for v in _PAIRS.values() if v[1] == "direct")


_CLOSER_TO_OPENERS: dict[str, tuple[str, ...]] = {}
for _o, (_c, _k) in _PAIRS.items():
    _CLOSER_TO_OPENERS[_c] = _CLOSER_TO_OPENERS.get(_c, ()) + (_o,)


def scan_quotes(text: str, resets: frozenset | set = frozenset()) -> list[tuple[int, int, str]]:
    """따옴표 구간 전부(중첩 안쪽 구간 포함, 시작 위치순). 열린 따옴표를 쌓아 두고 닫는 부호가 나오면 짝이 되는 가장 가까운 열림까지 꺼낸다.

    닫히지 않은 따옴표는 구간이 아니다. ``resets`` 는 스택을 비우는 위치(예: 섹션이 바뀌는 블록의 시작)라서, 한 블록에서 닫히지 않은 따옴표가 먼 뒤쪽 인용의 닫는 부호와 짝지어지지 않는다.
    """
    out: list[tuple[int, int, str]] = []
    stack: list[tuple[str, int]] = []              # (여는 글자, 위치)
    for i, c in enumerate(text):
        if i in resets:
            stack.clear()
        if c in _SYMMETRIC:
            for d in range(len(stack) - 1, -1, -1):
                if stack[d][0] == c:
                    out.append((stack[d][1], i + 1, "direct"))
                    del stack[d:]
                    break
            else:
                stack.append((c, i))
        elif c in _PAIRS:
            stack.append((c, i))
        elif c in _CLOSER_TO_OPENERS:
            for d in range(len(stack) - 1, -1, -1):
                if stack[d][0] in _CLOSER_TO_OPENERS[c]:
                    out.append((stack[d][1], i + 1, _PAIRS[stack[d][0]][1]))
                    del stack[d:]
                    break
    out.sort()
    return out


_QUOTE_MARKS = frozenset("'＇`´′″‚‛„‟") | frozenset(_SYMMETRIC) | frozenset(_PAIRS) | frozenset(_CLOSER_TO_OPENERS)
_ASCII_SINGLE = re.compile(r"(?<![0-9A-Za-z가-힣])'(?!\s)[^'\n]+(?<!\s)'(?![0-9A-Za-z])")


def _marks_unclear(text: str) -> bool:
    """직접 인용의 짝을 정할 수 없는 문단인지: 여닫는 수가 맞지 않거나, 여닫는 모양이 같은 큰따옴표(")의 여는 자리 앞에 글자·숫자가 붙었거나(27"), 여닫는 자리의 빈칸이 어긋난다."""
    if has_unpaired_direct_mark(text):
        return True
    for c in _SYMMETRIC:
        at = [i for i, x in enumerate(text) if x == c]
        if any(text[i - 1:i].isalnum() or text[i + 1:i + 2].isspace() for i in at[::2]) or any(text[i - 1].isspace() for i in at[1::2]):
            return True
    return False


def unclear_sections(article: Any) -> set:
    """짝을 정할 수 없는 인용 부호가 있는 섹션. 여러 문단에 걸친 인용일 수 있어 그 섹션에서는 어느 문단이 인용 안인지 알 수 없다."""
    return {b.get("section") for b in article["blocks"] if _marks_unclear(b["text"])}


class _QuoteLayout:
    """기사 전체에서 본 블록별 직접 인용 구간. 인용 상태를 블록 경계 너머로 추적하고(블록을 줄바꿈으로 이은 전체에서 스캔, 섹션이 바뀌는 곳에서만 끊는다),
    블록 하나만 본 구간과 합친다. 한쪽에서라도 인용이면 인용으로 본다. 블록마다 한 번만 계산한다."""

    def __init__(self, blocks: list[dict], full: str):
        self._text = {b["block_id"]: b["text"] for b in blocks}
        self._offset: dict[str, int] = {}
        self._cache: dict[str, tuple[int, list[tuple[int, int]]]] = {}
        resets: set[int] = set()
        pos = 0
        for i, b in enumerate(blocks):
            if not i or b.get("section") != blocks[i - 1].get("section"):
                resets.add(pos)
            self._offset.setdefault(b["block_id"], pos)
            pos += len(b["text"]) + 1
        self._regions = [(a, z) for a, z, kind in scan_quotes(full, resets) if kind == "direct"]

    def of(self, bid: str) -> tuple[int, list[tuple[int, int]]]:
        """(전체에서의 시작 위치, 이 블록과 겹치는 직접 인용 구간(전체 기준))."""
        if bid not in self._cache:
            t, base = self._text[bid], self._offset[bid]
            regions = {r for r in self._regions if r[0] < base + len(t) and r[1] > base}
            regions |= {(a + base, z + base) for a, z, kind in scan_quotes(t) if kind == "direct"}
            self._cache[bid] = (base, sorted(regions))
        return self._cache[bid]


def quote_regions(text: str) -> list[tuple[int, int, str]]:
    """따옴표로 감싼 바깥 구간 [시작, 끝) (따옴표 포함)과 종류('direct' | 'single').

    direct: “…” 「…」 『…』 〝…〞 «…» "…" ＂…＂(쌍으로 짝지음). single: ‘…’(제목·용어 강조에도 쓰여 경고 수준).
    닫히지 않은 따옴표는 구간으로 보지 않는다. 중첩은 바깥 구간 하나로 센다(안쪽까지 보려면 ``scan_quotes``).
    """
    out: list[tuple[int, int, str]] = []
    end = -1
    for r in scan_quotes(text):
        if r[0] >= end:
            out.append(r)
            end = r[1]
    return out


def has_unpaired_direct_mark(text: str) -> bool:
    """quote_regions 로 짝지어지지 않고 남은 직접인용 부호(여는 쪽·닫는 쪽 모두)가 있으면 True. ‘’ 는 아포스트로피와 겹쳐 보지 않는다."""
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in _PAIRS and _PAIRS[c][1] == "direct":
            j = text.find(_PAIRS[c][0], i + 1)
            if j == -1:
                return True
            i = j + 1
            continue
        if c in _SYMMETRIC:
            j = text.find(c, i + 1)
            if j == -1:
                return True
            i = j + 1
            continue
        if c in _DIRECT_CLOSERS:
            return True
        i += 1
    return False


# ---------------------------------------------------------------- 부정어

# 한 글자 부정 접두(못간다·안했다)는 뒤에 한글이 바로 붙는 꼴도 센다. 못은 조사로 흔한 꼴(못에·못이)을 뺀다.
# 붙여 쓴 '안'은 제외 목록으로 명사를 거르지 않고(안방·안경·안개·안색·안락·안부·안주·안위·안보가 목록에서 새어 부정으로 셌다),
# 부정되는 용언 어간이 되는 음절(하·되·가·오·먹·보·받·나·있·해·쓰·지 활용형: 했한하됐된돼갔갈왔오먹봤본받나났있해써쓴지)이 바로 뒤따를 때만 센다. 안보·안가·안간힘·안산 같은 명사와 겹치는 음절(보·가·간·산 단독 활용형)은 뺐다.
_NEG = re.compile(r"않|없|아니|아닌|아님|아냐|아닙|(?<![가-힣])안(?=\s|$)|(?<![가-힣])못(?=\s|하|했|되|할|한|함|해)"
                  r"|(?<![가-힣])안(?=[했한하됐된되돼갔갈왔오먹봤본받나났있해써쓴지])|(?<![가-힣])못(?![에이을은도과와의으만까])(?=[가-힣])")


def count_negations(s: str) -> int:
    """부정어 개수. 안/않/없/아니(아닌·아님·아냐·아닙 포함)/못과 한 글자 접두형(못간다·안했다). 불·무 접두(불가능, 무관 등)는 세지 않는다. 자모가 분해된(NFD) 글은 합친 사본으로 센다."""
    return len(_NEG.findall(unicodedata.normalize("NFC", s or "")))


# ---------------------------------------------------------------- 글자 그대로 견주기

# 고친 기사에 자동으로 넣을 수정은 그 문단의 숫자, 따옴표 안, 입장 표현이 고치기 전과 글자 그대로여야 한다(UDEC-44).
# 뜻이나 단위를 풀지 않으므로 '5퍼센트'를 '5%'로, '3억원이다'를 '3억원이라고'로 바꿔도 걸린다. 입장·취재 표현은 다음 어절까지 견준다('해명을 요구했다'와 '해명을 들었다').
# 놓치는 것이 다른 검사 한 벌(edit_checks_context)과 함께 쓰고, 한쪽에서라도 걸리면 넣지 않는다(UDEC-45).
# 한계: 한글로 쓴 수(두 명), 숫자 앞뒤에서 뜻을 바꾸는 말(약·영하·넘는), 아래 목록에 없는 입장 표현은 보지 않는다.
_ENDS_IN_NUMBER = re.compile(r"\d[십백천만억조]*여?$|^[십백천만억조]+여?$")
_BOUND = re.compile(r"이상|이하|미만|초과")
_STANCE = re.compile(r"인정|부인|시인|해명|반박|반론|일축|답변|답하|응답|주장|거부|사과|동의")
_REPORTING = re.compile(r"취재|확인|밝혀졌|드러났")
_ASSERTED = re.compile(r"\S*(?:확인됐|확인했|밝혀졌|드러났)다\.?")            # 수정으로 빠져도 되는 취재 표현. '취재 중이다'가 빠지면 의혹이 사실로 바뀐다
_SIGN = re.compile(r"[-+±−–×÷=~∼<>]")
_SOURCE = re.compile(r"제보자|신고자|고발자|취재원")
_AGE = re.compile(r"[1-9]0대(?: [초중후]반)?(?: [남여]성)?")
_SOURCE_IS = re.compile(                                                    # 나이대가 제보자 본인의 것인 문장: '제보자는 시설팀 40대 여성으로,', '40대 제보자는'
    rf"(?:(?:이|그|당시|해당|최초|익명의|공익) )?(?:(?:{_SOURCE.pattern})(?: [A-Z가-힣]{{1,4}}씨)?[은는] (?:\S*[^\s이가] ){{0,6}}(?<![을를] ){_AGE.pattern}"
    rf"(?:이?다|였다|이었다|이며|이고|으?로(?:,| (?:알려|확인|전해|추정|파악)))|{_AGE.pattern}인? (?:{_SOURCE.pattern})[은는] )")
_SENTENCE_GAP = re.compile(r"(?<=다\.)\s*")


def _number_words(text: str) -> list[str]:
    """숫자가 든 어절. 수로 끝난 어절은 띄어 쓴 단위일 수 있는 다음 어절까지 묶는다('3 억 원', '1억여 원으로')."""
    t = unicodedata.normalize("NFKC", "".join(" " if c in _QUOTE_MARKS else c for c in text))
    t = re.sub(r"(?<=\d)\.\s+(?=\d)", ".", t)                       # '2026. 10. 17.' 과 '2026.10.17' 은 같은 날짜다
    t = re.sub(r"(?<=[%트])\s+(?=포인트)", "", t)
    words = [w.lstrip("([{<·,").rstrip(".,;:!?)]}>·") for w in t.split()]
    out = []
    for i, w in enumerate(words):
        if re.search(r"\d", w):
            j = i + 1
            while j < min(len(words), i + 4) and _ENDS_IN_NUMBER.search(words[j - 1]):
                j += 1
            out.append(" ".join(words[i:j]))
    return out


def _number_tokens(text: str) -> list[str]:
    """숫자가 든 어절, 수로 끝난 어절의 다음 어절, 숫자 옆에 홀로 선 부호('~', '+')를 적힌 글자 그대로. '5% 포인트'와 '5%포인트'도 다르다.
    떨어진 묶음 앞에는 ""를 넣어 '2025년 말 … 3월 2일'과 '2025년 3월 2일'을 가르고, 끝에는 문단의 계산·범위 부호를 붙인다."""
    words, keep = text.split(), set()
    for i, w in enumerate(words):
        if any(c.isnumeric() for c in w):
            keep.add(i)
            if i + 1 < len(words) and (_ENDS_IN_NUMBER.search(w) or not re.search(r"\w", words[i + 1])):
                keep.add(i + 1)
            if i and not re.search(r"\w", words[i - 1]):
                keep.add(i - 1)
    out = [w for i in sorted(keep) for w in ([words[i]] if i - 1 in keep else ["", words[i]])]
    return out and out + _SIGN.findall(text)


def _phrases(word: re.Pattern, text: str) -> list[str]:
    """그 낱말이 든 어절과 다음 어절('동의를 받았다', '부인할 예정이다'). 문장이 끝나는 어절이면 그 어절만."""
    words = text.split()
    return [w if i + 1 == len(words) or w[-1] in ".?!" else f"{w} {words[i + 1]}" for i, w in enumerate(words) if word.search(w)]


def _reporting_changed(before: str, after: str) -> bool:
    """취재 표현이 새로 생기거나 순서가 바뀌었는지, 단정이 아닌 취재 표현('취재 중이다')이 빠졌는지."""
    a, i = _phrases(_REPORTING, after), 0
    for p in _phrases(_REPORTING, before):
        if i < len(a) and a[i] == p:
            i += 1
        elif not _ASSERTED.fullmatch(p):
            return True
    return i < len(a)


def _quoted(text: str) -> list[str]:
    """따옴표 구간들. 짝 없는 부호가 하나라도 있으면 어디가 인용인지 모르므로 첫 부호부터 마지막 부호까지 전부."""
    marks = [i for i, c in enumerate(text) if c in _QUOTE_MARKS]
    parts, pos = [], 0
    for a, z in sorted([(a, z) for a, z, _ in quote_regions(text)] + [m.span() for m in _ASCII_SINGLE.finditer(text)]):
        if z <= pos:
            continue
        if a < pos or not _QUOTE_MARKS.isdisjoint(text[pos:a]):
            return [text[marks[0]:marks[-1] + 1]]
        parts.append(text[a:z])
        pos = z
    return parts if _QUOTE_MARKS.isdisjoint(text[pos:]) else [text[marks[0]:marks[-1] + 1]]


def drops_source_sentence(before: str, after: str) -> bool:
    """제보자·취재원을 알아볼 단서가 든 문장만 통째로 지운 수정인지. 이때 함께 사라지는 숫자는 그 제보자의 나이대뿐이어야 하고, 따옴표나 입장 표현이 있으면 아니다."""
    def other_numbers(x: str) -> bool:
        m = _SOURCE_IS.match(x)
        return any(c.isnumeric() for c in (_AGE.sub("", m[0]) + x[m.end():] if m else x))

    had, left = ([x for x in _SENTENCE_GAP.split(unicodedata.normalize("NFC", s)) if x] for s in (before, after))
    rest = iter(had)
    if len(left) >= len(had) or not all(x in rest for x in left):
        return False
    return all(_SOURCE.search(x) and _QUOTE_MARKS.isdisjoint(x) and not _STANCE.search(x) and not other_numbers(x)
               for x in (Counter(had) - Counter(left)))


def literal_changes(before: str, after: str, without_dropped: str | None = None) -> list[str]:
    """문단의 수정 전후에서 글자 그대로가 아닌 것의 코드: NUMBER_CHANGED, QUOTE_CHANGED, STANCE_CHANGED(취재 표현이 달라진 경우 포함).

    제보자 문장을 지운 수정은 그 문장의 나이대가 사라지는 것이 정상이라 숫자만 지운 뒤의 문단(``without_dropped``)과 견준다."""
    if without_dropped is None:
        without_dropped = after if drops_source_sentence(before, after) else before
    b, a, n = (unicodedata.normalize("NFC", s) for s in (before, after, without_dropped))
    out = []
    if _number_words(n) != _number_words(a) or _number_tokens(n) != _number_tokens(a) or _BOUND.findall(n) != _BOUND.findall(a):
        out.append("NUMBER_CHANGED")
    if _quoted(b) != _quoted(a):
        out.append("QUOTE_CHANGED")
    if _phrases(_STANCE, b) != _phrases(_STANCE, a) or _reporting_changed(b, a):
        out.append("STANCE_CHANGED")
    return out


# ---------------------------------------------------------------- 고유명사 후보

_SPLIT = re.compile(r"[\s,.;:!?…·()\[\]{}“”‘’\"＂〝〞«»'「」『』~\-–—/]+")
_JOSA = re.compile(r"(?:에서|에게|으로|부터|까지|조차|마저|보다|처럼|은|는|이|가|을|를|의|에|로|와|과|도|만)$")
_NAME_SUFFIX = re.compile(r"[가-힣]{1,5}(?:씨|군|양|그룹|공사|공단|위원회|협회|은행|증권|전자|제약|건설|병원)")
_HAS_UPPER = re.compile(r"[A-Z]")


def proper_noun_candidates(s: str) -> list[str]:
    out: list[str] = []
    for tok in _SPLIT.split(s or ""):
        if not tok:
            continue
        base = _JOSA.sub("", tok) or tok
        for cand in (tok, base):
            if _HAS_UPPER.search(cand) or _NAME_SUFFIX.fullmatch(cand):
                if cand not in out:
                    out.append(cand)
                break
    return out


def _quote_kept(text: str, s: int, e: int, rs: int, re_: int, replacement: str) -> bool:
    """수정 구간 [s, e)가 인용 [rs, re_)의 일부만 덮을 때, 인용 안쪽 문구가 그대로 남는지 위치까지 본다.

    - 열린 따옴표가 구간 밖이고 닫는 따옴표도 구간 밖(구간이 인용 안쪽에 완전히 들어감): 어떤 변경이든 인용 변경이다.
    - 열린 따옴표만 구간 밖: 교체문은 인용의 남은 부분(닫는 따옴표까지)으로 시작해야 한다. 앞에 붙는 글은 인용 안쪽에 들어간다.
    - 닫는 따옴표만 구간 밖: 교체문은 인용의 앞부분(여는 따옴표부터)으로 끝나야 한다. 뒤에 붙는 글은 인용 안쪽에 들어간다.
    """
    opens_outside = rs < s
    closes_outside = e < re_
    if opens_outside and closes_outside:
        return False
    if opens_outside:
        return replacement.startswith(text[s:re_])
    return replacement.endswith(text[rs:e])


# ---------------------------------------------------------------- 본체

def _article_blocks(article: Any) -> list[tuple[str, str]]:
    return [(b["block_id"], b["text"]) for b in article["blocks"]]


def check_replacement(
    quote: str,
    replacement: str,
    article: Any,
    *,
    block_id: str | None = None,
    start: int | None = None,
) -> list[Issue]:
    """quote(원문 구절)를 replacement로 바꿀 때의 검사. block_id/start를 주면 그 위치만, 없으면 quote의 모든 출현을 본다."""
    issues: list[Issue] = []
    blocks = _article_blocks(article)
    full = "\n".join(t for _, t in blocks)

    if not replacement:
        return [Issue("EMPTY_REPLACEMENT", "error", "replacement is empty")]
    if replacement == quote:
        return [Issue("NO_CHANGE", "warning", "replacement equals the original text")]

    if isinstance(block_id, str) and isinstance(start, int) and not isinstance(start, bool):
        occurrences = [(block_id, start, start + len(quote))]
    else:
        occurrences = [(bid, s, e) for bid, t in blocks for (s, e) in find_all(t, quote)]
    text_of = dict(blocks)
    occurrences = [(bid, s, e) for bid, s, e in occurrences if quote and bid in text_of and 0 <= s and text_of[bid][s:e] == quote]      # 틀린 위치는 스키마·교차검증이 알린다

    # 숫자·따옴표 안·입장 표현: 문단 전체의 수정 전후를 견준다('3' -> '5' 만 바꿔도 '3억 원' -> '5억 원' 으로 읽는다)
    known = set(re.findall(r"\d+", _nocomma(full)))
    unclear = unclear_sections(article)
    sections = {b["block_id"]: b.get("section") for b in article["blocks"]}
    found: dict[str, None] = {}
    for before, after in dict.fromkeys((text_of[bid], text_of[bid][:s] + replacement + text_of[bid][e:]) for bid, s, e in occurrences) or [(quote, replacement)]:
        for n in dict.fromkeys(re.findall(r"\d+", _nocomma(after))):
            if n not in known:
                issues.append(Issue("NEW_NUMBER", "error", f"number '{n[:40]}' does not appear in the article"))
        found.update(dict.fromkeys(literal_changes(before, after)))
    if any(sections[bid] in unclear for bid, _, _ in occurrences):
        found["QUOTE_CHANGED"] = None
    from . import edit_checks_context               # 이 모듈의 함수를 쓰므로 여기서 부른다
    found.update(dict.fromkeys(edit_checks_context.changes(quote, replacement, article, occurrences)))
    message = {"NUMBER_CHANGED": "the paragraph's numbers are not letter for letter the same after the edit",
               "QUOTE_CHANGED": "text in quotation marks is not letter for letter the same after the edit, or the quotation marks do not pair up",
               "STANCE_CHANGED": "a party's position (admitted, denied, rebutted) or a reporting step differs after the edit"}
    issues += [Issue(code, "warning", message[code]) for code in found]

    # 직접인용: 기사에 없는 새 인용과 원래 인용 안쪽의 변경은 오류. 공백까지 원문 그대로 비교한다(G-D13 의 공백 제거 대조는 수집 자료용)
    inners = [replacement[a + 1:z - 1] for a, z, kind in scan_quotes(replacement) if kind == "direct"]       # 중첩된 안쪽 인용도 본다
    issues += [Issue("NEW_QUOTE", "error", f"quoted text “{inner[:30]}” does not appear in the article") for inner in inners if inner.strip() and inner not in full]
    layout = _QuoteLayout(article["blocks"], full)
    reported: set[str] = set()
    for bid, s, e in occurrences:
        g, regions = layout.of(bid)
        s, e = s + g, e + g
        contained: set[str] = set()                  # 수정 구간 안에 통째로 들어간 인용의 안쪽 문구
        partial = changed = False                    # partial: 일부만 겹치는 인용이 있으면 교체문의 짝 없는 부호가 정당할 수 있다
        for rs, re_ in regions:
            if re_ <= s or rs >= e:
                continue
            if s <= rs and re_ <= e:
                contained.add(full[rs + 1:re_ - 1])
            else:
                partial = True
                changed = changed or not _quote_kept(full, s, e, rs, re_, replacement)
        # 수정 구간이 인용을 통째로 덮을 때, 교체문은 그 인용을 없애거나 안쪽 문구를 그대로 두어야 한다
        if contained and (any(inner not in contained for inner in inners) or (not partial and has_unpaired_direct_mark(replacement))):
            changed = True
        if changed and bid not in reported:
            reported.add(bid)
            issues.append(Issue("DIRECT_QUOTE_CHANGED", "error", f"edit changes the words of a direct quote in block '{bid}'"))

    # 부정어
    nq, nr = count_negations(quote), count_negations(replacement)
    if nq != nr:
        issues.append(Issue("NEGATION_CHANGED", "warning", f"negation count changed {nq} -> {nr}"))

    # 고유명사 후보
    for cand in proper_noun_candidates(replacement):
        if cand not in full:
            issues.append(Issue("NEW_PROPER_NOUN", "warning", f"proper-noun candidate '{cand}' does not appear in the article"))

    issues.sort(key=lambda i: 0 if i.level == "error" else 1)
    return issues


# ---------------------------------------------------------------- 흐름 검사(P3_DESIGN §3)

# 형사 절차 단계 어휘(작은 수일수록 앞 단계). 어휘 일치만 보고 의미는 판단하지 않는다. '확정' 같은 말은 법적 의미가 아니어도 걸릴 수 있어 경고 수준이다.
_STAGES: tuple[tuple[int, str, re.Pattern], ...] = (
    (1, "혐의", re.compile(r"혐의|의혹|고소|고발|내사|입건|피의자")),
    (2, "수사", re.compile(r"수사|압수수색|소환|체포|구속영장")),
    (3, "기소", re.compile(r"기소|공소|재판에\s*넘")),
    (4, "재판", re.compile(r"재판|공판|변론|1심|2심|항소|상고")),
    (5, "판결", re.compile(r"판결|선고|유죄|무죄|징역|실형|집행유예|벌금형")),
    (6, "확정", re.compile(r"확정")),
)
_STAGE_NAME = {r: n for r, n, _ in _STAGES}
# 절차가 끝났거나 이어지지 않는 표현은 '기소' 같은 단계어로 세지 않는다(수사 단계에서 종결된 것으로 본다).
_DISPOSITION = re.compile(r"불기소|무혐의|혐의\s*없음|기소\s*유예|공소권\s*없음|기소\s*중지")
_HEADLINE_SECTIONS = ("title", "subtitle")
# 제목의 단계가 본문 최대 단계보다 앞서가면 경고하는 최소 단계(기소 이상). 혐의·수사 사이의 표현 차이는 기계적으로 가르지 않는다.
_TITLE_ALERT_MIN = 3


def _stages_in(text: str) -> set[int]:
    t = _DISPOSITION.sub(" ", text or "")
    out = {r for r, _, rx in _STAGES if rx.search(t)}
    if _DISPOSITION.search(text or ""):
        out.add(2)
    return out


def _apply_edits(article: Any, edits: list[dict]) -> tuple[dict[str, str], list[Issue]]:
    """수정안을 블록별로 적용한 텍스트. 겹치거나 범위가 틀린 수정은 적용하지 않고 Issue 로 알린다."""
    texts = {b["block_id"]: b["text"] for b in article["blocks"]}
    issues: list[Issue] = []
    per: dict[str, list[tuple[int, int, str, str]]] = {}
    for k, e in enumerate(edits):
        bid, s, en, rep = e.get("block_id"), e.get("start"), e.get("end"), e.get("replacement")
        label = str(e.get("label") or f"edit[{k}]")
        if (bid not in texts or not isinstance(s, int) or not isinstance(en, int) or isinstance(s, bool) or isinstance(en, bool)
                or not isinstance(rep, str) or not 0 <= s < en <= len(texts[bid])):
            issues.append(Issue("EDIT_INVALID", "error", f"{label}: edit range or block is invalid"))
            continue
        per.setdefault(bid, []).append((s, en, rep, label))
    for bid, items in per.items():
        items.sort(key=lambda x: (x[0], x[1]))
        kept: list[tuple[int, int, str, str]] = []
        far_end, far_label = -1, ""
        for s, en, rep, label in items:
            if s < far_end:
                issues.append(Issue("EDIT_OVERLAP", "error", f"edit conflict in block '{bid}': {label} overlaps {far_label}"))
                continue
            kept.append((s, en, rep, label))
            far_end, far_label = en, label
        t = texts[bid]
        for s, en, rep, _ in sorted(kept, reverse=True):
            t = t[:s] + rep + t[en:]
        texts[bid] = t
    return texts, issues


def _group_stages(article: Any, texts: dict[str, str]) -> tuple[set[int], set[int]]:
    head: set[int] = set()
    body: set[int] = set()
    for b in article["blocks"]:
        st = _stages_in(texts[b["block_id"]])
        if b["section"] in _HEADLINE_SECTIONS:
            head |= st
        elif b["section"] == "body":
            body |= st
    return head, body


def _mismatch(head: set[int], body: set[int]) -> tuple[int, int] | None:
    hm, bm = max(head, default=0), max(body, default=0)
    return (hm, bm) if hm >= _TITLE_ALERT_MIN and hm > bm else None


def check_flow(article: Any, edits: list[dict]) -> list[Issue]:
    """수정안(edits)을 원문에 적용한 사본에서 흐름을 결정적으로 검사한다. 의미 판단은 하지 않는다.

    edits: [{block_id, start, end, replacement, label(선택)}] — start/end 는 블록 text 의 code point 반개구간.
    검사
    - EDIT_OVERLAP(오류): 같은 블록에서 수정 구간이 겹친다. 겹친 쪽은 적용하지 않는다(contracts.validate_report 의 구간 겹침 규칙과 같다).
    - EDIT_INVALID(오류): 블록이 없거나 범위가 틀렸다.
    - STAGE_MISMATCH_INTRODUCED / STAGE_MISMATCH_REMAINS(경고): 제목·부제의 절차 단계어(기소·재판·판결·확정)가 본문에 나온 가장 앞선
      단계보다 앞서간다. 원문에는 없다가 수정 때문에 생기면 INTRODUCED, 원문에도 있고 수정 뒤에도 남으면 REMAINS(수정이 해소하지 못함).
    - STAGE_WORD_ADDED(경고): 수정안이 원문 기사 어디에도 없던 절차 단계어(혐의·수사·기소·재판·판결·확정)를 새로 넣었다.
    """
    orig_texts = {b["block_id"]: b["text"] for b in article["blocks"]}
    new_texts, issues = _apply_edits(article, edits)
    if not edits:
        return issues
    head0, body0 = _group_stages(article, orig_texts)
    head1, body1 = _group_stages(article, new_texts)
    before, after = _mismatch(head0, body0), _mismatch(head1, body1)
    if after:
        code = "STAGE_MISMATCH_REMAINS" if before else "STAGE_MISMATCH_INTRODUCED"
        issues.append(Issue(code, "warning",
                            f"headline stage '{_STAGE_NAME[after[0]]}' is ahead of the body's furthest stage ({_STAGE_NAME.get(after[1], 'none')}) after the edits"))
    for r in sorted(_all_stages(article, new_texts) - _all_stages(article, orig_texts)):
        issues.append(Issue("STAGE_WORD_ADDED", "warning", f"edits introduce the procedural-stage word '{_STAGE_NAME[r]}' that the original article never uses"))
    issues.sort(key=lambda i: (0 if i.level == "error" else 1, i.code))
    return issues


def _all_stages(article: Any, texts: dict[str, str]) -> set[int]:
    out: set[int] = set()
    for b in article["blocks"]:
        out |= _stages_in(texts[b["block_id"]])
    return out
