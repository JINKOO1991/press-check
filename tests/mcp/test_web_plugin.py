"""클로드·챗GPT 홈페이지용 묶음과 다른 AI용 스킬 zip(devtools/web_plugin): MCP 서버 없이 스킬 폴더만으로 같은 도구가 이어서 실행된다."""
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

from press_review import config, corpus_sqlite  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("web_plugin_build", REPO / "devtools" / "web_plugin" / "build.py")
web = importlib.util.module_from_spec(spec)
spec.loader.exec_module(web)
NOW = dt.datetime(2026, 11, 7, 9, 0, tzinfo=dt.timezone(dt.timedelta(hours=9)))
ARTICLE = "제목: 가온시장, 예산 빼돌렸다\n\n가온시 감사위원회는 23일 예산 집행이 부적정했다는 감사 결과를 공개했다. 시장은 답하지 않았다."


@pytest.fixture()
def package(tmp_path, monkeypatch):
    """합성 색인으로 만든 묶음을 푼 폴더. 색인이 여러 조각으로 나뉘게 조각 크기를 줄인다."""
    data = tmp_path / "data"
    corpus_sqlite.build_index(sl.build_ledger(data / "corpus"), data / "index", now=NOW)
    index = data / "index" / (data / "index" / "CURRENT").read_text(encoding="utf-8").strip()
    raw = index.read_bytes()
    monkeypatch.setattr(web, "PIN", {"BUNDLE_PIN_FILENAME": index.name, "BUNDLE_PIN_SIZE": len(raw), "BUNDLE_PIN_SHA256": hashlib.sha256(raw).hexdigest()})
    monkeypatch.setattr(web, "PART_BYTES", len(web.lzma.compress(raw, preset=9)) // 3 + 1)
    web.build(index, tmp_path / "web.zip", tmp_path / "repo")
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


def submit(package):
    code, out = run(package, "prepare_article", text=ARTICLE)
    art = json.loads(out)
    title = art["blocks"][0]["text"]
    s = title.index("빼돌렸다")
    finding = {"finding_id": "F-1", "span": {"block_id": "title", "start": s, "end": s + 4, "quote": "빼돌렸다"}, "priority_stars": 3, "issue_category": "headline_certainty",
               "review_confidence": "low", "reason_short": "제목이 감사 결과보다 앞서감", "suggested_edit": {"mode": "replace", "replacement": "집행 부적정 지적"}, "evidence": []}
    code, out = run(package, "submit_report", {"article_handle": art["article_handle"], "findings": [finding], "overall_status": "partial", "coverage_notes": ["시험"]})
    assert code == 0, out
    return art, re.search(r"report_id: (\S+)", out)[1]


def test_tools_continue_across_separate_runs(package):
    art, rid = submit(package)
    code, out = run(package, "search_cases", [{"query": "2021다20003", "limit": 1}, {"query": "정정보도", "limit": 1}])
    assert code == 0 and sl.J2 in out and "[2/2]" in out
    code, out = run(package, "build_revision", {"report_id": rid, "article_sha256": art["article_sha256"]})
    assert code == 0 and "집행 부적정 지적" in json.loads(out)["revised_blocks"][0]["text"]
    code, out = run(package, "explain_finding", {"report_id": rid, "finding_id": "F-1"})
    assert code == 0 and "빼돌렸다" in out
    if os.name == "posix":
        assert (package.parent / "work").stat().st_mode & 0o077 == 0 and (package.parent / "work" / "state.json").stat().st_mode & 0o077 == 0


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


def test_repo_folder_holds_the_same_plugin_as_the_file(package):
    repo = package.parent / "repo"
    entry, = json.loads((repo / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))["plugins"]
    tree = lambda root: {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    assert entry["name"] == "press-check-web" and tree(repo / entry["source"]) == tree(package)
    with pytest.raises(web.BuildError):             # 이전 판 위에 덮어쓰지 않는다
        web.write_repo(tree(package), repo)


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
    """같은 색인으로 만든 다른 AI용 스킬 zip 을 푼 폴더. run·submit 을 그대로 쓰도록 플러그인과 같은 자리에 푼다."""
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


def test_skill_zip_does_not_answer_with_cases_of_another_edition(skill):
    data = skill / "skills/press-check/scripts/data"
    listing = json.loads((data / "cases.json").read_text(encoding="utf-8"))
    assert run(skill, "corpus_status")[0] == 0              # 이전 판의 색인이 남아 있다
    (data / "cases.json").write_text(json.dumps({**listing, "index_sha256": "0" * 64}), encoding="utf-8")
    code, out = run(skill, "corpus_status")
    assert code == 2 and "손상" in out
    first = json.loads((data / "cases-01.json").read_text(encoding="utf-8"))
    raw = json.dumps(first[1:], ensure_ascii=False).encode()      # 같은 고정값이어도 글 파일이 바뀐 판은 색인을 새로 만든다
    (data / "cases-01.json").write_bytes(raw)
    (data / "cases.json").write_text(json.dumps({**listing, "files": {**listing["files"], "cases-01.json": hashlib.sha256(raw).hexdigest()}}), encoding="utf-8")
    assert run(skill, "corpus_status")[0] == 0 and len(list((skill.parent / "work").glob("data/*-text/*.sqlite"))) == 2


def test_skill_zip_checks_its_text_files_and_its_kept_index(skill):
    assert run(skill, "corpus_status")[0] == 0
    kept, = (skill.parent / "work").glob("data/*-text/*.sqlite")
    good = kept.read_bytes()
    kept.write_bytes(good[:-1])
    assert run(skill, "corpus_status")[0] == 0 and kept.read_bytes() == good
    kept.unlink()
    cases = skill / "skills/press-check/scripts/data/cases-01.json"
    cases.write_bytes(cases.read_bytes().replace(b'"text": "', b'"text": "x', 1))
    code, out = run(skill, "corpus_status")
    assert code == 2 and "손상" in out and not kept.exists()


def test_skill_zip_is_not_made_when_the_text_differs_from_the_index(package, monkeypatch):
    base = package.parent
    index, = (base / "data/index").glob("*.sqlite")
    whole = web.text_data

    def one_case_number_missing(db):
        db.execute("DELETE FROM case_numbers WHERE norm=(SELECT min(norm) FROM case_numbers)")
        files = whole(db)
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
    with pytest.raises(web.BuildError, match="저장소 폴더 안"):
        web.build(index, base / "a.zip", base / "new", base / "new/skill.zip")
    assert index.read_bytes() == before and not (base / "a.zip").exists()
    whole = web.text_data
    monkeypatch.setattr(web, "text_data", lambda db: {**whole(db), "x.json": b"\0\x05"})
    with pytest.raises(web.BuildError, match="받지 않는 형식"):
        web.build(index, base / "a.zip", skill_zip=base / "skill.zip")
    assert not (base / "skill.zip").exists()


def test_index_comparison_sees_how_the_search_words_are_cut():
    seen = []
    for cut in ("trigram", "unicode61", None):
        db = web.sqlite3.connect(":memory:")
        db.executescript(corpus_sqlite._INDEX_SCHEMA + (corpus_sqlite._FTS_SCHEMA.replace("trigram", cut) if cut else ""))
        seen.append(db)
    assert web._tables(seen[0]) != web._tables(seen[1])
    with pytest.raises(web.BuildError, match="세 글자 검색"):
        web.text_data(seen[2])


def test_build_refuses_an_index_other_than_the_pinned_one(tmp_path):
    (tmp_path / "x.sqlite").write_bytes(b"x")
    with pytest.raises(web.BuildError):
        web.build(tmp_path / "x.sqlite", tmp_path / "out.zip")
    assert not (tmp_path / "out.zip").exists()


def test_pins_set_again_later_in_the_config_are_refused():
    src = (REPO / "plugins/press-check/engine/press_review/config.py").read_text(encoding="utf-8")
    assert web.web_config(src + '\n"""\nBUNDLE_PIN_SIZE (바이트)는 색인의 크기다.\n"""\n')
    line = re.search(r"^BUNDLE_PIN_SIZE: .*$", src, re.M)[0]
    for bad in (src + "\nBUNDLE_PIN_SIZE = 1\n", src + "\nif BUNDLE_RELEASE_BASE_URL:\n    BUNDLE_PIN_SHA256 = 'x'\n", src + "\na = BUNDLE_PIN_FILENAME = 'x'\n",
                src.replace(line, line + "; BUNDLE_PIN_SIZE = 1"), src.replace(line, f'"""\n{line}\n"""\nBUNDLE_PIN_SIZE = 1')):
        with pytest.raises(web.BuildError, match="하나가 아닙니다"):
            web.web_config(bad)


def test_build_refuses_a_zip_inside_the_repo_folder(tmp_path):
    with pytest.raises(web.BuildError, match="저장소 폴더 안"):
        web.build(tmp_path / "x.sqlite", tmp_path / "repo/out.zip", tmp_path / "repo")
