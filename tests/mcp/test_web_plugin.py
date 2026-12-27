"""클로드·챗GPT 홈페이지용 묶음과 제미나이용 스킬 zip(devtools/web_plugin): MCP 서버 없이 스킬 폴더만으로 같은 도구가 이어서 실행된다."""
import datetime as dt
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import synth_ledger as sl  # noqa: E402

from press_review import config, corpus_sqlite, render  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("web_plugin_build", REPO / "devtools" / "web_plugin" / "build.py")
web = importlib.util.module_from_spec(spec)
spec.loader.exec_module(web)
NOW = dt.datetime(2026, 11, 7, 9, 0, tzinfo=dt.timezone(dt.timedelta(hours=9)))
web_mark = "===== 답 ====="
ARTICLE = "제목: 가온시장, 예산 빼돌렸다\n\n가온시 감사위원회는 23일 예산 집행이 부적정했다는 감사 결과를 공개했다. 시장은 답하지 않았다."


@pytest.fixture()
def package(tmp_path, monkeypatch):
    """합성 색인으로 만든 묶음을 푼 폴더. 색인이 여러 조각으로 나뉘게 조각 크기를 줄인다."""
    data = tmp_path / "data"
    corpus_sqlite.build_index(sl.build_ledger(data / "corpus"), data / "index", now=NOW)
    index = data / "index" / (data / "index" / "CURRENT").read_text(encoding="utf-8").strip()
    raw = index.read_bytes()
    pin = {"BUNDLE_PIN_FILENAME": index.name, "BUNDLE_PIN_SIZE": len(raw), "BUNDLE_PIN_SHA256": hashlib.sha256(raw).hexdigest()}
    files = web.plugin_files()                      # 묶음 안의 config.py 도 합성 색인을 가리키게 한다
    name = "skills/press-check/scripts/engine/press_review/config.py"
    files[name] += "".join(f"{k} = {v!r}\n" for k, v in pin.items()).encode()
    monkeypatch.setattr(web, "PIN", pin)
    monkeypatch.setattr(web, "plugin_files", lambda: dict(files))
    monkeypatch.setattr(web, "PART_BYTES", len(web.lzma.compress(raw, preset=9)) // 3 + 1)
    web.build(index, tmp_path / "web.zip", tmp_path / "folder")
    with zipfile.ZipFile(tmp_path / "web.zip") as z:
        z.extractall(tmp_path / "web")
    return tmp_path / "web"


def run(package, tool, args=None, text=None):
    base = package.parent
    opts = []
    if args is not None:
        (base / "args.json").write_text(json.dumps(args, ensure_ascii=False), encoding="utf-8")
        opts += ["--args", str(base / "args.json")]
    if text is not None:
        (base / "a.txt").write_text(text, encoding="utf-8")
        opts += ["--text", str(base / "a.txt")]
    return tool_run(package, tool, *opts)


def tool_run(package, *argv):
    base = package.parent
    p = subprocess.run([sys.executable, "-I", str(package / "skills/press-check/scripts/press_check.py"), *map(str, argv)], cwd=base, capture_output=True, timeout=60,
                       env={**{k: v for k, v in os.environ.items() if not k.startswith(("PRESS_", "CLAUDE_"))}, "PRESS_CHECK_WORK_DIR": str(base / "work")})
    assert b"Traceback" not in p.stderr
    return p.returncode, p.stdout.decode("utf-8")


def submit(package, more=()):
    code, out = run(package, "prepare_article", text=ARTICLE)
    art = json.loads(out)
    title = art["blocks"][0]["text"]
    s = title.index("빼돌렸다")
    finding = {"finding_id": "F-1", "span": {"block_id": "title", "start": s, "end": s + 4, "quote": "빼돌렸다"}, "priority_stars": 3, "issue_category": "headline_certainty",
               "review_confidence": "low", "reason_short": "제목이 감사 결과보다 앞서감", "suggested_edit": {"mode": "replace", "replacement": "집행 부적정 지적"}, "evidence": []}
    code, out = run(package, "submit_report", {"article_handle": art["article_handle"], "findings": [finding, *more], "overall_status": "partial", "coverage_notes": ["시험"]})
    assert code == 0, out
    return art, re.search(r"report_id: (\S+)", out)[1]


def test_tools_continue_across_separate_runs(package):
    art, rid = submit(package)
    code, out = run(package, "search_cases", [{"query": "2021다20003", "limit": 1}, {"query": "정정보도", "limit": 1}])
    assert code == 0 and sl.J2 in out and "[2/2]" in out
    code, out = run(package, "build_revision", {"report_id": rid, "article_sha256": art["article_sha256"]})
    assert code == 0 and "집행 부적정 지적" in json.loads(out.split(web_mark)[0])["revised_blocks"][0]["text"]
    code, out = run(package, "explain_finding", {"report_id": rid, "finding_id": "F-1"})
    assert code == 0 and "빼돌렸다" in out
    if os.name == "posix":
        assert (package.parent / "work").stat().st_mode & 0o077 == 0 and (package.parent / "work" / "state.json").stat().st_mode & 0o077 == 0


def test_the_answer_to_show_is_complete_and_only_has_the_three_parts(package):
    """모델이 표를 다시 쓰면 영어로 바뀌거나 다른 절이 붙었다(2026-12-27 클로드 채팅). 보여 줄 글을 실행 파일이 완성한다."""
    quote = "시장은 답하지 않았다."
    body = ARTICLE.split("\n\n")[1]
    check = {"finding_id": "F-2", "span": {"block_id": "p1", "start": body.index(quote), "end": len(body), "quote": quote}, "priority_stars": 1, "issue_category": "reply",
             "review_confidence": "low", "reason_short": "질문한 사실을 원고로 알 수 없음", "suggested_edit": {"mode": "verify_first", "required_verification": ["질문한 날짜"]}, "evidence": []}
    art, rid = submit(package, [check])
    args = {"report_id": rid, "article_sha256": art["article_sha256"]}
    answer = run(package, "build_revision", args)[1].split(web_mark)[1].strip()
    assert answer == f"""별(★)은 실제 분쟁 발생 확률이 아니라 검토 우선순위입니다. 이 결과는 법률 자문이 아닙니다.

| 문제 표현 | 검토 필요도 | 이유 | 이렇게 고치세요 |
|---|---|---|---|
| **제목**: 빼돌렸다 | ★★★ | 제목이 감사 결과보다 앞서감 [근거 미확보] | 집행 부적정 지적 |
| **본문 1번째 문단**: {quote} | ★☆☆ | 질문한 사실을 원고로 알 수 없음 [근거 미확보] | 발행 전 확인: 질문한 날짜 |

아래 기사는 완성본이 아닙니다. 자동으로 고치지 않은 곳: 본문 1번째 문단. 표를 보고 직접 확인해 주세요.

**고친 기사**

제목: 가온시장, 예산 집행 부적정 지적

{body}

---

자동 검토라 놓친 부분이 있을 수 있습니다. 판례 근거나 자세한 이유는 물어보시면 보여 드립니다(30분 안)."""
    code, out = run(package, "build_revision", {**args, "article_sha256": "0" * 64})
    assert code == 1 and web_mark not in out


def test_the_answer_says_so_when_nothing_was_edited():
    f = {"finding_id": "F-1", "span": {"block_id": "둘째", "quote": "가" * 80}, "priority_stars": 2, "reason_short": "이유", "suggested_edit": {"mode": "none"}, "evidence": [1]}
    nothing = {"applied": [], "revised_blocks": [{"block_id": "첫째", "section": "subtitle"}, {"block_id": "둘째", "section": "subtitle"}]}
    answer = render.render_answer({"findings": [f]}, nothing)
    assert "**부제 2**: " + "가" * 59 + "…" in answer and "자동으로 고친 곳은 없습니다" in answer and "고친 기사" not in answer
    assert "찾지 못했습니다. 법적으로 안전하다는 뜻은 아닙니다" in render.render_answer({"findings": [], "overall_status": "partial"}, {"applied": []})
    assert "판단하지 못했습니다" in render.render_answer({"findings": [], "overall_status": "insufficient_information"}, {"applied": []})
    f["suggested_edit"] = {"mode": "replace", "replacement": "3건", "required_verification": ["[자동검사 NUMBER_CHANGED] the numbers", "감사 보고서", "[자동검사 QUOTE_CHANGED] text"]}
    assert "| 3건 (발행 전 확인: 감사 보고서) (자동 반영 안 함: 숫자·따옴표 확인 필요) |" in render.render_answer({"findings": [f]}, nothing)


def test_the_answer_names_every_place_the_reader_still_has_to_check():
    """Codex 검토(2026-12-27): 숨긴 지적, 함께 고치는 구절, 검토하지 못한 구간의 위치가 빠졌다."""
    def finding(i, block, stars=2, related=()):
        return {"finding_id": f"F-{i}", "span": {"block_id": block, "quote": "구절"}, "priority_stars": stars, "reason_short": "이유", "evidence": [1],
                "suggested_edit": {"mode": "replace", "replacement": "수정", "related_edits": [{"span": {"block_id": b, "quote": "구절"}, "replacement": "수정"} for b in related]}}
    blocks = [{"block_id": b, "section": s, "text": b} for b, s in [("t", "title"), ("s", "subtitle"), *((f"b{i}", "body") for i in range(1, 7))]]
    missed = "본문 6번째 문단은 검토하지 못했습니다."
    report = {"findings": [finding(1, "t", 3, ["b2"]), finding(2, "b1", 3), finding(3, "b4", 2, ["s"])], "coverage_notes": ["색인 기준일 안내", missed], "overall_status": "partial"}
    none = render.render_answer(report, {"applied": [], "revised_blocks": blocks}, top_n=2)
    assert "| **제목, 본문 2번째 문단**: 구절 |" in none and "낮은 항목 1건이 더 있습니다(본문 4번째 문단, 부제)." in none and missed in none and "색인 기준일" not in none
    some = {"applied": [{"finding_id": "F-3", "required_verification": []}], "proposals": [{"finding_id": "F-1"}], "flow_warnings": [{"code": "STAGE_WORD_ADDED"}], "revised_blocks": blocks}
    answer = render.render_answer(report, some, top_n=2)
    assert "고치지 않은 곳: 제목, 본문 2번째 문단." in answer and "표에 없지만 고친 곳: 본문 4번째 문단, 부제" in answer and "절차 단계" not in answer
    assert render.render_answer({**report, "findings": []}, some).startswith(missed + " 나머지에서는 분쟁이 될 만한 표현을")
    report["findings"][0]["suggested_edit"]["related_edits"][0] = {"span": {"block_id": "b2", "quote": "다른 구절"}, "replacement": ""}
    assert "| **제목**: 구절 / **본문 2번째 문단**: 다른 구절 | ★★★ | 이유 | 제목: 수정 / 본문 2번째 문단: (삭제) |" in render.render_answer(report, some)
    report["findings"][0]["span"]["quote"], report["findings"][0]["suggested_edit"]["related_edits"][0]["span"]["quote"] = f"예산{chr(0xFFFF)} 횡령~", "~유용"
    assert f"| **제목**: 예산{chr(0xFFFF)} 횡령\\~ / **본문 2번째 문단**: \\~유용 |" in render.render_answer(report, some)      # 구절마다 제 위치에 온전히, 짝이 옆 구절에 있는 기호도 막는다


def test_article_symbols_do_not_turn_into_formatting():
    text = "[사진]: 가온시청\n10~20명과 30~40명 <A씨> *표시 @_gaon_\n- 질문은?\n1. 첫째\n2026.5월 -3도 #1"
    shown = render._plain(text)
    assert shown == "\\[사진]: 가온시청\n10\\~20명과 30\\~40명 \\<A씨> *표시 @\\_gaon\\_\n\\- 질문은?\n1\\. 첫째\n2026.5월 -3도 #1"
    assert re.sub(r"\\(.)", r"\1", shown) == text      # 화면에 보이는 글자는 원문과 같다
    plain = "[단독] 참가자 10~20명 <사진=연합뉴스> a_b@c.kr R&D *표시"
    assert render._plain(plain) == plain                 # 서식이 되지 않는 기호에는 붙이지 않는다
    # Codex 검토(2026-12-27): 표, 겹친 대괄호, 줄 끝 역슬래시, 이메일, HTML 표기, 들여쓴 줄에서 글자가 사라지거나 바뀌었다
    lost = {"심급|판결\n---|---\n1심|유죄|항소심 무죄": "심급\\|판결\n\\---\\|---\n1심\\|유죄\\|항소심 무죄", "[사진] [현장 [자료]](합성사진)": "\\[사진] \\[현장 \\[자료]](합성사진)",
            "C:\\\r\n자료": "C:\\\\\n자료", "<2026p@e.org> R&amp;D": "\\<2026p@e.org> R\\&amp;D", "설명\n\n    @_id_": "설명\n\n@\\_id\\_"}
    assert {t: render._plain(t) for t in lost} == lost



def test_expired_manuscript_is_deleted_on_the_next_run(package):
    _, rid = submit(package)
    state = package.parent / "work" / "state.json"
    items = json.loads(state.read_text(encoding="utf-8"))
    state.write_text(json.dumps({k: [1.0, v] for k, (_, v) in items.items()}, ensure_ascii=False), encoding="utf-8")
    code, out = run(package, "explain_finding", {"report_id": rid, "finding_id": "F-1"})
    assert code == 1 and not state.exists()


@pytest.mark.skipif(os.name != "posix", reason="fcntl 잠금")
def test_half_written_state_of_a_killed_run_is_removed_on_the_next_run(package):
    submit(package)
    tmp = package.parent / "work/tmp"
    state = (tmp.parent / "state.json").read_text(encoding="utf-8")
    (tmp / "own-killed").write_text(state, encoding="utf-8")
    (tmp / "moved-input").write_text("되돌리지 못한 입력", encoding="utf-8")
    mine = tmp.parent / "input/tmp/own-draft.txt"           # 입력 폴더 안에 이름만 같은 폴더가 있어도 새 원고는 남는다
    mine.parent.mkdir(parents=True)
    mine.write_text(ARTICLE, encoding="utf-8")
    assert run(package, "corpus_status")[0] == 0
    assert [p.name for p in tmp.iterdir()] == ["moved-input"] and (tmp.parent / "state.json").exists() and mine.exists()


def _drop(n):
    return lambda parts: parts[n].unlink()


def _other_content(parts):
    parts[0].write_bytes(web.lzma.compress(b"x" * web.PIN["BUNDLE_PIN_SIZE"]))
    for p in parts[1:]:
        p.unlink()


@pytest.mark.parametrize("damage", [_drop(0), _drop(1), _drop(2), _other_content, lambda parts: [p.unlink() for p in parts],
                                    lambda parts: parts[1].write_bytes(parts[1].read_bytes()[:-1])])
def test_damaged_or_missing_case_data_stops_the_review(package, damage):
    parts = sorted((package / "skills/press-check/scripts/data").iterdir())
    assert len(parts) == 3
    damage(parts)
    code, out = run(package, "corpus_status")
    assert code == 2 and "다시 추가해" in out
    assert not [p for p in (package.parent / "work" / "data").rglob("*") if p.is_file()]


def _kept_index(package):
    code, out = run(package, "corpus_status")
    assert code == 0, out
    return next(p for p in (package.parent / "work" / "data").rglob("*.sqlite"))


def test_kept_index_with_other_content_is_unpacked_again(package):
    kept = _kept_index(package)
    good = kept.read_bytes()
    kept.write_bytes(good[:-1] + bytes([good[-1] ^ 1]))                       # 크기는 같고 내용만 다르다
    assert _kept_index(package).read_bytes() == good


@pytest.mark.parametrize("argv", [["corpus_status", "--args", "bad.json"], ["corpus_status", "--args"], ["no_such_tool"], []])
def test_old_files_of_the_tool_are_removed_even_when_the_command_is_wrong(package, argv):
    folder = Path(run(package, "input_dir")[1].strip())
    work = folder.parent
    assert work == package.parent / "work"
    (folder / "job1").mkdir()
    old, kept = [folder / "a.txt", folder / "job1" / "a.txt", work / "tmp" / "x"], [folder / "b.txt", work / "tmp" / "y", work / "state-original.txt", work / "unpack-mine"]
    for p in old + kept:
        p.write_text(ARTICLE, encoding="utf-8")
    for p in old + kept[2:]:                                                  # 두 폴더 밖의 파일은 오래됐어도 도구의 것이 아니다
        os.utime(p, (1, 1))
    (package.parent / "bad.json").write_text("{", encoding="utf-8")
    assert tool_run(package, *argv)[0] == 2
    assert not any(p.exists() for p in old) and all(p.exists() for p in kept)


def test_input_files_are_removed_after_success_but_the_users_own_file_is_kept(package):
    folder = Path(run(package, "input_dir")[1].strip())
    mine = package.parent / "my.txt"
    (folder / "job1").mkdir()
    for p in (folder / "a.txt", folder / "job1" / "a.txt", mine):
        p.write_text(ARTICLE, encoding="utf-8")
        assert tool_run(package, "prepare_article", "--text", p)[0] == 0
        assert p.exists() is (p == mine)
    assert not list((folder.parent / "tmp").iterdir())
    (folder / "b.json").write_text('{"report_id": "none", "finding_id": "F-1"}', encoding="utf-8")
    assert tool_run(package, "explain_finding", "--args", folder / "b.json")[0] == 1 and (folder / "b.json").exists()      # 실패하면 고쳐 다시 쓰도록 남긴다


def test_input_written_by_another_run_under_the_same_name_survives(tmp_path, monkeypatch):
    """겹쳐 실행된 명령이 같은 이름으로 만든 새 파일을 앞 명령이 지우거나 덮지 않는다."""
    spec = importlib.util.spec_from_file_location("web_plugin_run", REPO / "devtools" / "web_plugin" / "press_check.py")
    pc = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(REPO / "plugins" / "press-check" / "engine"))
    spec.loader.exec_module(pc)
    work = tmp_path / "w"
    config.private_mkdir(work)
    p = pc.sub_dir(work, "input") / "args.json"
    for succeed in (True, False):
        p.write_text("first", encoding="utf-8")
        ns = pc.argparse.Namespace(args=str(p), text=None)
        with pc.own_inputs(ns, work) as done:
            assert Path(ns.args).read_text(encoding="utf-8") == "first" and not p.exists()
            p.write_text("second", encoding="utf-8")
            if succeed:
                done.append(True)
        left = [q.read_text(encoding="utf-8") for q in pc.sub_dir(work, "tmp").iterdir()]
        assert p.read_text(encoding="utf-8") == "second" and left == ([] if succeed else ["first"])      # 되돌리지 못한 원고는 임시 폴더에 남긴다
    monkeypatch.setattr(pc.os, "getpid", lambda: 789)                         # 끊긴 실행이 남긴 원고를 같은 번호의 다음 실행이 덮지 않는다
    monkeypatch.setattr(pc.os, "unlink", lambda *_: None)
    for text in ("third", "fourth"):
        p.write_text(text, encoding="utf-8")
        with pc.own_inputs(pc.argparse.Namespace(args=str(p), text=None), work) as done:
            done.append(True)
    monkeypatch.undo()
    assert {q.read_text(encoding="utf-8") for q in pc.sub_dir(work, "tmp").iterdir()} == {"first", "third", "fourth"}


