import time
import unicodedata

import pytest

from press_review import edit_checks as ec


def codes(issues, level=None):
    return [i.code for i in issues if level is None or i.level == level]


TITLE = "회사 돈 빼돌린 대표, 경찰 수사"
SUGGESTED = "회사 돈 빼돌린 혐의…경찰, 대표 수사"


def test_example_replacement_is_clean(article):
    assert ec.check_replacement(TITLE, SUGGESTED, article, block_id="title", start=0) == []
    assert ec.check_replacement(TITLE, SUGGESTED, article) == []


def test_noop_and_empty(article):
    assert codes(ec.check_replacement(TITLE, TITLE, article)) == ["NO_CHANGE"]
    assert codes(ec.check_replacement(TITLE, "", article), "error") == ["EMPTY_REPLACEMENT"]


def test_new_number_is_error(article):
    issues = ec.check_replacement(TITLE, "회사 돈 3억 빼돌린 혐의…경찰, 대표 수사", article)
    assert codes(issues, "error") == ["NEW_NUMBER"]
    assert ec.has_errors(issues)


def test_only_digits_missing_from_the_article_are_errors(mk_article):
    art = mk_article([("title", "title", "A사 3억원 횡령"), ("p1", "body", "A사는 10월 5일 1,200만 원을 3억원 규모로 집행했다고 밝혔다. 회의는 10,11일 열렸다.")])
    assert codes(ec.check_replacement("3억원 규모", "3억원 규모", art)) == ["NO_CHANGE"]
    assert "NEW_NUMBER" in codes(ec.check_replacement("10월 5일", "10월 6일", art), "error")
    assert "NEW_NUMBER" in codes(ec.check_replacement("3억원 규모", "30억원 규모", art), "error")
    for quote, rep in [("10월 5일", "5일 10월"), ("1,200만 원", "1200만 원"), ("3억원 규모", "3천만 원 규모"), ("3억원 규모", "거액 규모"), ("10,11일 열렸다", "11일 열렸다")]:
        assert codes(ec.check_replacement(quote, rep, art)) == ["NUMBER_CHANGED"], rep


def test_new_direct_quote_is_error_existing_quote_ok(article):
    quote = "김씨는 본지에 “횡령한 사실이 없다”고 말했다."
    issues = ec.check_replacement(quote, "김씨는 본지에 “횡령 사실을 인정한다”고 말했다.", article)
    assert "NEW_QUOTE" in codes(issues, "error")
    same = ec.check_replacement(quote, "김씨는 본지에 “횡령한 사실이 없다”고 밝혔다.", article)
    assert codes(same, "error") == []
    # 따옴표 없이 서술로 바꾸는 것은 허용(기자 서술)
    assert codes(ec.check_replacement(quote, "김씨는 횡령 사실을 부인했다고 본지에 말했다.", article), "error") == []


def test_new_straight_and_corner_quotes(article):
    assert "NEW_QUOTE" in codes(ec.check_replacement(TITLE, '회사 돈 빼돌린 "사장", 경찰 수사', article), "error")
    assert "NEW_QUOTE" in codes(ec.check_replacement(TITLE, "회사 돈 빼돌린 「새 발언」, 경찰 수사", article), "error")
    assert "QUOTE_CHANGED" in codes(ec.check_replacement(TITLE, "회사 돈 ‘빼돌린 의혹’ 경찰 수사", article), "warning")


def test_direct_quote_internal_change_is_error(article):
    q = "횡령한 사실이 없다"
    issues = ec.check_replacement(q, "횡령한 사실이 있다", article)
    assert codes(issues, "error") == ["DIRECT_QUOTE_CHANGED"]
    # 위치를 지정해도 같다
    p2 = article["blocks"][3]["text"]
    s = p2.index(q)
    issues = ec.check_replacement(q, "횡령한 사실이 있다", article, block_id="p2", start=s)
    assert "DIRECT_QUOTE_CHANGED" in codes(issues, "error")
    # 인용 일부만 걸친 수정도 오류
    part = "사실이 없다”고"
    assert "DIRECT_QUOTE_CHANGED" in codes(ec.check_replacement(part, "사실이 있다”고", article), "error")
    # 인용 바깥만 수정하면 오류 아님
    assert codes(ec.check_replacement("고 말했다", "고 밝혔다", article), "error") == []


