"""YouTube Music like/unlike helper using the signed-in Zen browser session."""
import configparser
import gzip
import hashlib
import http.client
import json
import os
import re
import shutil
import signal
import sqlite3
import sys
import tempfile
import time
import unicodedata
from pathlib import Path

HOST = "music.youtube.com"
ORIGIN = "https://" + HOST
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0"
VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,32}$")
YTCFG_RE = re.compile(r"ytcfg\.set\((\{.*?\})\);")
HTTP_TIMEOUT_S = 8
HTML_CHUNK_BYTES = 32 * 1024
MAX_HTML_BYTES = 2 * 1024 * 1024
MAX_API_BYTES = 4 * 1024 * 1024
SONGS_SEARCH_PARAMS = "EgWKAQIIAWoKEAMQBBAJEAoQBQ%3D%3D"
YTCFG_CACHE_TTL_S = 1800
MAX_TRACK_CACHE = 128
AUTH_COOKIE_NAMES = (
    "SAPISID",
    "__Secure-1PAPISID",
    "__Secure-3PAPISID",
    "SID",
    "HSID",
    "SSID",
    "APISID",
    "LOGIN_INFO",
    "SIDCC",
    "__Secure-1PSID",
    "__Secure-3PSID",
    "__Secure-1PSIDCC",
    "__Secure-3PSIDCC",
    "__Secure-1PSIDTS",
    "__Secure-3PSIDTS",
)


class HttpStatusError(Exception):
    def __init__(self, code):
        super().__init__(f"HTTP {code}")
        self.code = code


class NetworkError(Exception):
    pass


def _out(payload):
    sys.stdout.write(json.dumps(payload, separators=(",", ":")))


def _zen_base_dir():
    override = os.environ.get("ZEN_DIR", "").strip()
    if override:
        return Path(override)
    return Path.home() / ".config" / "zen"


def _cache_dir():
    override = os.environ.get("WFO_MEDIA_CACHE_DIR", "").strip()
    return Path(override) if override else (Path.home() / ".cache" / "wfo.media")


def _cache_file_path():
    return _cache_dir() / "ytcfg.json"


def _tracks_cache_path():
    return _cache_dir() / "tracks.json"


def _resolve_zen_profiles(base_dir):
    """Return candidate Zen profile directories ordered by likelihood."""
    candidates = []
    ini_path = base_dir / "profiles.ini"
    if ini_path.is_file():
        cp = configparser.ConfigParser(interpolation=None)
        cp.read(ini_path, encoding="utf-8")
        for sec in cp.sections():
            if sec.startswith("Install") and cp.has_option(sec, "Default"):
                rel = cp.get(sec, "Default").strip()
                if rel:
                    candidates.append(base_dir / rel)
        default_profiles = []
        other_profiles = []
        for sec in cp.sections():
            if not sec.startswith("Profile") or not cp.has_option(sec, "Path"):
                continue
            raw_path = cp.get(sec, "Path").strip()
            is_rel = cp.get(sec, "IsRelative", fallback="1").strip() == "1"
            p = (base_dir / raw_path) if is_rel else Path(raw_path)
            if cp.get(sec, "Default", fallback="0").strip() == "1":
                default_profiles.append(p)
            else:
                other_profiles.append(p)
        candidates.extend(default_profiles)
        candidates.extend(other_profiles)

    seen = set()
    ordered = []
    for p in candidates:
        resolved = p.resolve()
        if resolved not in seen and (resolved / "cookies.sqlite").is_file():
            seen.add(resolved)
            ordered.append(resolved)
    return ordered


def _is_unexpired(expiry, now_s):
    if not expiry:
        return True
    exp_s = expiry / 1000.0 if expiry > 1e11 else float(expiry)
    return exp_s > now_s