def test_folder_given_instead_of_a_file_stays_where_it_was(package):
    folder = Path(run(package, "input_dir")[1].strip())
    (folder / "job1").mkdir()
    (folder / "job1" / "a.txt").write_text(ARTICLE, encoding="utf-8")
    assert tool_run(package, "prepare_article", "--text", folder / "job1")[0] == 2
    assert (folder / "job1" / "a.txt").exists() and not list((folder.parent / "tmp").iterdir())


@pytest.mark.skipif(os.name != "posix", reason="fcntl 잠금")
def test_overlapping_runs_take_turns(package):
    import fcntl
    run(package, "input_dir")
    with open(package.parent / "work" / "lock", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        p = subprocess.Popen([sys.executable, "-I", str(package / "skills/press-check/scripts/press_check.py"), "no_such_tool"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             env={**os.environ, "PRESS_CHECK_WORK_DIR": str(package.parent / "work")})
        with pytest.raises(subprocess.TimeoutExpired):
            p.wait(timeout=2)
    assert p.wait(timeout=30) == 2


@pytest.mark.skipif(os.name != "posix", reason="POSIX 권한")
def test_work_folder_open_to_others_is_not_used(package):
    (package.parent / "work").mkdir()
    (package.parent / "work").chmod(0o755)                                    # umask 와 무관하게
    code, out = run(package, "prepare_article", text=ARTICLE)
    assert code == 2 and "작업 폴더" in out and not (package.parent / "work" / "state.json").exists()


def test_package_holds_only_the_skill(package):
    names = {p.relative_to(package).as_posix() for p in package.rglob("*") if p.is_file()}
    claude, codex = (json.loads((package / d / "plugin.json").read_text(encoding="utf-8")) for d in (".claude-plugin", ".codex-plugin"))
    assert claude["name"] == codex["name"] == "press-check-web" and codex["skills"] == "./skills/"
    assert claude["displayName"] == web.DISPLAY_NAME and "displayName" not in codex
    ui = codex["interface"]                         # 챗GPT 업로드 규칙(developers.openai.com/plugins/deploy/submission-errors, 2026-12-23)
    assert all(isinstance(ui[k], str) and 0 < len(ui[k]) <= n and "\n" not in ui[k] for k, n in {"displayName": 30, "shortDescription": 30, "developerName": 80}.items())
    assert 0 < len(ui["longDescription"]) <= 4000 and (package / ui["logo"]).is_file() and (package / ui["composerIcon"]).is_file()
    assert ui["category"] == "Productivity" and all(isinstance(c, str) and 0 < len(c) <= 120 for c in ui["capabilities"]) and len(ui["defaultPrompt"]) <= 3
    assert {n.split("/")[0] for n in names} == {".claude-plugin", ".codex-plugin", "LICENSE", "README.md", "assets", "skills"}
    assert not re.search("[A-Za-z]", claude["displayName"])                   # 클로드 목록은 두 문자를 섞은 이름을 막는다
    assert not [n for n in names if "ingestion" in n or "deepseek" in n or n.endswith((".mcp.json", ".pyc"))]
    guide = (package / "skills/press-check/writing.md").read_text(encoding="utf-8")
    assert "쓰기 전 점검" in guide and not [w for w in web.LEFTOVERS if w in guide]
    for doc in (package / "skills/press-check").glob("*.md"):                 # 묶음에 없는 파일을 가리키지 않는다
        assert all((doc.parent / t).is_file() for t in re.findall(r"\]\((?!https?://|#)([^)#\s]+)", doc.read_text(encoding="utf-8")))


def tree(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file() and "__pycache__" not in p.parts}


def test_folder_holds_the_same_plugin_as_the_file(package):
    folder = package.parent / "folder"
    assert tree(folder) == tree(package)
    with pytest.raises(web.BuildError):             # 이전 판 위에 덮어쓰지 않는다
        web.write_folder(tree(package), folder)


def test_committed_chat_plugin_is_built_from_the_current_code():
    """엔진이나 스킬을 고치고 plugins/press-check-web 을 다시 만들지 않으면 채팅에서는 옛 코드가 돈다."""
    folder = REPO / "plugins/press-check-web"
    data = f"skills/press-check/scripts/data/{web.PIN['BUNDLE_PIN_FILENAME']}.xz."
    files = tree(folder)
    parts = [files.pop(name) for name in sorted(files) if name.startswith(data)]
    assert files == web.plugin_files()
    assert hashlib.sha256(web.lzma.decompress(b"".join(parts))).hexdigest() == web.PIN["BUNDLE_PIN_SHA256"]
    ignored = subprocess.run(["git", "-C", str(REPO), "check-ignore", "--no-index", *(str(p) for p in (folder / data).parent.iterdir())], capture_output=True)
    assert ignored.returncode != 0                                            # .gitignore 의 data/ 규칙에 걸려 자료가 빠지지 않는다


def test_marketplace_names_tell_the_two_plugins_apart():
    entries = json.loads((REPO / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))["plugins"]
    assert [e["name"] for e in entries] == ["press-check-web", "press-check"]
    for e in entries:
        manifest = json.loads((REPO / e["source"] / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        assert {k: e[k] for k in ("name", "displayName")} == {k: manifest[k] for k in ("name", "displayName")}


def test_plugin_and_engine_carry_the_same_version():
    from press_review import __version__
    assert json.loads((REPO / "plugins/press-check/.claude-plugin/plugin.json").read_text(encoding="utf-8"))["version"] == __version__


def test_skill_text_keeps_review_steps_and_drops_mcp_names():
    src = (REPO / "plugins/press-check/skills/review/SKILL.md").read_text(encoding="utf-8")
    out = web.web_skill(src)
    assert out.startswith("---\nname: press-check\n") and "scripts/press_check.py" in out
    assert not [w for w in web.LEFTOVERS if w in out]
    heads = [ln for ln in src.split("\n") if re.match(r"## \d+\. ", ln)]
    assert heads and all(h in out for h in heads)
    numbers = re.findall(r"^## (\d+)\. ", out, re.M)
    assert numbers == [str(n) for n in range(len(numbers))]                   # 덧붙인 14·15단계가 원본 번호와 겹치지 않는다
    assert "## 15. " in out and "(writing.md)" in out and "기사로 써 줘" in out.split("---", 2)[1]      # 새 기사 쓰기(UDEC-48)
    marker = "## 도구나 판례 자료가 없을 때"
    table = "필드 계약, 위험 경로 판단표"
    for broken in (src.replace(marker, ""), src + "\n" + marker, src.replace("로도 볼 수 있다", ""), src.replace(table, marker + "\n" + table)):
        with pytest.raises(web.BuildError):
            web.web_skill(broken)


@pytest.fixture()
def skill(package):
    """같은 색인으로 만든 제미나이용 스킬 zip 을 푼 폴더. run·submit 을 그대로 쓰도록 플러그인과 같은 자리에 푼다."""
    base = package.parent
    index, = (base / "data/index").glob("*.sqlite")
    web.build(index, base / "again.zip", skill_zip=base / "skill.zip")
    with zipfile.ZipFile(base / "skill.zip") as z:
        z.extractall(base / "skill/skills/press-check")
    return base / "skill"


def test_skill_zip_runs_the_same_review_without_compressed_files(skill):
    root = skill / "skills/press-check"
    names = [p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()]
    assert "SKILL.md" in names and {Path(n).suffix for n in names} <= web.SKILL_SUFFIXES
    art, report_id = submit(skill)
    code, out = run(skill, "build_revision", {"report_id": report_id, "article_sha256": art["article_sha256"]})
    assert code == 0 and "집행 부적정 지적" in out


def test_skill_zip_finds_the_same_cases_as_the_plugin(package, skill):
    queries = [{"query": q, "limit": 5} for q in (sl.J2, "정정보도", "정정", "명예훼손 위법성")]
    code, out = run(skill, "search_cases", queries)
    assert code == 0 and sl.J2 in out and (code, out) == run(package, "search_cases", queries)


def test_skill_zip_keeps_to_the_size_limit_and_counts_only_what_it_holds(package, monkeypatch):
    """제미나이는 글이 많은 스킬을 이유 없이 거절한다. 한도에 맞춰 뺐으면 자료 안내의 건수도 담은 것만 센다."""
    base = package.parent
    index, = (base / "data/index").glob("*.sqlite")
    whole = web.build(index, base / "again.zip", skill_zip=base / "whole.zip")["skill_zip"]
    monkeypatch.setattr(web, "SKILL_MAX_BYTES", whole["text_bytes"] + web.LISTING_BYTES - 5000)
    made = web.build(index, base / "again.zip", skill_zip=base / "skill.zip")["skill_zip"]
    with zipfile.ZipFile(base / "skill.zip") as z:
        z.extractall(base / "skill/skills/press-check")
        assert sum(i.file_size for i in z.infolist()) == made["text_bytes"] <= web.SKILL_MAX_BYTES
    code, out = run(base / "skill", "corpus_status")
    status, full = json.loads(out), json.loads(run(package, "corpus_status")[1])
    held = status["by_authority_type"]
    assert code == 0 and held == made["passages"] and 0 < sum(held.values()) < sum(whole["passages"].values())
    assert status["snapshot_id"] != full["snapshot_id"]     # 담은 판례가 다른 판의 보고서를 받아들이지 않게 판본 번호도 다르다
    exact = web._meta
    monkeypatch.setattr(web, "_meta", lambda meta, *rows: {**exact(meta, *rows), "snapshot_id": meta["snapshot_id"]})      # 덜어냈는데 전체판의 번호가 남은 경우
    with pytest.raises(web.BuildError, match="원래 색인과 다릅니다"):
        web.build(index, base / "again.zip", skill_zip=base / "wrong.zip")


def test_skill_zip_does_not_answer_with_a_changed_list(package, skill):
    """목록의 열 차례나 공통값만 바뀌어도 날짜와 검수 상태가 틀린 판례가 된다. 목록이 없을 때 같은 작업 폴더에 남은 채팅용 색인으로 답하지도 않는다."""
    assert run(package, "corpus_status")[0] == run(skill, "corpus_status")[0] == 0        # 두 묶음의 색인이 모두 남아 있다
    path = skill / "skills/press-check/scripts/data/cases.txt"
    listing = json.loads(path.read_text(encoding="utf-8"))
    names = {"decision_date": "reference_date", "reference_date": "decision_date"}
    for changed in ({"columns": [names.get(c, c) for c in listing["columns"]]}, {"same": {**listing["same"], "institution": "x"}}, {"index_sha256": "0" * 64}, None):
        path.unlink() if changed is None else path.write_text(json.dumps({**listing, **changed}), encoding="utf-8")
        code, out = run(skill, "corpus_status")
        assert code == 2 and "손상" in out


def test_skill_zip_makes_a_new_index_for_another_edition(skill):
    assert run(skill, "corpus_status")[0] == 0              # 이전 판의 색인이 남아 있다
    root = skill / "skills/press-check/scripts"
    listing_file, cases, program = root / "data/cases.txt", root / "data/cases-01.txt", root / "press_check.py"
    before, raw = listing_file.read_bytes(), json.dumps(json.loads(cases.read_text(encoding="utf-8"))[1:], ensure_ascii=False).encode()
    listing = json.loads(before)
    after = json.dumps({**listing, "files": {**listing["files"], "cases-01.txt": hashlib.sha256(raw).hexdigest()}}).encode()
    cases.write_bytes(raw)
    listing_file.write_bytes(after)
    program.write_text(web._once(program.read_text(encoding="utf-8"), hashlib.sha256(before).hexdigest(), hashlib.sha256(after).hexdigest()), encoding="utf-8")
    assert run(skill, "corpus_status")[0] == 0 and len(list((skill.parent / "work").glob("data/*-text/*.sqlite"))) == 2


def test_skill_zip_documents_point_to_files_it_holds(skill):
    root = skill / "skills/press-check"
    named = {n for doc in root.glob("*.md") for n in re.findall(r"(?:scripts/[\w./-]+|\b[\w.-]+)\.(?:md|txt|py|json)\b", doc.read_text(encoding="utf-8")) if n.startswith("scripts/") or n.endswith(".md")}
    assert "scripts/engine/press_review/schemas/review.schema.txt" in named
    assert not [n for n in named if not (root / n).is_file()]


def _row(rid, kind="judgment", number=None, day=None):
    return {"rid": rid, "passage_id": f"p{rid}", "source_id": f"s{rid}", "authority_type": kind, "case_number": number, "decision_date": day, "reference_date": day, "institution": "",
            "chunk_kind": "k", "source_family": "f", "verification_status": "v", "text": "보도", "tags": ""}


def test_election_results_stay_within_their_share(package, monkeypatch):
    """심의결과의 사건번호는 1, 10 같은 숫자라 스킬 문서의 숫자와 우연히 맞는다. 그 길로 판결의 몫을 쓰지 않는다."""
    monkeypatch.setattr(web, "ALSO", ())
    index, = (package.parent / "data/index").glob("*.sqlite")
    rows = [_row(i, "iendc_review", str(i), "2020-01-01") for i in range(1, 21)] + [_row(i, "judgment", f"2020다{i}", "2020-01-01") for i in range(21, 41)]
    chosen = web.choose_rows(rows, index, " ".join(map(str, range(1, 21))), 2000, lambda p: 100)
    assert len(chosen) == 20 and sum(p["authority_type"] == "iendc_review" for p in chosen) == 2000 * web.ELECTION_SHARE // 100
    assert web.choose_rows(rows, index, "", 4000, lambda p: 100) == rows        # 모두 들어가면 몫을 나누지 않는다


def test_counts_of_chosen_cases_leave_out_missing_numbers_and_dates():
    total = [_row(1, number="2020다1", day="2020-01-01"), _row(2, "iendc_review"), _row(3, "iendc_review")]
    meta = {"snapshot_id": "idx-0", "bundle_cases_method": "x", "stats_json": json.dumps({"cases_by_authority_type": {"judgment": 1}, "sources": {"f": {}}})}
    made = web._meta(meta, total[1:], total)
    assert (made["earliest_decision_date"], made["latest_decision_date"], json.loads(made["stats_json"])["cases_by_authority_type"]) == ("", "", {})
    with pytest.raises(web.BuildError, match="사건 수"):
        web._meta({**meta, "stats_json": json.dumps({"cases_by_authority_type": {"judgment": 1, "iendc_review": 1}, "sources": {}})}, total[1:], total)


def test_skill_zip_text_files_keep_to_the_file_size(package, monkeypatch):
    index, = (package.parent / "data/index").glob("*.sqlite")
    db = web.sqlite3.connect(index)
    whole = web.text_data(db, index)["cases-01.txt"]
    for limit, files in ((len(whole), 1), (len(whole) - 1, 2)):
        monkeypatch.setattr(web, "SKILL_FILE_BYTES", limit)
        assert len(web.text_data(db, index)) == files + 1
    monkeypatch.setattr(web, "SKILL_FILE_BYTES", 100)
    with pytest.raises(web.BuildError, match="크기 기준"):
        web.text_data(db, index)
    monkeypatch.setattr(web, "ALSO", ())
    with pytest.raises(web.BuildError, match="담을 판례가 없습니다"):
        web.text_data(db, index, room=web.LISTING_BYTES + 10)
    one = [{**web.all_rows(db)[0], "text": "보도 " * 5000}]        # 한 건뿐이면 본문까지 목록에 적힌다
    monkeypatch.setattr(web, "all_rows", lambda db: one)
    monkeypatch.setattr(web, "SKILL_FILE_BYTES", 30_000)
    with pytest.raises(web.BuildError, match="크기 기준"):
        web.text_data(db, index)
    db.close()


def test_skill_zip_checks_its_text_files_and_its_kept_index(skill):
    assert run(skill, "corpus_status")[0] == 0
    kept, = (skill.parent / "work").glob("data/*-text/*.sqlite")
    good = kept.read_bytes()
    kept.write_bytes(good[:-1])
    assert run(skill, "corpus_status")[0] == 0 and kept.read_bytes() == good
    kept.unlink()
    cases = skill / "skills/press-check/scripts/data/cases-01.txt"
    cases.write_bytes(cases.read_bytes().replace(b'","', b'x","', 1))
    code, out = run(skill, "corpus_status")
    assert code == 2 and "손상" in out and not kept.exists()


def test_skill_zip_is_not_made_when_the_text_differs_from_the_index(package, monkeypatch):
    base = package.parent
    index, = (base / "data/index").glob("*.sqlite")
    whole = web.text_data

    def one_case_number_missing(db, *rest):
        db.execute("DELETE FROM case_numbers WHERE norm=(SELECT min(norm) FROM case_numbers)")
        files = whole(db, *rest)
        db.rollback()
        return files
    monkeypatch.setattr(web, "text_data", one_case_number_missing)
    with pytest.raises(web.BuildError, match="원래 색인과 다릅니다"):
        web.build(index, base / "again.zip", skill_zip=base / "skill.zip")
    assert not (base / "skill.zip").exists()


def test_skill_zip_refuses_a_binary_file_and_a_file_that_is_already_in_use(package, monkeypatch):
    base = package.parent
    index, = (base / "data/index").glob("*.sqlite")
    before = index.read_bytes()
    for out, skill_zip in ((base / "a.zip", base / "a.zip"), (base / "a.zip", index), (index, None)):
        with pytest.raises(web.BuildError, match="겹칩니다"):
            web.build(index, out, skill_zip=skill_zip)
    with pytest.raises(web.BuildError, match="플러그인 폴더 안"):
        web.build(index, base / "a.zip", base / "new", base / "new/skill.zip")
    assert index.read_bytes() == before and not (base / "a.zip").exists()
    whole = web.text_data
    monkeypatch.setattr(web, "text_data", lambda *a: {**whole(*a), "x.txt": b"\0\x05"})
    with pytest.raises(web.BuildError, match="받지 않는 형식"):
        web.build(index, base / "a.zip", skill_zip=base / "skill.zip")
    assert not (base / "skill.zip").exists()


def test_index_comparison_sees_wrong_counts_and_added_aliases(package):
    """배포용 번들과 같은 방식으로 센 색인 정보에서 숫자 하나만 틀려도 걸러낸다."""
    index, = (package.parent / "data/index").glob("*.sqlite")
    db = web.sqlite3.connect(":memory:")
    web.sqlite3.connect(index).backup(db)
    db.execute("INSERT INTO meta(key, value) VALUES ('bundle_cases_method', 'x')")
    alias = {r[1]: "x" if "TEXT" in r[2] else 1 for r in db.execute("PRAGMA table_info(passage_alias)")}
    stats = json.loads(db.execute("SELECT value FROM meta WHERE key='stats_json'").fetchone()[0])
    stats["cases_by_authority_type"] = dict(db.execute("SELECT authority_type, count(DISTINCT case_number) FROM passages WHERE case_number <> '' GROUP BY 1"))
    for s in stats["sources"].values():
        s["documents"] = s["documents_with_passages"]
    family, kind = db.execute("SELECT source_family, authority_type FROM passages WHERE case_number <> ''").fetchone()

    def same(change=None, stats=stats):
        again = web.sqlite3.connect(":memory:")
        db.commit()
        db.backup(again)
        again.execute("UPDATE meta SET value=? WHERE key='stats_json'", (json.dumps(stats),))
        assert not change or again.execute(change).rowcount == 1
        return web._same_rows(db, again)
    assert same()
    for key in ("latest_decision_date", "snapshot_id", "built_at"):
        assert not same(f"UPDATE meta SET value='2999-01-01' WHERE key='{key}'"), key
    assert not same(f"INSERT INTO passage_alias({','.join(alias)}) VALUES ({','.join(map(repr, alias.values()))})")
    for path in (("date_unknown_passages",), ("by_authority_type", kind), ("cases_by_authority_type", kind), *(("sources", family, k) for k in ("documents", "documents_with_passages", "passages"))):
        wrong = json.loads(json.dumps(stats))
        inner = wrong
        for key in path[:-1]:
            inner = inner[key]
        inner[path[-1]] += 1
        assert not same(stats=wrong), path
    db.close()


def test_index_comparison_sees_how_the_search_words_are_cut():
    seen = []
    for cut in ("trigram", "unicode61", None):
        db = web.sqlite3.connect(":memory:")
        db.executescript(corpus_sqlite._INDEX_SCHEMA + (corpus_sqlite._FTS_SCHEMA.replace("trigram", cut) if cut else ""))
        seen.append(db)
    assert web._definitions(seen[0]) != web._definitions(seen[1])
    with pytest.raises(web.BuildError, match="세 글자 검색"):
        web.all_rows(seen[2])


def test_build_refuses_an_index_other_than_the_pinned_one(tmp_path):
    (tmp_path / "x.sqlite").write_bytes(b"x")
    with pytest.raises(web.BuildError):
        web.build(tmp_path / "x.sqlite", tmp_path / "out.zip")
    assert not (tmp_path / "out.zip").exists()


def test_build_refuses_a_zip_inside_the_plugin_folder(tmp_path):
    with pytest.raises(web.BuildError, match="플러그인 폴더 안"):
        web.build(tmp_path / "x.sqlite", tmp_path / "folder/out.zip", tmp_path / "folder")