def test_direct_quote_must_be_kept_verbatim_when_span_covers_it(article):
    q = "본지에 “횡령한 사실이 없다”고"
    assert codes(ec.check_replacement(q, "본지에 “횡령한 사실이 없다”라고", article), "error") == []
    assert "NEW_QUOTE" in codes(ec.check_replacement(q, "본지에 “횡령 사실이 없다”고", article), "error")


def test_single_quote_change_is_warning_only(mk_article):
    art = mk_article([("title", "title", "‘새 제도’ 논란"), ("p1", "body", "‘새 제도’ 도입이 논란이다.")])
    issues = ec.check_replacement("새 제도", "신제도", art)
    assert not ec.has_errors(issues) and "QUOTE_CHANGED" in codes(issues, "warning")


def test_ascii_single_quote_change_is_warning(mk_article):
    art = mk_article([("title", "title", "시장 '돈 받았다' 시인"), ("p1", "body", "시장이 돈을 받았다고 말했다.")])
    assert "QUOTE_CHANGED" in codes(ec.check_replacement("돈 받았다", "돈 챙겼다", art), "warning")


def test_direct_quote_is_found_after_unpaired_quote_in_earlier_block(mk_article):
    art = mk_article([("title", "title", "시장 의혹"), ("p1", "body", '27" 모니터를 샀다.'), ("p2", "body", '김씨는 "돈을 줬다"고 했다.')])
    assert "DIRECT_QUOTE_CHANGED" in codes(ec.check_replacement("돈을 줬다", "돈을 건넸다", art, block_id="p2", start=5), "error")


def test_odd_straight_quotes_in_block_is_warning(mk_article):
    art = mk_article([("title", "title", "시장 의혹"), ("p1", "body", '27" 모니터를 샀다. 김씨는 "돈을 줬다"고 했다.')])
    assert "QUOTE_CHANGED" in codes(ec.check_replacement("돈을 줬다", "돈을 건넸다", art), "warning")


@pytest.mark.parametrize("quote,rep", [
    ("시장이 예산을 횡령했다.", "시장이 예산을 쓴 의혹을 받는다. 시장은 부인했다."),
    ("시장이 예산을 횡령했다.", "시장이 예산을 쓴 의혹에 해명했다."),              # 기사에 있는 말이어도 누구의 어떤 입장인지 알 수 없다
    ("시장이 예산을 횡령했다.", "시장이 예산을 횡령한 것으로 확인됐다."),
    ("혐의를 인정했다", "혐의를 부인했다"),
    ("시장 의혹", "시장, 의혹 해명"),
])
def test_position_and_reporting_words_must_stay_the_same(mk_article, quote, rep):
    art = mk_article([("title", "title", "시장 의혹"), ("p1", "body", "시장이 예산을 횡령했다. 시장은 해명을 내놨다. 국장은 혐의를 인정했다.")])
    assert codes(ec.check_replacement(quote, rep, art)) == ["STANCE_CHANGED"]


@pytest.mark.parametrize("quote,rep", [
    ("동의를 요청했다", "동의를 받았다"), ("해명을 요구했다", "해명을 들었다"), ("부인할 예정이다", "부인했다"), ("취재 중이다", "확인됐다"), ("확인할 예정이다", "확인했다"),
])
def test_position_and_reporting_phrases_include_the_next_word(mk_article, quote, rep):
    art = mk_article([("title", "title", "시장 의혹"), ("p1", "body", f"담당자는 이 일을 {quote}.")])
    assert "STANCE_CHANGED" in codes(ec.check_replacement(quote, rep, art))


@pytest.mark.parametrize("text,quote,rep", [("가" + "1" * 20000, "가", "나"), ("참가자는 3명이다.", "3명", "3" + "가" * 20000)])
def test_long_digit_run_is_checked_quickly(mk_article, text, quote, rep):
    art = mk_article([("title", "title", "제목"), ("p1", "body", text)])
    t = time.monotonic()
    ec.check_replacement(quote, rep, art, block_id="p1", start=text.index(quote))
    assert time.monotonic() - t < 5


def test_negation_is_counted_in_decomposed_hangul():
    assert ec.count_negations(unicodedata.normalize("NFD", "횡령하지 않았다")) == 1