def _load_yt_cookies(profile_dir):
    """Copy Zen's cookies.sqlite into a temp dir and return YouTube cookie dict."""
    db_src = profile_dir / "cookies.sqlite"
    if not db_src.is_file():
        return {}

    placeholders = ",".join("?" for _ in AUTH_COOKIE_NAMES)
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for suffix in ("", "-wal", "-shm"):
            src = profile_dir / ("cookies.sqlite" + suffix)
            if src.is_file() and not src.is_symlink():
                shutil.copy2(src, tmp / src.name)

        conn = sqlite3.connect(str(tmp / "cookies.sqlite"))
        try:
            rows = conn.execute(
                f"SELECT originAttributes, name, value, expiry "
                f"FROM moz_cookies "
                f"WHERE host IN ('.youtube.com', 'music.youtube.com') "
                f"AND (originAttributes = '' OR originAttributes LIKE '^userContextId=%') "
                f"AND name IN ({placeholders})",
                AUTH_COOKIE_NAMES,
            ).fetchall()
        finally:
            conn.close()

    now_s = time.time()
    by_container = {}
    for origin_attrs, name, value, expiry in rows:
        if not _is_unexpired(expiry, now_s):
            continue
        jar = by_container.setdefault(origin_attrs, {})
        jar[name] = value

    if "" in by_container and ("SAPISID" in by_container[""] or "__Secure-3PAPISID" in by_container[""]):
        return by_container[""]
    for _attrs, jar in by_container.items():
        if "SAPISID" in jar or "__Secure-3PAPISID" in jar:
            return jar
    return by_container.get("", {})


def _find_cookies():
    base_dir = _zen_base_dir()
    for profile_dir in _resolve_zen_profiles(base_dir):
        jar = _load_yt_cookies(profile_dir)
        if jar and ("SAPISID" in jar or "__Secure-3PAPISID" in jar):
            return jar
    return {}


def _build_sapisid_auth(cookies):
    ts = str(int(time.time()))
    parts = []
    for scheme, cookie_name in (
        ("SAPISIDHASH", "SAPISID"),
        ("SAPISID1PHASH", "__Secure-1PAPISID"),
        ("SAPISID3PHASH", "__Secure-3PAPISID"),
    ):
        sid = cookies.get(cookie_name)
        if sid:
            digest = hashlib.sha1(f"{ts} {sid} {ORIGIN}".encode("utf-8")).hexdigest()
            parts.append(f"{scheme} {ts}_{digest}")
    return " ".join(parts)


def _cookie_header(cookies):
    return "; ".join(f"{k}={v}" for k, v in cookies.items() if ";" not in k and "\n" not in v and "\r" not in v)


def _read_bounded_stream(resp, limit):
    chunks = []
    total = 0
    while True:
        chunk = resp.read(HTML_CHUNK_BYTES)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise ValueError("Response exceeded size limit")
        chunks.append(chunk)
    raw = b"".join(chunks)
    if (resp.getheader("Content-Encoding") or "").lower() == "gzip":
        raw = gzip.decompress(raw)
        if len(raw) > limit * 2:
            raise ValueError("Decompressed response exceeded size limit")
    return raw


def _compact_ytcfg(cfg):
    raw_ctx = cfg.get("INNERTUBE_CONTEXT")
    client = raw_ctx.get("client", {}) if isinstance(raw_ctx, dict) else {}
    compact_ctx = {
        "client": {
            k: client[k]
            for k in ("clientName", "clientVersion", "hl", "gl", "visitorData")
            if k in client
        }
    }
    if isinstance(raw_ctx, dict) and isinstance(raw_ctx.get("user"), dict):
        compact_ctx["user"] = raw_ctx["user"]

    return {
        "LOGGED_IN": bool(cfg.get("LOGGED_IN")),
        "INNERTUBE_API_KEY": str(cfg.get("INNERTUBE_API_KEY", "")),
        "INNERTUBE_CONTEXT": compact_ctx,
        "SESSION_INDEX": str(cfg.get("SESSION_INDEX", "0")),
        "DELEGATED_SESSION_ID": str(cfg.get("DELEGATED_SESSION_ID", "")) if cfg.get("DELEGATED_SESSION_ID") else "",
        "VISITOR_DATA": str(cfg.get("VISITOR_DATA", "")) if cfg.get("VISITOR_DATA") else "",
    }


