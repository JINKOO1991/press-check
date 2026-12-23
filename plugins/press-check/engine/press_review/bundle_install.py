"""번들 색인 설치(설치자용 최소 명령): ``python -m press_review install-bundle [--sha256 HEX]``.

릴리스 위치(``config.BUNDLE_RELEASE_BASE_URL``)의 ``bundle-info.json`` 을 읽고 색인 파일을 내려받아 sha256·크기·형식·색인 구조(필수 표·열, quick_check, 조회 1회)를 검증한 뒤에만
``<data>/index/`` 에 놓고 ``CURRENT`` 를 바꾼다. 내려받기 실패·해시 불일치·형식 오류에서는 임시 파일만 지우고 기존 색인과 ``CURRENT`` 를 건드리지 않는다.

- https 만 쓴다(리다이렉트도 https 만). 요청에는 원고·사용자 정보가 없다(고정 URL 두 개: 판본 정보 JSON, 색인 파일).
- 기대값은 코드에 고정한다(``config.BUNDLE_PIN_*``, UDEC-34). 판본 정보의 파일 이름·크기·sha256 이 고정값과 다르면 내려받기 전에 거절하고, 받은 파일도 고정값과 대조한다.
  고정값이 없는 빌드(None)는 ``--sha256`` 을 직접 주지 않으면 설치하지 않는다. 판본 정보 JSON 의 해시만으로는 전송 손상만 걸러지고 변조(릴리스 교체)는 못 막기 때문이다.
  고정값이 있을 때 ``--sha256`` 을 주면 고정값과 같아야 한다.
- 오래된 색인은 지우지 않는다(``_prune`` 을 부르지 않는다).
"""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import shutil
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import BinaryIO, Callable

from . import config, corpus_sqlite
from .corpus import CorpusError

MAX_INFO_BYTES = 1 << 20
MAX_BUNDLE_BYTES = 4 << 30
TIMEOUT_SECONDS = 60
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_FILE_NAME = re.compile(r"corpus-idx-[0-9a-f]{16}\.sqlite")     # fullmatch 로만 쓴다('$' 는 끝 개행을 허용한다)


class BundleError(Exception):
    """설치 중단 사유. 메시지는 사용자에게 그대로 보여 줄 수 있고 URL 외의 비밀을 담지 않는다."""


def placeholder_url(url: str) -> bool:
    host = urllib.parse.urlsplit(url).hostname or ""
    return host == "invalid" or host.endswith(".invalid")


class _HttpsOnlyRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme != "https":
            raise urllib.error.URLError("https 가 아닌 리다이렉트를 거부했다")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open_https(url: str) -> BinaryIO:
    opener = urllib.request.build_opener(_HttpsOnlyRedirect)
    return opener.open(urllib.request.Request(url, headers={"User-Agent": "press-check-bundle-install"}), timeout=TIMEOUT_SECONDS)


def _read_limited(stream: BinaryIO, limit: int) -> bytes:
    data = stream.read(limit + 1)
    if len(data) > limit:
        raise BundleError("판본 정보가 너무 크다")
    return data


def _parse_info(raw: bytes) -> dict:
    try:
        info = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise BundleError("판본 정보(bundle-info.json)를 읽을 수 없다") from None
    if not isinstance(info, dict):
        raise BundleError("판본 정보 형식이 잘못됐다")
    name, sha, size = info.get("file"), info.get("sha256"), info.get("size_bytes")
    if not isinstance(name, str) or not _FILE_NAME.fullmatch(name):
        raise BundleError("판본 정보의 파일 이름이 색인 이름 규칙(corpus-idx-<16자리 16진수>.sqlite)에 맞지 않는다")
    if not isinstance(sha, str) or not _HEX64.match(sha):
        raise BundleError("판본 정보의 sha256 이 잘못됐다")
    if not isinstance(size, int) or isinstance(size, bool) or not 0 < size <= MAX_BUNDLE_BYTES:
        raise BundleError("판본 정보의 크기가 잘못됐다")
    if not isinstance(info.get("snapshot_id"), str) or not info["snapshot_id"]:
        raise BundleError("판본 정보에 snapshot_id 가 없다")
    if info.get("index_format") not in corpus_sqlite.READABLE_FORMATS:
        raise BundleError("이 플러그인이 열 수 없는 색인 형식이다(플러그인을 갱신하세요)")
    return info


def _pin() -> tuple[str, int, str] | None:
    """고정값 (sha256, 크기, 파일 이름). 모두 None 이면 None. 일부만 설정됐거나 형식이 틀리면 설정 오류."""
    sha, size, name = config.BUNDLE_PIN_SHA256, config.BUNDLE_PIN_SIZE, config.BUNDLE_PIN_FILENAME
    if sha is None and size is None and name is None:
        return None
    if (not isinstance(sha, str) or not _HEX64.match(sha) or not isinstance(size, int) or isinstance(size, bool) or not 0 < size <= MAX_BUNDLE_BYTES
            or not isinstance(name, str) or not _FILE_NAME.fullmatch(name)):
        raise BundleError("설정 오류: 번들 고정값(BUNDLE_PIN_SHA256·SIZE·FILENAME)은 세 값이 모두 올바르게 설정되거나 모두 비어 있어야 한다. 내려받지 않았다.")
    return sha, size, name