def test_negation_count_change_is_warning(article):
    s = "혐의와 관련된 금액이나 구체적인 범행 경위는 아직 확인되지 않았다."
    issues = ec.check_replacement(s, "혐의와 관련된 금액이나 구체적인 범행 경위는 확인되었다.", article)
    assert "NEGATION_CHANGED" in codes(issues, "warning") and not ec.has_errors(issues)
    assert "NEGATION_CHANGED" not in codes(ec.check_replacement(s, "혐의와 관련된 금액이나 구체적인 범행 경위는 아직 알려지지 않았다.", article))


def test_negation_counter_ignores_bu_mu_prefix_and_counts_forms():
    c = ec.count_negations
    assert c("불가능하고 무관하다") == 0
    assert c("하지 않았다") == 1 and c("사실이 없다") == 1 and c("그는 아니다") == 1
    assert c("안 간다") == 1 and c("안전하다") == 0 and c("못 갔다") == 1
    assert c("않았고 없고 아니다") == 3


def test_new_proper_noun_candidate_is_warning(article):
    issues = ec.check_replacement(TITLE, "회사 돈 빼돌린 혐의…경찰, 박씨 수사", article)
    assert any(i.code == "NEW_PROPER_NOUN" and "박씨" in i.message for i in issues)
    assert not ec.has_errors(issues)
    issues = ec.check_replacement(TITLE, "회사 돈 빼돌린 혐의…경찰, B사 대표 수사", article)
    assert any(i.code == "NEW_PROPER_NOUN" and "B사" in i.message for i in issues)
    # 원문에 있는 이름은 조사가 붙어도 통과
    assert not any(i.code == "NEW_PROPER_NOUN" for i in ec.check_replacement("경찰은 A사 대표 김씨의 횡령 혐의를", "경찰은 A사 대표 김씨가 받는 횡령 혐의를", article))


def test_errors_sorted_first(article):
    issues = ec.check_replacement(TITLE, "회사 돈 7억 빼돌린 박씨 수사", article)
    levels = [i.level for i in issues]
    assert levels == sorted(levels, key=lambda l: 0 if l == "error" else 1)
    assert levels[0] == "error"


def test_quote_regions_pairs_and_unclosed():
    assert ec.quote_regions("가 “나” 다 「라」 ‘마’ \"바\"") == [(2, 5, "direct"), (8, 11, "direct"), (12, 15, "single"), (16, 19, "direct")]
    assert ec.quote_regions("그는 “끝나지 않은 말") == []
    assert ec.quote_regions("“바깥 ‘안’ 바깥”") == [(0, 11, "direct")]


# ---------------------------------------------------------------- 인용 범위를 정할 수 없는 문단, 작은따옴표로 바꾼 인용

def test_middle_paragraph_of_long_quote_is_flagged_after_stray_mark(mk_article):
    art = mk_article([("title", "title", "시장 의혹"), ("p1", "body", '27" 모니터를 샀다.'), ("p2", "body", '시장은 "사업이 무산됐다.'), ("p3", "body", "예산을 돌려줬다."),
                      ("p4", "body", '추가 조치는 검토 중이다"고 말했다.'), ("p5", "body", "시는 예산을 돌려줬다.")])
    assert "QUOTE_CHANGED" in codes(ec.check_replacement("돌려줬다", "다 썼다", art, block_id="p3", start=4))
    assert "QUOTE_CHANGED" in codes(ec.check_replacement("돌려줬다", "반납했다", art, block_id="p5", start=7))      # 어느 문단이 인용 안인지 모르므로 그 섹션 전체가 보류다
    assert ec.check_replacement("시장 의혹", "시장 논란", art, block_id="title", start=0) == []


def test_paragraph_with_opening_quote_left_open_is_flagged(mk_article):
    art = mk_article([("title", "title", "시장 의혹"), ("p1", "body", "“사업이 무산됐다."), ("p2", "body", "“예산을 돌려줬다."), ("p3", "body", "“검토 중이다”고 시장은 말했다.")])
    assert "QUOTE_CHANGED" in codes(ec.check_replacement("돌려줬다", "다 썼다", art, block_id="p2", start=5))