def _cookie_fingerprint(cookies):
    key_material = cookies.get("SAPISID") or cookies.get("__Secure-3PAPISID") or ""
    return hashlib.sha256(key_material.encode("utf-8")).hexdigest()[:16]


def _atomic_write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, separators=(",", ":"))
    fd, tmp_name = tempfile.mkstemp(prefix=path.stem + "-", suffix=".tmp", dir=str(path.parent))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def _load_cached_ytcfg(cookies):
    path = _cache_file_path()
    try:
        if not path.is_file() or path.is_symlink():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("fp") != _cookie_fingerprint(cookies):
            return None
        if time.time() - float(data.get("ts", 0)) > YTCFG_CACHE_TTL_S:
            return None
        cfg = data.get("cfg")
        if isinstance(cfg, dict) and cfg.get("INNERTUBE_API_KEY") and cfg.get("LOGGED_IN"):
            return cfg
    except (OSError, ValueError, TypeError):
        return None
    return None


def _save_cached_ytcfg(cookies, cfg):
    if not cfg.get("LOGGED_IN") or not cfg.get("INNERTUBE_API_KEY"):
        return
    try:
        _atomic_write_json(_cache_file_path(), {"ts": int(time.time()), "fp": _cookie_fingerprint(cookies), "cfg": cfg})
    except OSError:
        pass


def _load_tracks_cache():
    path = _tracks_cache_path()
    try:
        if not path.is_file() or path.is_symlink():
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str) and VIDEO_ID_RE.fullmatch(v)}
    except (OSError, ValueError):
        pass
    return {}


def _save_track_cache_entry(track_key, video_id):
    if not track_key or not VIDEO_ID_RE.fullmatch(video_id):
        return
    try:
        data = _load_tracks_cache()
        if data.get(track_key) == video_id:
            return
        if track_key in data:
            del data[track_key]
        while len(data) >= MAX_TRACK_CACHE:
            data.pop(next(iter(data)))
        data[track_key] = video_id
        _atomic_write_json(_tracks_cache_path(), data)
    except OSError:
        pass


def _fetch_ytcfg(cookie_hdr, conn=None):
    own_conn = conn is None
    if own_conn:
        conn = http.client.HTTPSConnection(HOST, timeout=HTTP_TIMEOUT_S)
    try:
        conn.request(
            "GET",
            "/",
            headers={
                "User-Agent": USER_AGENT,
                "Cookie": cookie_hdr,
                "Accept-Language": "en-US,en;q=0.9",
                "Accept-Encoding": "gzip",
                "Connection": "keep-alive",
            },
        )
        resp = conn.getresponse()
        if resp.status >= 400:
            resp.read()
            raise HttpStatusError(resp.status)

        is_gzip = (resp.getheader("Content-Encoding") or "").lower() == "gzip"
        if is_gzip:
            raw = _read_bounded_stream(resp, MAX_HTML_BYTES)
            match = YTCFG_RE.search(raw.decode("utf-8", errors="replace"))
            cfg = json.loads(match.group(1)) if match else None
        else:
            buf = bytearray()
            cfg = None
            while len(buf) < MAX_HTML_BYTES:
                chunk = resp.read(HTML_CHUNK_BYTES)
                if not chunk:
                    break
                buf.extend(chunk)
                match = YTCFG_RE.search(buf.decode("utf-8", errors="replace"))
                if match:
                    cfg = json.loads(match.group(1))
                    break
            # Drain or close if stopped early so keep-alive connection stays clean.
            if cfg is not None:
                conn.close()
    except (OSError, http.client.HTTPException) as exc:
        raise NetworkError(str(exc)) from exc
    finally:
        if own_conn:
            conn.close()

    if not isinstance(cfg, dict):
        raise ValueError("Missing YouTube Music config")
    return _compact_ytcfg(cfg)


