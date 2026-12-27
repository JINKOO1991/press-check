"""p4_leak_check 지명 규칙: 시·도 이름은 허용, 실제 시 이름과 시·도 단위 실존 기관명은 차단."""
import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "evals"))
import p4_leak_check as lk  # noqa: E402


def test_region_hits_blocks_real_city_and_agency():
    h = lk.region_hits("충북경찰청은 수원에 사는 A를 조사했다. 경기남부경찰청도 나섰다.")
    assert h["regions"] == ["수원"]
    assert h["real_agencies"] == ["경기남부경찰청", "충북경찰청"]


OK_ROWS = [("p#1", "관계없는 글"), ("p#2", "다른 이야기")]


def _card_files(tmp_path, rows, record, card, ref):
    for name, ddl in (("ix.sqlite", "CREATE TABLE passages(passage_id TEXT, text TEXT)"), ("mf.sqlite", "CREATE TABLE cases(case_id TEXT, record_json TEXT)")):
        c = sqlite3.connect(tmp_path / name)
        c.execute(ddl)
        if name == "ix.sqlite":
            c.executemany("INSERT INTO passages VALUES (?, ?)", rows)
        else:
            c.execute("INSERT INTO cases VALUES (?, ?)", ("c1", json.dumps(record, ensure_ascii=False)))
        c.commit()
        c.close()
    files = {"split_v1_members.json": {"g1": {"split": "dev", "passage_ids": ["p#1", "p#2"]}}, "split_v1_assignment.json": {"cases": {"c1": {"group": "g1"}}}, "p4_cards_v1.json": {"k1": card} if card else {},
             "split_v1_media_keys.json": [], "a.json": {"blocks": [{"text": "가온시 예산 집행"}]},
             "sc.json": {"cases": [{"id": "s1", "article": "a.json", "split": "dev", "provenance": {"derivation": "card_from_case", "source_group_id": "g1", **ref}}]}}
    for name, obj in files.items():
        (tmp_path / name).write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _run_check(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["x", "--scenarios", str(tmp_path / "sc.json"), "--manifest", str(tmp_path / "mf.sqlite"),
                                      "--index", str(tmp_path / "ix.sqlite"), "--local", str(tmp_path)])
    return lk.main()


@pytest.mark.parametrize("rows,record,card,missing", [
    ([], {"t": "기록"}, {"t": "카드"}, ["passage:p#1", "passage:p#2"]), (OK_ROWS[:1], {"t": "기록"}, {"t": "카드"}, ["passage:p#2"]), ([OK_ROWS[0], ("p#2", " ")], {"t": "기록"}, {"t": "카드"}, ["passage:p#2"]),
    (OK_ROWS, {}, {"t": "카드"}, ["record:c1"]), (OK_ROWS, {"t": "기록"}, None, ["card:k1"]), (OK_ROWS, {"t": "기록"}, {"t": " "}, ["card:k1"]), (OK_ROWS, {"t": "기록"}, {"t": "카드"}, [])])
def test_card_scenario_passes_only_when_every_source_was_compared(tmp_path, monkeypatch, capsys, rows, record, card, missing):
    """출처 그룹의 본문을 하나라도 조회하지 못하면 점검하지 못한 것이므로 실패로 낸다."""
    _card_files(tmp_path, rows, record, card, {"card_ref": "cards#k1"})
    assert _run_check(tmp_path, monkeypatch) == (1 if missing else 0)
    row = json.loads(capsys.readouterr().out)["rows"][0]
    assert row["missing_sources"] == missing and row["lcs_ok"] is (not missing)


@pytest.mark.parametrize("ref", [{}, {"card_ref": ""}, {"card_ref": "cards#"}, {"card_ref": "k1"}])
def test_card_scenario_without_a_card_name_is_not_checked(tmp_path, monkeypatch, capsys, ref):
    _card_files(tmp_path, OK_ROWS, {"t": "기록"}, {"t": "가온시 예산 집행"}, ref)
    assert _run_check(tmp_path, monkeypatch) == 1
    assert any(m.startswith("card:") for m in json.loads(capsys.readouterr().out)["rows"][0]["missing_sources"])


def test_region_hits_allows_province_with_fictional_city():
    h = lk.region_hits("경기 솔미경찰서는 28일 밝혔다. 충남 한내시와 강원 가온시, 청해도교육청도 함께 적었다.")
    assert h == {"regions": [], "real_agencies": []}