@pytest.mark.parametrize("quote", ["'돈 받았다'", "“돈 받았다”", "‘돈 받았다’"])
def test_whole_quote_replaced_by_other_single_quoted_words(mk_article, quote):
    art = mk_article([("title", "title", "시장 발언"), ("p1", "body", f"시장은 {quote}고 말했다. 돈 챙겼다는 의혹도 있다.")])
    assert "QUOTE_CHANGED" in codes(ec.check_replacement(quote, "'돈 챙겼다'", art), "warning")      # 기사 다른 곳에 있는 말이어도
    assert "QUOTE_CHANGED" in codes(ec.check_replacement(quote, "'돈 돌렸다'", art), "warning")
    assert ec.check_replacement(quote + "고 말했다", quote + "고 밝혔다", art) == []


# ---------------------------------------------------------------- 숫자는 글자 그대로

def _p1(mk_article, *paragraphs):
    return mk_article([("title", "title", "시 소식"), *((f"p{i}", "body", t) for i, t in enumerate(paragraphs, 1))])


@pytest.mark.parametrize("text,quote,rep", [
    ("회의는 2026.10.17과 2026.11.18에 열렸다.", "2026.10.17과 2026.11.18", "2026.10.18과 2026.11.17"),
    ("회의는 10월 17일과 11월 18일에 열렸다.", "10월 17일과 11월 18일", "10월 18일과 11월 17일"),
    ("회의는 10월 17일과 19일, 11월 16일과 20일 열렸다.", "10월 17일과 19일, 11월 16일과 20일", "10월 17일과 20일, 11월 16일과 19일"),
    ("계약일은 2026.10.17이다. 잔금일은 2025.10.18이다. 납품일도 정해졌다.", "납품일도 정해졌다.", "납품일은 2026.10.18이다."),
    ("회의는 10월 10,11일 열렸다.", "10월 10,11일", "10월 11일"),
    ("남성 10명, 여성 10명이 참석했다.", "남성 10명, 여성 10명", "남성 10명"),
    ("피해액은 1억 원으로 추산됐다.", "1억 원으로", "1억 달러로"),
    ("피해액은 3 억 원으로 추산됐다.", "원으로", "달러로"),
    ("피해액은 1억여 원으로 추산됐다.", "1억여 원으로", "1억여 달러로"),
    ("피해액은 5억 원가량이라고 밝혔다.", "원", "달러"),
    ("시는 10. 7. 3억 원을 지급했다.", "억", "만"),
    ("벌금은 5억 원 이상이다.", "이상", "이하"),
    ("지지율은 5% 올랐다.", "5%", "5%포인트"),
    ("지지율은 5% 포인트 올랐다.", "5% 포인트", "5%"),
    ("지지율은 5퍼센트 올랐다.", "5퍼센트", "5%"),                      # 뜻이 같아도 글자가 다르면 자동으로 넣지 않는다
    ("성장률은 -3%였다.", "-3%", "3%"),
    ("수수료는 1.5%다. 기준 금리도 5번 올랐다.", "1.5%다", "5%다"),
    ("공사는 3개월 걸렸다.", "3개월", "3개"),
    ("그는 전용면적 84㎡ 아파트를 샀다.", "84㎡", "84평"),
    ("배는 5노트로 달렸다.", "5노트", "5킬로"),
    ("공사는 3~5월 이어진다.", "3~5월", "3월"),
    ("인원은 5명에서 3명으로 줄었다.", "5명에서 3명으로 줄었다", "5명으로 3명에서 늘었다"),
    ("A사는 3억 원, B사는 5억 원을 냈다.", "3억 원, B사는 5억 원", "5억 원, B사는 3억 원"),
    ("행사는 10월 3일 ~ 5일 열린다.", "3일 ~ 5일", "3일, 5일"),
    ("회사는 10억 원 ~ 20억 원을 투입한다.", "원 ~ 20억", "원 + 20억"),
    ("지지율은 5% 포인트 올랐다.", "5% 포인트", "5%포인트"),
    ("회의는 2026. 10. 17. 열렸다.", "2026. 10. 17.", "2026.10.17."),
    ("그는 84㎡ 아파트를 샀다.", "84㎡", "84m2"),
    ("안건은 다음과 같다. 1. 5% 인상안 검토", "1. 5%", "1.5%"),
    ("시는 2025년 사업을 마쳤다. 전년도 3월 착공했다.", "2025년 사업을 마쳤다. 전년도 3월", "2025년 3월"),
    ("수익은 매출 5억 원 - 비용 3억 원이다.", "-", "+"),
])
def test_numbers_in_the_paragraph_must_stay_letter_for_letter(mk_article, text, quote, rep):
    assert "NUMBER_CHANGED" in codes(ec.check_replacement(quote, rep, _p1(mk_article, text)))