def _get_ytcfg(cookies, force_refresh=False, conn=None):
    if not force_refresh:
        cached = _load_cached_ytcfg(cookies)
        if cached is not None:
            return cached
    cfg = _fetch_ytcfg(_cookie_header(cookies), conn=conn)
    _save_cached_ytcfg(cookies, cfg)
    return cfg


def _innertube_post(endpoint, cfg, cookies, body_obj, conn=None):
    api_key = str(cfg.get("INNERTUBE_API_KEY", ""))
    ctx = cfg.get("INNERTUBE_CONTEXT")
    if not re.fullmatch(r"[A-Za-z0-9_-]{10,128}", api_key) or not isinstance(ctx, dict):
        raise ValueError("Missing InnerTube credentials")

    auth = _build_sapisid_auth(cookies)
    if not auth:
        raise PermissionError("not_signed_in")

    headers = {
        "User-Agent": USER_AGENT,
        "Cookie": _cookie_header(cookies),
        "Authorization": auth,
        "Origin": ORIGIN,
        "X-Origin": ORIGIN,
        "Referer": ORIGIN + "/",
        "Content-Type": "application/json",
        "Accept-Encoding": "gzip",
        "Connection": "keep-alive",
        "X-Goog-AuthUser": str(cfg.get("SESSION_INDEX", "0")),
    }
    if cfg.get("DELEGATED_SESSION_ID"):
        headers["X-Goog-PageId"] = str(cfg["DELEGATED_SESSION_ID"])
    if cfg.get("VISITOR_DATA"):
        headers["X-Goog-Visitor-Id"] = str(cfg["VISITOR_DATA"])

    payload = dict(body_obj)
    payload["context"] = ctx
    encoded = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    path = f"/youtubei/v1/{endpoint}?key={api_key}&prettyPrint=false"

    own_conn = conn is None
    if own_conn:
        conn = http.client.HTTPSConnection(HOST, timeout=HTTP_TIMEOUT_S)
    try:
        for attempt in range(2):
            try:
                conn.request("POST", path, body=encoded, headers=headers)
                resp = conn.getresponse()
                if resp.status >= 400:
                    resp.read()
                    raise HttpStatusError(resp.status)
                raw = _read_bounded_stream(resp, MAX_API_BYTES)
                return json.loads(raw.decode("utf-8"))
            except (http.client.RemoteDisconnected, http.client.CannotSendRequest):
                conn.close()
                if attempt == 1:
                    raise NetworkError("connection_reset")
                conn.connect()
    except (OSError, http.client.HTTPException) as exc:
        raise NetworkError(str(exc)) from exc
    finally:
        if own_conn:
            conn.close()


def _norm(text):
    if not text:
        return ""
    s = unicodedata.normalize("NFKC", str(text))
    s = s.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    return re.sub(r"\s+", " ", s).strip().lower()


def _meta_cache_key(title, artist, album):
    return "\x1f".join((_norm(title), _norm(artist), _norm(album)))


def _walk_list_items(obj, out, limit=25):
    if len(out) >= limit:
        return
    if isinstance(obj, dict):
        item = obj.get("musicResponsiveListItemRenderer")
        if isinstance(item, dict):
            out.append(item)
            if len(out) >= limit:
                return
        for v in obj.values():
            _walk_list_items(v, out, limit)
            if len(out) >= limit:
                return
    elif isinstance(obj, list):
        for v in obj:
            _walk_list_items(v, out, limit)
            if len(out) >= limit:
                return


