"""수정안 검사의 다른 한 벌: 고친 자리의 앞뒤 글자를 붙여 숫자·인용·입장 표현을 견준다.

``edit_checks`` 는 문단의 수정 전후가 글자 그대로인지 보고, 여기서는 숫자의 단위·날짜 묶음, 기사 다른 곳에 있는 표현인지, 여러 문단에 걸친 인용을 본다.
놓치는 것이 서로 달라서 한쪽에서라도 걸리면 고친 기사에 넣지 않는다(UDEC-45). 고칠 때 한쪽만 느슨하게 만들지 않는다.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from typing import Any

from .edit_checks import (_CLOSER_TO_OPENERS, _DIRECT_CLOSERS, _HEADLINE_SECTIONS, _PAIRS, _QUOTE_MARKS, _SYMMETRIC, _nocomma, _quote_kept, count_negations,
                          has_unpaired_direct_mark, proper_noun_candidates, scan_quotes)

# ---------------------------------------------------------------- 인용 구간

_ASCII_SINGLE = re.compile(r"(?<![0-9A-Za-z가-힣])'[^'\n]+'(?![0-9A-Za-z])")
_ASCII_OPEN = re.compile(r"(?<![0-9A-Za-z가-힣])'(?=[^\s\d'])")               # '24년 같은 줄임표는 아니다
_ASCII_CLOSE = re.compile(r"(?<=[^\s'])'(?![0-9A-Za-z])")


def _block_regions(text: str) -> list[tuple[int, int, str]]:
    """블록 하나만 본 따옴표 구간. 앞 문단의 짝 없는 큰따옴표가 뒤 문단의 안팎을 뒤집어도 이 블록의 인용은 놓치지 않는다. ASCII '…' 도 ‘…’ 처럼 single 로 센다."""
    return scan_quotes(text) + [(m.start(), m.end(), "single") for m in _ASCII_SINGLE.finditer(text) if m[0][1:-1].strip()]


def _stray_marks(text: str) -> int:
    """따옴표 구간의 양 끝이 아닌 인용 부호의 수."""
    ends = {p for a, z, _ in _block_regions(text) for p in (a, z - 1)}
    return sum(c in _QUOTE_MARKS and i not in ends for i, c in enumerate(text))


def _marks_unclear(text: str) -> bool:
    """여닫는 모양이 같은 큰따옴표(")의 짝을 정할 수 없는지: 홀수이거나, 여는 자리 앞에 글자·숫자가 붙었거나(27"), 여닫는 자리의 빈칸이 어긋난다."""
    for c in _SYMMETRIC:
        at = [i for i, x in enumerate(text) if x == c]
        if len(at) % 2 or any(text[i - 1:i].isalnum() or text[i + 1:i + 2].isspace() for i in at[::2]) or any(text[i - 1].isspace() for i in at[1::2]):
            return True
    return False


class _QuoteLayout:
    """기사 전체에서 본 블록별 따옴표 구간. 인용 상태를 블록 경계 너머로 추적하고(블록을 줄바꿈으로 이은 전체에서 스캔, 섹션이 바뀌는 곳에서만 끊는다),
    블록 하나만 본 구간과 합친다. 한쪽에서라도 인용이면 인용으로 본다. 블록마다 한 번만 계산한다."""

    def __init__(self, blocks: list[dict], full: str):
        self._text = {b["block_id"]: b["text"] for b in blocks}
        self._offset: dict[str, int] = {}
        self._cache: dict[str, tuple[int, list[tuple[int, int, str]], bool]] = {}
        runs: list[list[dict]] = []                # 섹션이 같은 이웃 블록끼리의 묶음
        resets: set[int] = set()
        pos = 0
        for b in blocks:
            if not runs or b.get("section") != runs[-1][-1].get("section"):
                runs.append([])
                resets.add(pos)
            runs[-1].append(b)
            self._offset.setdefault(b["block_id"], pos)
            pos += len(b["text"]) + 1
        self._regions = scan_quotes(full, resets)
        paired = {p for a, z, _ in self._regions for p in (a, z - 1)}
        self._unclear: set[str] = set()            # 짝을 정할 수 없는 큰따옴표가 있는 첫 문단부터 마지막 문단까지: 그 사이는 여러 문단에 걸친 인용의 중간일 수 있다
        for run in runs:
            odd = [k for k, b in enumerate(run) if _marks_unclear(b["text"]) or any((c in _DIRECT_CLOSERS or _PAIRS.get(c, ("", ""))[1] == "direct") and self._offset[b["block_id"]] + i not in paired
                                                                                    for i, c in enumerate(b["text"]))]
            if odd:
                self._unclear |= {b["block_id"] for b in run[odd[0]:odd[-1] + 1]}
            alone = [_ASCII_SINGLE.sub("", b["text"]) for b in run]                # 작은따옴표(')를 연 문단부터 닫은 문단까지도 같다
            opened = next((k for k, t in enumerate(alone) if _ASCII_OPEN.search(t)), len(run))
            closed = max((k for k, t in enumerate(alone) if _ASCII_CLOSE.search(t)), default=-1)
            if opened < closed:
                self._unclear |= {b["block_id"] for b in run[opened:closed + 1]}

    def of(self, bid: str) -> tuple[int, list[tuple[int, int, str]], bool]:
        """(전체에서의 시작 위치, 이 블록과 겹치는 따옴표 구간(전체 기준), 인용 범위를 정할 수 없는지)."""
        if bid not in self._cache:
            t, base = self._text[bid], self._offset[bid]
            regions = {r for r in self._regions if r[0] < base + len(t) and r[1] > base}
            regions |= {(a + base, z + base, k) for a, z, k in _block_regions(t)}
            self._cache[bid] = (base, sorted(regions), bid in self._unclear)
        return self._cache[bid]


def _direct_inners(text: str) -> Counter:
    return Counter(text[a + 1:z - 1] for a, z, kind in scan_quotes(text) if kind == "direct")


# ---------------------------------------------------------------- 취재·반론 어휘

# 수정안이 당사자의 입장(인정·부인·해명)이나 취재 절차를 만들어 넣는 흔한 말. 어휘 일치만 보므로 다른 말로 지어낸 반론과 새 인명은 못 잡는다.
_REPORTING = re.compile(r"부인(?=[했하한해함]|(?![가-힣]))|(?<![가-힣])불?인정|시인(?=[했하한해함])|해명|반박|반론|일축|답변|답하지\s*않|응답하지\s*않|동의를\s*(?:받|얻)|취재진|취재\s*결과|확인됐|확인\s*결과|밝혀졌|드러났")


def _reporting_words(s: str) -> Counter:
    return Counter(re.sub(r"\s+", "", m) for m in _REPORTING.findall(unicodedata.normalize("NFC", s)))


def added_reporting_words(before: str, after: str, article_text: str, headline: bool) -> list[str]:
    """수정으로 늘어난 입장·취재 어휘. 본문은 기사 다른 곳에 있는 말이어도 누구의 어떤 입장인지 알 수 없으므로 모두 돌려준다.
    제목·부제는 기사에 있는 입장을 옮겨 적는 수정이 흔하므로, 기사에 없는 말이거나 다른 입장 어휘가 빠진 경우(인정 -> 부인)만 돌려준다."""
    b, a = _reporting_words(before), _reporting_words(after)
    added = a - b
    if not added or not headline or b - a:
        return list(added)
    have = _reporting_words(article_text)
    return [w for w in added if w not in have]


# ---------------------------------------------------------------- 숫자·단위·날짜

# 숫자의 뜻을 풀지 않고 적힌 모양을 견준다: 수정 앞뒤 문맥에서 '수+붙은 말'의 목록이 순서까지 같아야 하고, 새로 들어온 표현은 기사에 같은 모양으로 있어야 한다.
# 붙여 쓴 단위는 목록에 없어도 글자가 다르면 걸린다. 한계: 한글 수사(두 명), 아래 목록에 없는 단위를 띄어 쓴 경우, 수 앞의 말(약·최대)과 그 수가 가리키는 말의 변경은 보지 않는다.
_SPACED_UNIT = (r"%p|%|퍼센트|달러|위안|유로|파운드|페소|루블|루피|프랑|바트|리라|엔|원|동|개|명|인|건|세|살|년|월|일|주|시|분|초|배|위|곳|대|차|회|번|톤|평|헥타르|ha|가구|세대|마리|권|장|쪽|층|호|점|표|석|심|도|리터|미터|그램"
                r"|km2|cm2|m2|m3|km|kg|mg|cm|mm|m|g|L")
_NUMBER_WORD = re.compile(r"([$€£¥₩]|(?<![^\s(,~])[-−+±△▲▽▼])?(\d+)([십백천만억조]*여?)((?:[kcm]?m[23])[가-힣]*|[%‰°]?[^\W\d_]*)"
                          r"(?:(?<=[\d십백천만억조여])[ \t]{1,3}((?:[십백천만억조]+여?[ \t]?)?(?:" + _SPACED_UNIT + r")[가-힣]{0,4})(?![^\W_]))?([ \t]{0,2}(?:이상|이하|미만|초과))?")
_JOSA_END = re.compile(r"(?:이었지만|였지만|이지만|이었으나|였으나|이었으며|였으며|이었고|였고|이었던|였던|이던|이므로|이자|이었다|였다|이라고|라고|이라며|이라는|라는|입니다|이라|이다|이며|이고|이나|인데|인|에서는|에서도|에서의|에서|에게|에는|에도|에만|에|까지는|까지의|까지도|까지|부터는|부터"
                       r"|으로는|으로도|으로|로는|로도|로|보다는|보다|처럼|만큼|은|는|이|가|을|를|의|와|과|도|만|나|며|고|다)$")
_NOT_JOSA = ("도", "인", "과")                      # 숫자에 바로 붙으면 단위(10도, 3인, 2과)
_RANGE_JOSA = re.compile(r"(?:부터|에서)$")
_GAP = re.compile(r"[\s,·ᆞ∙‧・.:/~∼\-–—()]*")
_COMPOSED = re.compile(r"[십백천만억조]여? \d|[.:/~] |년 \d+월|월 \d+일|일 \d+시|시 \d+분")      # 이어져야 한 날짜·금액이 되는 이웃

NumberWord = tuple[str, str, bool]                  # (견줄 모양, 숫자, 다음 숫자와 부호·빈칸으로만 이어지는지)


def _without_josa(word: str, after_magnitude: bool) -> str:
    for _ in range(4):                              # 조사는 몇 개까지만 겹친다. 끝까지 되풀이하면 '3가가가…' 에서 길이의 제곱으로 느려진다
        if not word or (not after_magnitude and word in _NOT_JOSA):
            break
        word = _JOSA_END.sub("", word)
    return word


def number_words(s: str) -> list[NumberWord]:
    t = re.sub(r"(?<=\d)\.\s+(?=\d)", ".", _nocomma(s))                    # '2026. 10. 17' 과 '2026.10.17' 은 같은 모양으로 본다
    t = t.replace("퍼센트포인트", "%p").replace("%포인트", "%p").replace("퍼센트", "%")
    found = list(_NUMBER_WORD.finditer(t))
    out: list[NumberWord] = []
    for m, nxt in zip(found, [*found[1:], None]):
        sign, num, mag, stuck, spaced, bound = (g or "" for g in m.groups())
        word = re.sub(r"[ \t]+", "", stuck + spaced)
        key = sign + num + mag + _without_josa(word, bool(mag)) + bound.strip()
        gap = t[m.end():nxt.start()] if nxt else None
        joined = gap is not None and _GAP.fullmatch(gap) is not None and ("." not in gap or (gap == "." and key[-1].isdigit()))
        if joined and (_RANGE_JOSA.search(word) or gap.strip()[:1] in tuple("~∼-–—")):
            key += "~"
        elif joined and gap.strip()[:1] in tuple(".:/"):
            key += gap.strip()[0]
        out.append((key, num, joined))
    return out


class ArticleNumbers:
    """기사 전체의 숫자 표현. 수정이 숫자를 바꿨을 때만 한 번 계산한다."""

    def __init__(self, text: str):
        self._text = text
        self._sets: tuple[set, set, set] | None = None

    def sets(self) -> tuple[set[str], set[str], set[tuple[str, str]]]:
        if self._sets is None:
            w = number_words(self._text)
            self._sets = ({x[0] for x in w}, {x[1] for x in w}, _neighbors(w))
        return self._sets


def _neighbors(w: list[NumberWord]) -> set[tuple[str, str]]:
    return {(x[0], y[0]) for x, y in zip(w, w[1:]) if x[2]}


def numbers_changed(before: str, after: str, article: ArticleNumbers) -> bool:
    """before 를 after 로 고칠 때 숫자 표현이 달라졌는지: 기사에 없는 표현이 들어왔거나, 있던 것이 빠졌거나, 단위·날짜 묶음·순서가 달라졌다."""
    b, a = number_words(before), number_words(after)
    kb, ka = [x[0] for x in b], [x[0] for x in a]
    glued_b, glued_a = (Counter((x[0], y[0]) for x, y in zip(w, w[1:]) if x[2] and _COMPOSED.search(f"{x[0]} {y[0]}")) for w in (b, a))
    if kb == ka and glued_b == glued_a:
        return False
    if Counter(kb) - Counter(ka) or glued_b - glued_a:
        return True
    keys, digits, near = article.sets()
    near = near | _neighbors(b)
    if any(p not in near for p in glued_a - glued_b):
        return True
    added = Counter(ka) - Counter(kb)
    for i, (key, num, joined) in enumerate(a):
        links = [(x[0], y[0]) for x, y in ((a[i - 1:i + 1] if i and a[i - 1][2] else (None, None)), (a[i:i + 2] if joined else (None, None))) if x]
        if key in added and (num not in digits or key not in keys or any(p not in near for p in links)):
            return True
    rest = iter(ka)
    return not all(k in rest for k in kb)


# ---------------------------------------------------------------- 본체

_CONTEXT = 80
_SENTENCE_GAP = re.compile(r"(?<=다\.)\s+")
_PERSONAL_NUMBER = re.compile(r"\d+(?:대|세|살|년|년생|년차|학년|반|기|동|호|층|번지)")      # 나이·연도·주소처럼 신원 단서가 되는 수


def drops_sentences(quote: str, replacement: str, text: str, start: int) -> bool:
    """replacement 가 quote 에서 신원 문장처럼 온전한 문장만 지운 것인지. 이때 함께 사라진 숫자는 걸지 않는다.
    지운 문장에 당사자의 말(인용·입장 어휘), 부정어, 신원 단서가 아닌 수(금액·건수·날짜)가 있으면 아니라고 본다."""
    if (start and not re.search(r"다\.\s+$", text[max(0, start - 8):start])) or not quote.rstrip().endswith("다."):
        return False
    had, kept = _SENTENCE_GAP.split(quote.strip()), _SENTENCE_GAP.split(replacement.strip())
    rest = iter(had)
    if not kept[0] or len(kept) >= len(had) or not all(k in rest for k in kept):
        return False
    gone = " ".join((Counter(had) - Counter(kept)).elements())
    return (_QUOTE_MARKS.isdisjoint(gone) and not _reporting_words(gone) and not count_negations(gone)
            and all(_PERSONAL_NUMBER.fullmatch(key) for key, _, _ in number_words(gone)))


def _contexts(occurrences: list[tuple[str, int, int]], text_of: dict[str, str], sections: dict[str, Any], replacement: str) -> list[tuple[str, str, bool]]:
    """수정 자리마다 (앞뒤 글자를 붙인 수정 전, 수정 후, 제목·부제인지)."""
    out = []
    for bid, s, e in occurrences:
        t = text_of[bid]
        left, right = t[max(0, s - _CONTEXT):s], t[e:e + _CONTEXT]
        out.append((left + t[s:e] + right, left + replacement + right, sections.get(bid) in _HEADLINE_SECTIONS))
    return list(dict.fromkeys(out))


def _quotes_changed(replacement: str, occurrences: list[tuple[str, int, int]], article: Any, full: str) -> bool:
    regions = [(replacement[a + 1:z - 1], kind) for a, z, kind in _block_regions(replacement)]      # 중첩된 안쪽 인용도 본다
    compact = re.sub(r"\s+", "", full)
    if any(inner.strip() and (inner not in full if kind == "direct" else re.sub(r"\s+", "", inner) not in compact) for inner, kind in regions):
        return True
    layout = _QuoteLayout(article["blocks"], full)
    for bid, s, e in occurrences:
        base, spans, unclear = layout.of(bid)
        if unclear:
            return True
        s, e = s + base, e + base
        covered: list[tuple[str, str]] = []          # 수정 구간 안에 통째로 들어간 인용
        partial = False                              # 일부만 겹치는 인용이 있으면 교체문의 짝 없는 부호가 정당할 수 있다
        for rs, re_, kind in spans:
            if re_ <= s or rs >= e:
                continue
            if s <= rs and re_ <= e:
                covered.append((full[rs + 1:re_ - 1], kind))
            elif _quote_kept(full, s, e, rs, re_, replacement):
                partial = True
            else:
                return True
        # 수정 구간이 인용을 통째로 덮을 때, 교체문은 그 인용을 없애거나 안쪽 문구를 그대로 두어야 한다
        direct = {inner for inner, kind in covered if kind == "direct"}
        if direct and (any(kind == "direct" and inner not in direct for inner, kind in regions) or (not partial and has_unpaired_direct_mark(replacement))):
            return True
        if covered and any(kind == "single" and inner not in {x for x, _ in covered} for inner, kind in regions):
            return True
    return False


def changes(quote: str, replacement: str, article: Any, occurrences: list[tuple[str, int, int]]) -> list[str]:
    """quote 를 replacement 로 바꿀 때 걸리는 코드: NUMBER_CHANGED, QUOTE_CHANGED, STANCE_CHANGED."""
    text_of = {b["block_id"]: b["text"] for b in article["blocks"]}
    sections = {b["block_id"]: b.get("section") for b in article["blocks"]}
    full = "\n".join(b["text"] for b in article["blocks"])
    numbers = ArticleNumbers(full)
    dropped = bool(occurrences) and all(drops_sentences(quote, replacement, text_of[bid], s) for bid, s, _ in occurrences)
    around = _contexts(occurrences, text_of, sections, replacement) or [(quote, replacement, False)]
    out = []
    if not dropped and any(numbers_changed(before, after, numbers) for before, after, _ in around):
        out.append("NUMBER_CHANGED")
    if _direct_inners(replacement) - _direct_inners(quote) or _stray_marks(replacement) > _stray_marks(quote) or _quotes_changed(replacement, occurrences, article, full):
        out.append("QUOTE_CHANGED")
    if any(added_reporting_words(before, after, full, headline) for before, after, headline in around):
        out.append("STANCE_CHANGED")
    return out


def assembled_change(article: Any, original: dict[str, str], assembled: dict[str, str], without_dropped: dict[str, str]) -> str | None:
    """수정을 모두 합친 문단(assembled)을 원래 기사와 견준다. 걸린 코드 또는 None. without_dropped: 신원 문장을 지우는 수정만 적용한 문단(숫자는 이것과 견준다)."""
    full = "\n".join(original.values())
    numbers = ArticleNumbers(full)
    if any(numbers_changed(without_dropped[bid], t, numbers) for bid, t in assembled.items()):
        return "NUMBER_CHANGED"

    def inner_counts(texts: dict[str, str]) -> Counter:
        resets, pos, prev, parts = set(), 0, None, []
        for b in article["blocks"]:
            if prev is not None and b.get("section") != prev:
                resets.add(pos)
            prev = b.get("section")
            parts.append(texts[b["block_id"]])
            pos += len(texts[b["block_id"]]) + 1
        joined = "\n".join(parts)
        return Counter(joined[a + 1:z - 1] for a, z, kind in scan_quotes(joined, resets) if kind == "direct")

    if inner_counts({**original, **assembled}) - inner_counts(original) or any(has_unpaired_direct_mark(t) and not has_unpaired_direct_mark(original[bid]) for bid, t in assembled.items()):
        return "QUOTE_CHANGED"
    if any(count_negations(t) != count_negations(original[bid]) for bid, t in assembled.items()):
        return "NEGATION_CHANGED"
    headline = {b["block_id"]: b.get("section") in _HEADLINE_SECTIONS for b in article["blocks"]}
    if any(added_reporting_words(original[bid], t, full, headline[bid]) for bid, t in assembled.items()):
        return "STANCE_CHANGED"
    if any(c not in full for t in assembled.values() for c in proper_noun_candidates(t)):
        return "NEW_PROPER_NOUN"
    return None