@pytest.mark.parametrize("text,quote,rep", [
    ("이사장이 4억2000만원을 빼돌렸다.", "4억2000만원을 빼돌렸다", "4억2000만원을 부적정하게 집행한 의혹을 받는다"),
    ("지지율은 5% 올랐다.", "올랐다", "오른 것으로 전해졌다"),
    ("시장은 3억 원을 챙겼다.", "챙겼다", "챙긴 의혹을 받는다"),
    ("이사장이 돈을 빼돌린 것으로 드러났다. 검찰은 수사 중이다.", "빼돌린 것으로 드러났다", "빼돌렸다는 의혹이 나왔다"),
    ("그는 “서류가 미흡했다”고 말했다. 하지만 돈은 사라졌다.", "돈은 사라졌다", "돈의 행방은 파악되지 않은 상태다"),
    ("그는 “미흡했다”고 말했다. 이사장은 돈을 빼돌렸다. 공단은 “조사 중”이라고 했다.", "돈을 빼돌렸다", "돈을 빼돌린 의혹을 받는다"),
    ("그는 '미흡했다'고 말했다. 이사장은 돈을 빼돌렸다. 공단은 “조사 중”이라고 했다.", "돈을 빼돌렸다", "돈을 빼돌린 의혹을 받는다"),
])
def test_softening_around_unchanged_numbers_and_quotes_is_clean(mk_article, text, quote, rep):
    assert codes(ec.check_replacement(quote, rep, _p1(mk_article, text))) in ([], ["NEGATION_CHANGED"])


@pytest.mark.parametrize("paragraphs,quote,rep", [
    (['27" 모니터를 샀다.', '시장은 "사업이 무산됐다.', "예산을 돌려줬다.", '추가 조치는 검토 중이다."라고 말했다. 24" 모니터도 반납했다.'], "돌려줬다", "다 썼다"),
    (['27" 모니터와 24" 모니터를 샀다. 이사장은 돈을 빼돌렸다.'], "빼돌렸다", "챙겼다"),
    (["시장은'돈 받았다'고 말했다."], "시장은'돈 받았다'", "시장은'돈 챙겼다'"),
    (["시장은 “돈 받았다”고 말했다."], "“돈 받았다”", "'돈 챙겼다 '"),
    (["시장은 “돈 받았다”고 말했다."], "“돈 받았다”고", "돈을 받았다고"),
    (["시장은 “돈 받았다”고 말했다."], "“돈 받았다”", "‘돈 받았다’"),
    (["’24년 예산이다. 시장은 ‘돈 받았다’고 말했다. 그는 떠났다."], "예산이다", "결산이다"),
    (["시장은 ‘사업이 무산됐다.", "예산을 돌려줬다.", "추가 조치는 검토 중이다’라고 말했다."], "돌려줬다", "다 썼다"),
    (["시장은 '사업이 무산됐다.", "예산을 돌려줬다.", "추가 조치는 검토 중이다'라고 말했다."], "돌려줬다", "다 썼다"),
    (["시장은 ‘조사를 시작했다. 제보자는 40대 여성이다. 협조에 감사한다’고 말했다."], "시작했다. 제보자는 40대 여성이다.", "시작했다."),
])
def test_quoted_text_must_stay_letter_for_letter(mk_article, paragraphs, quote, rep):
    assert "QUOTE_CHANGED" in codes(ec.check_replacement(quote, rep, _p1(mk_article, *paragraphs)))


SOURCE = "감사는 제보로 시작됐다. 제보자는 시설팀 40대 여성으로, 지난해 사무국장을 지냈다."