def _required_columns(fmt: str) -> dict[str, set[str]]:
    """corpus_sqlite 의 색인 스키마(_INDEX_SCHEMA)에서 읽은 표별 필수 열. 형식별로 SqliteCorpus 가 열지 않는 열·표는 뺀다(3번: chunk_kind·passage_alias, 3·4번: ne)."""
    mem = sqlite3.connect(":memory:")
    try:
        mem.executescript(corpus_sqlite._INDEX_SCHEMA)
        need = {t: {r[1] for r in mem.execute(f"PRAGMA table_info({t})")}
                for (t,) in mem.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    finally:
        mem.close()
    if fmt == "pdr-index-3":
        need.pop("passage_alias", None)
        need["passages"].discard("chunk_kind")
    if fmt != corpus_sqlite.INDEX_FORMAT:
        need["bigram_terms"].discard("ne")
    return need


def _verify_index(path: Path) -> None:
    """전환 전 검증: 메타 키, 필수 표·열, PRAGMA quick_check, 검색이 쓰는 조회 1회(passages 건수, fts 색인이면 passages_fts 질의). 실패는 BundleError."""
    try:
        db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
    except sqlite3.Error:
        raise BundleError("내려받은 색인을 열 수 없다. 설치하지 않았다.") from None
    try:
        try:
            meta = dict(db.execute("SELECT key, value FROM meta").fetchall())
            for k in ("format", "snapshot_id", "fts_trigram"):
                if not isinstance(meta.get(k), str) or not meta[k]:
                    raise BundleError(f"색인 메타에 {k} 가 없다. 설치하지 않았다.")
            if meta["fts_trigram"] not in ("0", "1"):
                raise BundleError("색인 메타의 fts_trigram 값이 잘못됐다. 설치하지 않았다.")
            for table, cols in _required_columns(meta["format"]).items():
                have = {r[1] for r in db.execute(f"PRAGMA table_info({table})")}
                if not have:
                    raise BundleError(f"색인에 {table} 표가 없다. 설치하지 않았다.")
                if cols - have:
                    raise BundleError(f"색인의 {table} 표에 열이 없다({', '.join(sorted(cols - have))}). 설치하지 않았다.")
            qc = db.execute("PRAGMA quick_check").fetchall()
            if [r[0] for r in qc] != ["ok"]:
                raise BundleError("색인 파일의 무결성 검사(quick_check)에 실패했다. 설치하지 않았다.")
            if db.execute("SELECT COUNT(*) FROM passages").fetchone()[0] <= 0:
                raise BundleError("색인에 passage 가 없다. 설치하지 않았다.")
            if meta["fts_trigram"] == "1":
                if not db.execute("SELECT 1 FROM sqlite_master WHERE name='passages_fts'").fetchone():
                    raise BundleError("색인에 passages_fts 표가 없다. 설치하지 않았다.")
                if corpus_sqlite.fts_trigram_available():
                    db.execute("SELECT rowid FROM passages_fts WHERE passages_fts MATCH ? LIMIT 1", (corpus_sqlite._fts_phrase("abc"),)).fetchall()
        except sqlite3.Error as e:
            raise BundleError(f"내려받은 색인이 검색 조회를 통과하지 못했다({type(e).__name__}). 설치하지 않았다.") from None
    finally:
        db.close()


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def install_bundle(*, data_dir: Path | None = None, base_url: str | None = None, expected_sha256: str | None = None,
                   fetch: Callable[[str], BinaryIO] | None = None) -> dict:
    """번들을 내려받아 검증하고 CURRENT 로 지정한다. 돌려주는 dict 는 건수·경로·해시뿐이다. 실패는 BundleError."""
    try:
        return _install(data_dir=data_dir, base_url=base_url, expected_sha256=expected_sha256, fetch=fetch)
    except PermissionError:
        raise BundleError("데이터 폴더에 쓸 수 없다. Claude Code를 모두 닫고 다시 실행하거나 폴더 권한을 확인하세요. 기존 색인은 그대로다.") from None
    except (OSError, http.client.HTTPException) as e:
        raise BundleError(f"설치를 마치지 못했다({type(e).__name__}). 기존 색인은 그대로다.") from None


def _install(*, data_dir: Path | None, base_url: str | None, expected_sha256: str | None, fetch: Callable[[str], BinaryIO] | None) -> dict:
    pin = _pin()
    base = base_url or config.BUNDLE_RELEASE_BASE_URL
    if placeholder_url(base):
        raise BundleError("번들 릴리스 위치가 아직 정해지지 않았다(config.BUNDLE_RELEASE_BASE_URL 이 자리표시자). 내려받지 않았고 기존 색인은 그대로다.")
    if urllib.parse.urlsplit(base).scheme != "https":
        raise BundleError("번들 릴리스 위치는 https 여야 한다")
    if expected_sha256 is not None and not _HEX64.match(expected_sha256.lower()):
        raise BundleError("--sha256 은 64자리 16진수여야 한다")
    if pin is None and expected_sha256 is None:
        raise BundleError("이 빌드에는 번들 기대 해시가 고정돼 있지 않습니다. 검증된 sha256 을 --sha256 으로 직접 주어야 합니다. 내려받지 않았다.")
    if pin is not None and expected_sha256 is not None and expected_sha256.lower() != pin[0]:
        raise BundleError("--sha256 이 이 빌드에 고정된 sha256 과 다르다. 내려받지 않았다.")
    base = base if base.endswith("/") else base + "/"
    fetch = fetch or _open_https
    try:
        with fetch(base + config.BUNDLE_INFO_NAME) as s:
            info = _parse_info(_read_limited(s, MAX_INFO_BYTES))
    except (OSError, http.client.HTTPException) as e:
        raise BundleError(f"판본 정보를 내려받지 못했다({type(e).__name__}). 기존 색인은 그대로다.") from None
    if pin is not None and (info["file"], info["size_bytes"], info["sha256"]) != (pin[2], pin[1], pin[0]):
        raise BundleError("판본 정보의 파일 이름·크기·sha256 이 이 빌드에 고정된 값과 다르다. 내려받지 않았다.")
    if expected_sha256 is not None and expected_sha256.lower() != info["sha256"]:
        raise BundleError("공지한 sha256 과 판본 정보의 sha256 이 다르다. 설치하지 않았다.")
    if info["file"] != f"corpus-{info['snapshot_id']}.sqlite":        # 이미 있는 파일을 다시 쓰는 경로에서도 판본 정보가 어긋나면 멈춘다
        raise BundleError("판본 정보의 snapshot_id 와 파일 이름이 다르다. 설치하지 않았다.")

    od = (Path(data_dir) / corpus_sqlite.INDEX_DIR_NAME) if data_dir is not None else corpus_sqlite.index_dir()
    config.private_mkdir(od)
    target = od / info["file"]
    if target.is_file() and target.stat().st_size == info["size_bytes"] and _file_sha256(target) == info["sha256"]:
        corpus_sqlite._write_pointer(od, target.name)      # 같은 파일이 이미 있으면 다시 받지 않고 지정만 한다(서버가 열고 있는 파일을 바꾸지 않는다)
        return {"status": "already_installed", "snapshot_id": target.stem[len("corpus-"):], "path": str(target), "sha256": info["sha256"],
                "size_bytes": info["size_bytes"], "passage_count": info.get("passage_count")}
    if shutil.disk_usage(od).free < info["size_bytes"] + (64 << 20):
        raise BundleError("저장 공간이 부족하다. 기존 색인은 그대로다.")
    tmp = od / f".bundle-download-{os.getpid()}.tmp"
    try:
        h, n = hashlib.sha256(), 0
        try:
            with fetch(base + info["file"]) as s, open(tmp, "wb") as out:
                for chunk in iter(lambda: s.read(1 << 20), b""):
                    n += len(chunk)
                    if n > info["size_bytes"]:
                        raise BundleError("내려받은 크기가 판본 정보보다 크다. 설치하지 않았다.")
                    h.update(chunk)
                    out.write(chunk)
        except PermissionError:
            raise
        except (OSError, http.client.HTTPException) as e:
            raise BundleError(f"색인을 내려받지 못했다({type(e).__name__}). 기존 색인은 그대로다.") from None
        if n != info["size_bytes"] or h.hexdigest() != info["sha256"]:
            raise BundleError("내려받은 파일의 크기 또는 sha256 이 판본 정보와 다르다. 설치하지 않았고 기존 색인은 그대로다.")
        if pin is not None and (n, h.hexdigest()) != (pin[1], pin[0]):
            raise BundleError("내려받은 파일의 크기 또는 sha256 이 이 빌드에 고정된 값과 다르다. 설치하지 않았고 기존 색인은 그대로다.")
        if expected_sha256 is not None and h.hexdigest() != expected_sha256.lower():
            raise BundleError("내려받은 파일의 sha256 이 공지한 값과 다르다. 설치하지 않았고 기존 색인은 그대로다.")
        try:
            c = corpus_sqlite.SqliteCorpus(tmp)
        except CorpusError as e:
            raise BundleError(f"내려받은 색인을 열 수 없다({e}). 설치하지 않았다.") from None
        try:
            snap = c.snapshot_id
        finally:
            c.close()
        if info["snapshot_id"] != snap:
            raise BundleError("판본 정보의 snapshot_id 와 색인 안의 snapshot 이 다르다. 설치하지 않았다.")
        if info["file"] != f"corpus-{snap}.sqlite":
            raise BundleError("색인 안의 snapshot 과 파일 이름이 다르다. 설치하지 않았다.")
        _verify_index(tmp)
        os.chmod(tmp, 0o600)
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)
    corpus_sqlite._write_pointer(od, target.name)
    return {"status": "installed", "snapshot_id": snap, "path": str(target), "sha256": info["sha256"], "size_bytes": n,
            "passage_count": info.get("passage_count")}