def _item_fields(item):
    vid = ""
    pdata = item.get("playlistItemData")
    if isinstance(pdata, dict):
        vid = str(pdata.get("videoId", ""))
    if not vid:
        nav = item.get("overlay", {}).get("musicItemThumbnailOverlayRenderer", {}).get("content", {}).get("musicPlayButtonRenderer", {}).get("playNavigationEndpoint", {})
        if isinstance(nav, dict):
            vid = str(nav.get("watchEndpoint", {}).get("videoId", ""))

    cols = []
    for col in item.get("flexColumns", []):
        runs = col.get("musicResponsiveListItemFlexColumnRenderer", {}).get("text", {}).get("runs", [])
        cols.append("".join(str(r.get("text", "")) for r in runs if isinstance(r, dict)))
    return vid, cols


def _score_candidate(cols, norm_title, norm_artist, norm_album):
    if not cols:
        return -1
    c_title = _norm(cols[0])
    c_rest = _norm(" ".join(cols[1:]))
    if not c_title:
        return -1

    score = 0
    if c_title == norm_title:
        score += 100
    elif norm_title in c_title or c_title in norm_title:
        score += 40
    else:
        return -1

    if norm_artist:
        if norm_artist in c_rest:
            score += 60
        else:
            first_artist = re.split(r"[,&]|\s+feat\.?\s+", norm_artist)[0].strip()
            if first_artist and first_artist in c_rest:
                score += 35
            else:
                return -1

    if norm_album and norm_album in c_rest:
        score += 30
    return score


def _best_matching_video_id(items, title, artist, album):
    norm_title = _norm(title)
    norm_artist = _norm(artist)
    norm_album = _norm(album)
    if not norm_title:
        return ""

    best_vid = ""
    best_score = -1
    for item in items:
        vid, cols = _item_fields(item)
        if not VIDEO_ID_RE.fullmatch(vid):
            continue
        score = _score_candidate(cols, norm_title, norm_artist, norm_album)
        if score > best_score:
            best_score = score
            best_vid = vid
    return best_vid


def _resolve_video_id(cfg, cookies, title, artist, album, conn=None):
    cache_key = _meta_cache_key(title, artist, album)
    cached = _load_tracks_cache().get(cache_key, "")
    if cached:
        return cached

    query = " ".join(part for part in (title.strip(), artist.strip()) if part)[:200]
    if query:
        for params in (SONGS_SEARCH_PARAMS, None):
            body = {"query": query}
            if params:
                body["params"] = params
            sr = _innertube_post("search", cfg, cookies, body, conn=conn)
            search_items = []
            _walk_list_items(sr, search_items, limit=15)
            del sr
            vid = _best_matching_video_id(search_items, title, artist, album)
            if vid:
                _save_track_cache_entry(cache_key, vid)
                return vid

    try:
        hist = _innertube_post("browse", cfg, cookies, {"browseId": "FEmusic_history"}, conn=conn)
        hist_items = []
        _walk_list_items(hist, hist_items, limit=20)
        del hist
        vid = _best_matching_video_id(hist_items, title, artist, album)
        if vid:
            _save_track_cache_entry(cache_key, vid)
            return vid
    except (OSError, ValueError, HttpStatusError, NetworkError):
        pass

    return ""


def _extract_like_renderer(obj, video_id):
    if isinstance(obj, dict):
        renderer = obj.get("likeButtonRenderer")
        if isinstance(renderer, dict):
            target = renderer.get("target")
            if isinstance(target, dict) and target.get("videoId") == video_id:
                return renderer
        for v in obj.values():
            found = _extract_like_renderer(v, video_id)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for item in obj:
            found = _extract_like_renderer(item, video_id)
            if found is not None:
                return found
    return None