@pytest.mark.parametrize("text,rep", [(SOURCE, "감사는 제보로 시작됐다."), ("시는 조사에 나섰다. 40대 제보자는 시청에서 일했다. 결과는 곧 나온다.", "시는 조사에 나섰다. 결과는 곧 나온다."),
                                      ("감사는 제보로 시작됐다. 제보자 A씨는 회계를 맡은 40대 초반 여성으로 알려졌다.", "감사는 제보로 시작됐다."), ("감사는 제보로 시작됐다. 제보자는 50대다.", "감사는 제보로 시작됐다.")])
def test_dropping_a_source_identity_sentence_drops_its_age(mk_article, text, rep):
    assert ec.check_replacement(text, rep, _p1(mk_article, text)) == []


@pytest.mark.parametrize("gone,code", [
    ("차량 3대가 파손됐다.", "NUMBER_CHANGED"),
    ("법원은 징역 3년을 선고했다.", "NUMBER_CHANGED"),
    ("30대 피의자는 무죄를 주장했다.", "NUMBER_CHANGED"),
    ("시장은 의혹을 반박했다.", "STANCE_CHANGED"),
    ("시장은 “줬다”고 했다.", "QUOTE_CHANGED"),
    ("제보자는 차량 30대를 몰았다.", "NUMBER_CHANGED"),
    ("제보자는 3억 원을 받았다.", "NUMBER_CHANGED"),
    ("제보자는 40대 남성으로, 혐의를 부인했다.", "NUMBER_CHANGED"),
    (unicodedata.normalize("NFD", "제보자는 40대 남성으로, 혐의를 부인했다."), "NUMBER_CHANGED"),
    ("제보자는 ①번 출입구로 들어왔다.", "NUMBER_CHANGED"),
    ("40대 남성이 제보자를 폭행했다.", "NUMBER_CHANGED"),                      # 제보자의 나이가 아니다
    (unicodedata.normalize("NFD", "40대 남성이 제보자를 폭행했다."), "NUMBER_CHANGED"),
    ("제보자는 피의자를 40대 남성으로 추정했다.", "NUMBER_CHANGED"),
    ("제보자는 피의자가 키 큰 40대 남성으로 추정된다고 했다.", "NUMBER_CHANGED"),
    ("제보자는 취재 중 만난 40대 여성이다.", "STANCE_CHANGED"),
])
def test_dropping_any_other_sentence_with_a_number_quote_or_position_is_held(mk_article, gone, code):
    text = "시는 조사에 나섰다. " + gone
    assert code in codes(ec.check_replacement(text, "시는 조사에 나섰다.", _p1(mk_article, text)))


def test_date_is_not_assembled_from_parts_that_stood_apart(mk_article):
    paragraphs = ["도서관은 2025년 3월 1일 개관했다.", "시는 2025년 말 공사를 마쳤다. 전년도 3월 2일 착공했다."]
    assert "NUMBER_CHANGED" in codes(ec.check_replacement("2025년 말 공사를 마쳤다. 전년도 3월 2일", "2025년 3월 2일", _p1(mk_article, *paragraphs)))


@pytest.mark.parametrize("text,rep", [
    ("업체가 폐수를 버렸다는 제보를 취재 중이다.", "업체가 폐수를 버렸다."),
    ("횡령 의혹은 확인 중이다. 배임 사실은 확인됐다.", "횡령 의혹은 확인됐다. 배임 사실은 확인 중이다."),
])
def test_open_inquiry_does_not_become_a_fact(mk_article, text, rep):
    assert "STANCE_CHANGED" in codes(ec.check_replacement(text, rep, _p1(mk_article, text)))


@pytest.mark.parametrize("unit", ["1", "1 ", "1억 ", "2026. ", '"가" ', "'가 ", "‘가 ", "가다. "])
def test_long_paragraph_is_compared_quickly(unit):
    t = time.monotonic()
    assert ec.literal_changes(unit * 30000 + " 그는 떠났다", unit * 30000 + " 그는 떠난다") == []
    assert time.monotonic() - t < 3


def test_unmatched_quote_mark_and_unknown_block(mk_article):
    art = mk_article([("title", "title", "시장 의혹"), ("p1", "body", "시장이 돈을 받았다.")])
    assert "QUOTE_CHANGED" in codes(ec.check_replacement("돈을 받았다", "“돈을 받았다", art), "warning")
    assert ec.check_replacement("돈을 받았다", "돈을 챙겼다", art, block_id="p9", start=0) == []      # 틀린 위치는 submit_report 가 따로 알린다
