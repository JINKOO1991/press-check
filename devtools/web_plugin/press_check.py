"""클로드·챗GPT 홈페이지용 실행 파일: 홈페이지 채팅은 플러그인의 MCP 서버를 띄우지 않으므로 같은 도구를 한 번에 하나씩 실행한다.

사용: python3 press_check.py <도구> [--args 인자.json] [--text 원고.txt]
- 도구 이름과 인자는 MCP 서버와 같다(``press_review.mcp_server``). 검사 로직은 여기에 두지 않는다.
- 인자 파일이 배열이면 원소마다 차례로 실행한다(search_cases 를 한 번에 여러 건).
- MCP 서버와 달리 호출마다 프로세스가 끝나므로 원고·보고서를 작업 폴더(0700)의 파일에 두고 30분이 지나면 다음 실행 때 지운다.
  홈페이지에서는 이 폴더가 대화의 실행 공간 안에 있다.
- 원고와 인자 파일은 ``input_dir`` 이 알려 주는 폴더에 만들어 넘긴다. 도구가 성공하면 바로 지우고, 남은 것은 30분 기준으로 지운다. 다른 곳에 있는 파일(사용자가 올린 원본)은 옮기거나 지우지 않는다.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import lzma
import os
import sqlite3
import stat
import sys
import tempfile
import time
from pathlib import Path

try:
    import fcntl
except ImportError:                                 # Windows
    fcntl = None

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE / "engine"))

from press_review import config, corpus_sqlite, mcp_server, render, review  # noqa: E402

TOOLS = ("prepare_article", "search_cases", "submit_report", "explain_finding", "build_revision", "corpus_status")
SAVING_TOOLS = ("prepare_article", "submit_report")
KEEP_SECONDS = 30 * 60
ANSWER_MARK = "===== 답 ====="                     # 이 줄 아래를 모델이 그대로 보여 준다
OWN = "own-"                                        # 이 실행 파일이 쓰는 중인 임시 파일(원고 상태, 색인)의 머리말. 옮겨 온 입력 파일과 가른다


class Stop(Exception):
    """사용자에게 그대로 보여 줄 수 있는 중단 사유."""


def work_dir() -> Path:
    p = Path(os.environ.get("PRESS_CHECK_WORK_DIR") or Path(tempfile.gettempdir()) / f"press-check-{getattr(os, 'getuid', lambda: 0)()}")
    config.private_mkdir(p)
    st = os.lstat(p)
    if not stat.S_ISDIR(st.st_mode) or (hasattr(os, "getuid") and (st.st_uid != os.getuid() or st.st_mode & 0o077)):
        raise Stop("작업 폴더를 다른 사용자가 만들었거나 권한이 열려 있어 쓰지 않습니다.")
    return p


def sub_dir(work: Path, name: str) -> Path:
    """input: 모델이 만드는 원고·인자 파일. tmp: 이 실행 파일이 쓰는 중인 파일."""
    p = work / name
    config.private_mkdir(p)
    return p


@contextlib.contextmanager
def one_at_a_time(work: Path):
    """같은 작업 폴더를 쓰는 명령은 차례로 돈다. 겹쳐 실행돼도 다른 명령이 저장한 원고나 읽는 중인 파일을 지우지 않게 정리부터 저장까지 한 번에 묶는다."""
    with open(work / "lock", "a") as f:
        if fcntl:
            fcntl.flock(f, fcntl.LOCK_EX)           # 프로세스가 끊기면 저절로 풀린다
        yield


def clean(work: Path) -> None:
    """보관 시간이 지난 입력 파일과, 실행이 중간에 끊겨 남은 임시 파일을 지운다. 두 폴더 밖의 파일은 건드리지 않는다.
    쓰다 만 파일(OWN)은 잠금을 잡은 지금 쓰는 실행이 없으므로 바로 지운다. 앞선 원고가 새 파일 시각으로 다시 30분 남지 않는다. 잠금이 없는 Windows 에서는 30분을 기다린다."""
    tmp = sub_dir(work, "tmp")
    for p in [*sub_dir(work, "input").rglob("*"), *tmp.iterdir()]:
        try:
            if not p.is_dir() and (fcntl and p.parent == tmp and p.name.startswith(OWN) or time.time() - p.lstat().st_mtime > KEEP_SECONDS):
                p.unlink()
        except FileNotFoundError:
            pass


def _digest(p: Path) -> str:
    digest = hashlib.sha256()
    with p.open("rb") as f:
        while chunk := f.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def _is_pinned(p: Path) -> bool:
    return p.is_file() and p.stat().st_size == config.BUNDLE_PIN_SIZE and _digest(p) == config.BUNDLE_PIN_SHA256


def _index_from_text(work: Path, listing: Path) -> Path:
    """압축 파일을 받지 않는 서비스용 묶음(build.py --skill-zip): 판례 글 파일(JSON)로 검색 색인을 처음 한 번 만든다.
    색인 파일의 바이트는 SQLite 판본마다 달라서, 글 파일은 목록의 해시와 견주고 만든 색인은 옆에 적어 둔 해시와 견준다.
    목록은 어느 색인에서 나왔는지를 코드의 고정값과 견준다. 만든 색인의 폴더는 목록마다 달라, 이전 판의 파일이 섞이거나 남아도 그 판례로 답하지 않는다."""
    broken = Stop("판례 자료 파일이 빠졌거나 손상됐습니다. 지우고 다시 추가해 주세요.")
    raw = listing.read_bytes()
    try:
        info = json.loads(raw)
        if info["index_sha256"] != config.BUNDLE_PIN_SHA256:
            raise broken
    except (ValueError, KeyError, TypeError):
        raise broken from None
    index = work / "data" / f"{hashlib.sha256(raw).hexdigest()[:16]}-text"
    target, mark = index / config.BUNDLE_PIN_FILENAME, index / "sha256"
    if target.is_file() and mark.is_file() and mark.read_text() == _digest(target):
        return target
    config.private_mkdir(index)
    fd, tmp = tempfile.mkstemp(prefix=OWN, dir=sub_dir(work, "tmp"))
    os.close(fd)
    c = corpus_sqlite
    try:
        fts = c.fts_trigram_available()             # 없으면 두 글자 검색만으로 돈다(corpus_sqlite)
        with contextlib.closing(sqlite3.connect(tmp)) as db:
            db.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;" + c._INDEX_SCHEMA + (c._FTS_SCHEMA if fts else ""))
            for name, sha in info["files"].items():
                raw = (listing.parent / name).read_bytes()
                if hashlib.sha256(raw).hexdigest() != sha:
                    raise ValueError(name)
                for p in json.loads(raw):
                    rid, tags, cites, keys = p["rid"], p.pop("tags"), p.pop("cites"), p.pop("case_keys")
                    db.execute(f"INSERT INTO passages({','.join(p)}) VALUES ({','.join('?' * len(p))})", tuple(p.values()))
                    db.executemany("INSERT INTO passage_risk(rid, channel) VALUES (?,?)", [(rid, x) for x in json.loads(p["risk_channels"])])
                    db.executemany("INSERT INTO case_numbers(norm, rid) VALUES (?,?)", [(x, rid) for x in keys])
                    db.executemany("INSERT INTO cites(cite, rid) VALUES (?,?)", [(x, rid) for x in cites])
                    db.executemany("INSERT INTO bigram_terms(gram, rid, n, ne) VALUES (?,?,?,?)",
                                   [(g, rid, n, ne) for g, (n, ne) in sorted(c.bigram_counts(p["text"] + " " + tags).items())])
                    if fts:
                        db.execute("INSERT INTO passages_fts(rowid, text, tags) VALUES (?,?,?)", (rid, c.norm_text(p["text"]), tags))
            db.executemany("INSERT INTO meta(key, value) VALUES (?,?)", {**info["meta"], "fts_trigram": str(int(fts))}.items())
            db.commit()
        mark.unlink(missing_ok=True)
        os.replace(tmp, target)
        mark.write_text(_digest(target))
    except (ValueError, KeyError, FileNotFoundError):
        raise broken from None
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return target


def open_corpus(work: Path):
    """묶음에 나누어 든 압축 색인을 처음 한 번 이어 풀고, 코드에 고정한 해시·크기와 같을 때만 연다. 판본마다 폴더가 달라 다른 판본의 색인을 열지 않는다."""
    if (listing := HERE / "data" / "cases.json").is_file():
        return corpus_sqlite.SqliteCorpus(_index_from_text(work, listing))
    index = work / "data" / config.BUNDLE_PIN_SHA256[:16]
    target = index / config.BUNDLE_PIN_FILENAME
    if not _is_pinned(target):
        config.private_mkdir(index)
        parts = sorted((HERE / "data").glob(config.BUNDLE_PIN_FILENAME + ".xz.*"))
        if not parts:
            raise Stop("판례 자료 파일이 묶음에 없습니다. 플러그인을 지우고 다시 추가해 주세요.")
        packed = io.BytesIO(b"".join(p.read_bytes() for p in parts))
        fd, tmp = tempfile.mkstemp(prefix=OWN, dir=sub_dir(work, "tmp"))
        try:
            digest, size = hashlib.sha256(), 0
            with os.fdopen(fd, "wb") as out, lzma.open(packed) as src:
                while chunk := src.read(1 << 20):
                    size += len(chunk)
                    if size > config.BUNDLE_PIN_SIZE:
                        break
                    digest.update(chunk)
                    out.write(chunk)
            if size != config.BUNDLE_PIN_SIZE or digest.hexdigest() != config.BUNDLE_PIN_SHA256:
                raise Stop("판례 자료가 손상됐거나 배포본과 다릅니다. 플러그인을 지우고 다시 추가해 주세요.")
            os.replace(tmp, target)
        except (lzma.LZMAError, EOFError):
            raise Stop("판례 자료를 풀 수 없습니다. 플러그인을 지우고 다시 추가해 주세요.") from None
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    return corpus_sqlite.SqliteCorpus(target)


def load_store(work: Path):
    store = review.new_store(clock=time.time)
    try:
        items = json.loads((work / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return store
    now = time.time()
    store._items.update({k: (exp, value) for k, (exp, value) in items.items() if exp > now})
    if len(store._items) != len(items):
        save_store(store, work)
    return store


def save_store(store, work: Path) -> None:
    state = work / "state.json"
    if not len(store):
        state.unlink(missing_ok=True)
        return
    fd, tmp = tempfile.mkstemp(prefix=OWN, dir=sub_dir(work, "tmp"))      # mkstemp 는 0600 으로 만든다
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(store._items, f, ensure_ascii=False)
        os.replace(tmp, state)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


@contextlib.contextmanager
def own_inputs(ns: argparse.Namespace, work: Path):
    """입력 폴더의 파일을 이 실행만 쓰는 이름으로 옮겨 읽는다. 성공하면 지우고, 실패하면 고쳐 다시 쓰도록 되돌린다.
    그 사이 같은 이름으로 새로 만든 파일은 지우거나 덮지 않는다. 그래서 되돌리지 못한 파일은 임시 폴더에 두고 보관 시간이 지나면 지운다. 입력 폴더 밖의 파일은 그대로 두고 읽기만 한다."""
    moved, done = [], []
    try:
        for name in ("args", "text"):
            p = getattr(ns, name) and Path(getattr(ns, name)).resolve()
            if p and sub_dir(work, "input").resolve() in p.parents:
                fd, tmp = tempfile.mkstemp(dir=sub_dir(work, "tmp"))      # 끊긴 실행이 남긴 원고와 이름이 겹치지 않는다
                os.close(fd)
                try:
                    os.replace(p, tmp)              # 폴더를 잘못 넘기면 여기서 실패한다
                except OSError:
                    os.unlink(tmp)
                    raise
                moved.append((tmp, p))
                setattr(ns, name, tmp)
        yield done
    finally:
        for tmp, p in moved:
            if not done:
                try:
                    os.link(tmp, p)                 # 같은 이름이 이미 있으면 덮지 않고 실패한다
                except OSError:
                    continue
            os.unlink(tmp)


def read_calls(ns: argparse.Namespace) -> list[dict]:
    args = json.loads(Path(ns.args).read_text(encoding="utf-8")) if ns.args else {}
    calls = args if isinstance(args, list) else [args]
    if not calls or not all(isinstance(c, dict) for c in calls):
        raise Stop("인자 파일은 JSON 객체이거나 객체의 배열이어야 합니다.")
    if ns.text:
        if ns.tool != "prepare_article" or len(calls) != 1:
            raise Stop("--text 는 prepare_article 에만 씁니다.")
        calls[0]["text"] = Path(ns.text).read_bytes().decode("utf-8")   # 줄바꿈을 바꾸지 않고 그대로 읽는다
    return calls


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="언론분쟁 예방 검토 도구")
    ap.add_argument("tool", choices=("input_dir", *TOOLS))
    ap.add_argument("--args", help="도구 인자 JSON 파일(배열이면 여러 번 실행)")
    ap.add_argument("--text", help="prepare_article 에 넘길 원고 파일(UTF-8)")
    try:
        work = work_dir()
        with one_at_a_time(work):
            clean(work)                             # 명령이나 인자가 잘못됐어도 보관 시간이 지난 원고는 먼저 지운다
            store = load_store(work)
            ns = ap.parse_args(argv)
            if ns.tool == "input_dir":
                print(sub_dir(work, "input"))
                return 0
            with own_inputs(ns, work) as done:
                calls = read_calls(ns)
                server = mcp_server.Server(corpus=open_corpus(work), store=store)
                failed = False
                for i, call in enumerate(calls, 1):
                    entry = store.get(f"report:{call.get('report_id')}")      # 실행하는 사이 보관 시간이 끝나도 답을 만들 수 있게 먼저 잡는다
                    res = server._run_tool(ns.tool, call)
                    failed = failed or res["isError"]
                    if len(calls) > 1:
                        print(f"[{i}/{len(calls)}]")
                    print(res["content"][0]["text"])
                    if ns.tool == "build_revision" and not res["isError"]:
                        print(ANSWER_MARK, render.render_answer(entry["report"], json.loads(res["content"][0]["text"])), sep="\n")
                if ns.tool in SAVING_TOOLS:
                    save_store(store, work)
                if not failed:
                    done.append(True)
            return 1 if failed else 0
    except Stop as e:
        print(f"오류: {e}")
    except (OSError, ValueError) as e:              # 메시지에 원고가 섞일 수 있어 종류만 적는다(아래도 같다)
        print(f"오류: 입력 파일이나 작업 폴더를 읽고 쓰지 못했습니다({type(e).__name__}).")
    except Exception as e:
        print(f"오류: 도구를 실행하지 못했습니다({type(e).__name__}).")
    return 2


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