def _get_status(cfg, cookies, video_id, conn=None):
    resp = _innertube_post("next", cfg, cookies, {"videoId": video_id}, conn=conn)
    overlays = resp.get("playerOverlays") if isinstance(resp, dict) else None
    renderer = _extract_like_renderer(overlays, video_id) if overlays else None
    if not renderer:
        renderer = _extract_like_renderer(resp, video_id)
    del resp
    if not renderer:
        raise ValueError("Missing like status in response")

    dislike_nav = renderer.get("dislikeNavigationEndpoint")
    if isinstance(dislike_nav, dict) and "modalEndpoint" in dislike_nav:
        raise PermissionError("not_signed_in")

    raw_status = str(renderer.get("likeStatus", "INDIFFERENT")).upper()
    if raw_status not in ("LIKE", "DISLIKE", "INDIFFERENT"):
        raw_status = "INDIFFERENT"
    return {
        "ok": True,
        "videoId": video_id,
        "likeStatus": raw_status,
        "liked": raw_status == "LIKE",
    }


def _set_like(cfg, cookies, video_id, liked, conn=None):
    endpoint = "like/like" if liked else "like/removelike"
    resp = _innertube_post(endpoint, cfg, cookies, {"target": {"videoId": video_id}}, conn=conn)
    if isinstance(resp, dict) and "error" in resp:
        raise ValueError("YouTube Music rejected like action")
    return {
        "ok": True,
        "videoId": video_id,
        "likeStatus": "LIKE" if liked else "INDIFFERENT",
        "liked": liked,
    }


def _execute(action, target, artist, album, cookies, cfg, conn=None):
    is_meta = action.endswith("-by-meta")
    if is_meta:
        video_id = _resolve_video_id(cfg, cookies, target, artist, album, conn=conn)
        if not video_id:
            return {"ok": False, "error": "track_not_found", "liked": False}
        base_action = action[:-len("-by-meta")]
    else:
        video_id = target
        base_action = action

    if base_action == "status":
        return _get_status(cfg, cookies, video_id, conn=conn)
    return _set_like(cfg, cookies, video_id, base_action == "like", conn=conn)


def run(action, target, artist="", album=""):
    is_meta = action in ("status-by-meta", "like-by-meta", "unlike-by-meta")
    if action not in ("status", "like", "unlike") and not is_meta:
        return {"ok": False, "error": "invalid_action", "liked": False}

    if not is_meta and not VIDEO_ID_RE.fullmatch(target):
        return {"ok": False, "error": "invalid_video_id", "liked": False}
    if is_meta and not str(target).strip():
        return {"ok": False, "error": "missing_track_metadata", "liked": False}

    cookies = _find_cookies()
    if not cookies:
        return {"ok": False, "error": "not_signed_in", "liked": False}

    conn = http.client.HTTPSConnection(HOST, timeout=HTTP_TIMEOUT_S)
    try:
        cfg = _get_ytcfg(cookies, conn=conn)
        if not cfg.get("LOGGED_IN"):
            return {"ok": False, "error": "not_signed_in", "liked": False}

        try:
            return _execute(action, target, artist, album, cookies, cfg, conn=conn)
        except (HttpStatusError, ValueError):
            cfg = _get_ytcfg(cookies, force_refresh=True, conn=conn)
            if not cfg.get("LOGGED_IN"):
                return {"ok": False, "error": "not_signed_in", "liked": False}
            return _execute(action, target, artist, album, cookies, cfg, conn=conn)
    finally:
        conn.close()


if __name__ == "__main__":
    signal.alarm(14)
    try:
        argc = len(sys.argv)
        if argc == 3:
            result = run(sys.argv[1], sys.argv[2])
        elif argc == 5 and sys.argv[1] in ("status-by-meta", "like-by-meta", "unlike-by-meta"):
            result = run(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4])
        else:
            result = {"ok": False, "error": "invalid_args", "liked": False}
    except PermissionError as exc:
        result = {"ok": False, "error": str(exc) or "not_signed_in", "liked": False}
    except (HttpStatusError, NetworkError):
        result = {"ok": False, "error": "network_error", "liked": False}
    except (OSError, ValueError, sqlite3.Error, json.JSONDecodeError):
        result = {"ok": False, "error": "request_failed", "liked": False}
    _out(result)
