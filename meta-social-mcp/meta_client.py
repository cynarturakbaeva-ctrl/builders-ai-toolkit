#!/data/data/com.termux/files/usr/bin/python3
"""
Meta Social Client (Threads API v1.0 + Instagram API with Instagram Login v22.0)
Handles:
- Secure token storage (0600), OAuth 2.0 code exchange, 60-day long-lived exchange & auto-refresh
- Local MP4/image temporary HTTPS upload (for Meta server media ingestion) + FFmpeg IG-safe pre-check
- Threads: profile, publish text/image/video, multi-post thread chains, list posts, replies, insights, keyword search
- Instagram: profile, publish Reels/photos, list media, comments & replies, DMs read/reply, insights
- Threads Web Client Finder via Chrome CDP fallback (when API keyword_search awaits Meta App Review)
"""

import json
import os
import shutil
import subprocess
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests

BASE_DIR = Path(__file__).resolve().parent
CREDS_FILE = BASE_DIR / "credentials.json"

THREADS_GRAPH = "https://graph.threads.net/v1.0"
THREADS_OAUTH_BASE = "https://graph.threads.net"
THREADS_AUTH_URL = "https://www.threads.net/oauth/authorize"

IG_API_VERSION = "v22.0"
IG_GRAPH = f"https://graph.instagram.com/{IG_API_VERSION}"
IG_GRAPH_ROOT = "https://graph.instagram.com"
IG_AUTH_URL = "https://www.instagram.com/oauth/authorize"
IG_TOKEN_URL = "https://api.instagram.com/oauth/access_token"

THREADS_SCOPES = [
    "threads_basic",
    "threads_content_publish",
    "threads_manage_replies",
    "threads_read_replies",
    "threads_manage_insights",
    "threads_keyword_search",
]

IG_SCOPES = [
    "instagram_business_basic",
    "instagram_business_content_publish",
    "instagram_business_manage_comments",
    "instagram_business_manage_messages",
]


def _default_creds() -> Dict[str, Any]:
    return {
        "threads": {
            "app_id": "",
            "app_secret": "",
            "redirect_uri": "https://localhost/",
            "access_token": "",
            "user_id": "",
            "username": "",
            "expires_at": 0,
        },
        "instagram": {
            "app_id": "",
            "app_secret": "",
            "redirect_uri": "https://localhost/",
            "access_token": "",
            "user_id": "",
            "username": "",
            "expires_at": 0,
        },
    }


def load_creds() -> Dict[str, Any]:
    data = _default_creds()
    if CREDS_FILE.exists():
        try:
            saved = json.loads(CREDS_FILE.read_text(encoding="utf-8"))
            for section in ("threads", "instagram"):
                if isinstance(saved.get(section), dict):
                    data[section].update(saved[section])
        except Exception:
            pass
    return data


def save_creds(data: Dict[str, Any]) -> None:
    CREDS_FILE.parent.mkdir(parents=True, exist_ok=True)
    CREDS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.chmod(CREDS_FILE, 0o600)


def update_section_creds(platform: str, updates: Dict[str, Any]) -> Dict[str, Any]:
    if platform not in ("threads", "instagram"):
        raise ValueError("platform must be 'threads' or 'instagram'")
    creds = load_creds()
    for k, v in updates.items():
        if v is not None:
            creds[platform][k] = v
    save_creds(creds)
    return creds[platform]


def _api_request(
    method: str,
    url: str,
    params: Optional[Dict[str, Any]] = None,
    data: Optional[Dict[str, Any]] = None,
    json_body: Optional[Dict[str, Any]] = None,
    timeout: int = 60,
) -> Dict[str, Any]:
    resp = requests.request(
        method=method,
        url=url,
        params=params,
        data=data,
        json=json_body,
        timeout=timeout,
    )
    try:
        payload = resp.json()
    except Exception:
        payload = {"raw_text": resp.text[:500]}
    if resp.status_code >= 400 or (isinstance(payload, dict) and "error" in payload):
        err = payload.get("error") if isinstance(payload, dict) else payload
        raise RuntimeError(f"Meta API error ({resp.status_code}) on {url}: {json.dumps(err, ensure_ascii=False)}")
    return payload


def _maybe_refresh_token(platform: str) -> str:
    creds = load_creds()
    sec = creds[platform]
    token = (sec.get("access_token") or "").strip()
    if not token:
        raise RuntimeError(f"{platform.title()} access token is not configured. Run meta_save_tokens or meta_oauth_url first.")

    expires_at = float(sec.get("expires_at") or 0)
    now = time.time()
    # Auto-refresh if within 7 days of expiry
    if expires_at > 0 and (expires_at - now) < 7 * 86400:
        try:
            if platform == "threads":
                res = _api_request(
                    "GET",
                    f"{THREADS_OAUTH_BASE}/refresh_access_token",
                    params={"grant_type": "th_refresh_token", "access_token": token},
                )
            else:
                res = _api_request(
                    "GET",
                    f"{IG_GRAPH_ROOT}/refresh_access_token",
                    params={"grant_type": "ig_refresh_token", "access_token": token},
                )
            if res.get("access_token"):
                token = res["access_token"]
                sec["access_token"] = token
                sec["expires_at"] = int(now + int(res.get("expires_in", 5184000)))
                save_creds(creds)
        except Exception:
            pass
    return token


# =====================================================================
# OAuth Helpers
# =====================================================================

def build_oauth_url(platform: str, app_id: Optional[str] = None, redirect_uri: Optional[str] = None) -> Dict[str, Any]:
    creds = load_creds()
    sec = creds[platform]
    cid = (app_id or sec.get("app_id") or "").strip()
    redir = (redirect_uri or sec.get("redirect_uri") or "https://localhost/").strip()
    if not cid:
        raise RuntimeError(f"Missing {platform} app_id. Pass app_id or save it first with meta_save_tokens.")
    if app_id or redirect_uri:
        update_section_creds(platform, {"app_id": cid, "redirect_uri": redir})

    if platform == "threads":
        params = {
            "client_id": cid,
            "redirect_uri": redir,
            "scope": ",".join(THREADS_SCOPES),
            "response_type": "code",
        }
        url = f"{THREADS_AUTH_URL}?{urllib.parse.urlencode(params)}"
    else:
        params = {
            "client_id": cid,
            "redirect_uri": redir,
            "scope": ",".join(IG_SCOPES),
            "response_type": "code",
            "enable_fb_login": "0",
            "force_authentication": "1",
        }
        url = f"{IG_AUTH_URL}?{urllib.parse.urlencode(params)}"
    return {"platform": platform, "oauth_url": url, "redirect_uri": redir}


def extract_code(code_or_url: str) -> str:
    raw = code_or_url.strip()
    if "code=" in raw:
        parsed = urllib.parse.urlparse(raw)
        qs = urllib.parse.parse_qs(parsed.query)
        code = (qs.get("code") or [""])[0]
    else:
        code = raw
    # Meta appends "#_" to redirect codes
    return code.split("#")[0].strip()


def exchange_oauth_code(platform: str, code_or_url: str) -> Dict[str, Any]:
    creds = load_creds()
    sec = creds[platform]
    cid = (sec.get("app_id") or "").strip()
    secret = (sec.get("app_secret") or "").strip()
    redir = (sec.get("redirect_uri") or "https://localhost/").strip()
    if not cid or not secret:
        raise RuntimeError(f"{platform} app_id and app_secret must be saved before exchanging OAuth code.")
    code = extract_code(code_or_url)
    if not code:
        raise RuntimeError("Could not extract authorization code from input.")

    if platform == "threads":
        short_res = _api_request(
            "POST",
            f"{THREADS_OAUTH_BASE}/oauth/access_token",
            data={
                "client_id": cid,
                "client_secret": secret,
                "grant_type": "authorization_code",
                "redirect_uri": redir,
                "code": code,
            },
        )
        short_token = short_res["access_token"]
        long_res = _api_request(
            "GET",
            f"{THREADS_OAUTH_BASE}/access_token",
            params={
                "grant_type": "th_exchange_token",
                "client_secret": secret,
                "access_token": short_token,
            },
        )
        token = long_res.get("access_token") or short_token
        expires_in = int(long_res.get("expires_in", 5184000))
        update_section_creds("threads", {
            "access_token": token,
            "user_id": str(short_res.get("user_id") or ""),
            "expires_at": int(time.time() + expires_in),
        })
        prof = threads_profile()
        return {"ok": True, "platform": "threads", "expires_in_days": round(expires_in / 86400, 1), "profile": prof}
    else:
        short_res = _api_request(
            "POST",
            IG_TOKEN_URL,
            data={
                "client_id": cid,
                "client_secret": secret,
                "grant_type": "authorization_code",
                "redirect_uri": redir,
                "code": code,
            },
        )
        short_token = short_res["access_token"]
        long_res = _api_request(
            "GET",
            f"{IG_GRAPH_ROOT}/access_token",
            params={
                "grant_type": "ig_exchange_token",
                "client_secret": secret,
                "access_token": short_token,
            },
        )
        token = long_res.get("access_token") or short_token
        expires_in = int(long_res.get("expires_in", 5184000))
        update_section_creds("instagram", {
            "access_token": token,
            "user_id": str(short_res.get("user_id") or ""),
            "expires_at": int(time.time() + expires_in),
        })
        prof = ig_profile()
        return {"ok": True, "platform": "instagram", "expires_in_days": round(expires_in / 86400, 1), "profile": prof}


# =====================================================================
# Local Media -> Public HTTPS Temporary Relay (for Meta ingestion)
# =====================================================================

def _probe_video(path: str) -> Dict[str, Any]:
    try:
        out = subprocess.check_output(
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=width,height,codec_name,pix_fmt",
                "-of", "json", path,
            ],
            text=True,
            timeout=20,
        )
        info = json.loads(out)
        streams = info.get("streams") or []
        return streams[0] if streams else {}
    except Exception:
        return {}


def prepare_social_video(local_path: str, max_width: int = 1080) -> str:
    """Ensure local MP4 meets Instagram/Threads strict H.264/yuv420p/1080p spec without mutating original."""
    p = Path(local_path)
    if not p.exists():
        raise FileNotFoundError(f"Video file not found: {local_path}")
    info = _probe_video(str(p))
    w = int(info.get("width") or 0)
    codec = info.get("codec_name") or ""
    pix = info.get("pix_fmt") or ""
    size_mb = p.stat().st_size / (1024 * 1024)

    # Instagram Reels max width is 1920 and recommended 1080x1920, <=100MB for fast fetch
    if w <= max_width and codec == "h264" and pix == "yuv420p" and size_mb <= 95:
        return str(p)

    tmp_dir = Path(os.environ.get("TMPDIR") or "/data/data/com.termux/files/usr/tmp")
    out_path = tmp_dir / f"{p.stem}_social1080.mp4"
    scale_filter = f"scale={max_width}:-2:flags=lanczos" if w > max_width else "scale=trunc(iw/2)*2:trunc(ih/2)*2"
    cmd = [
        "ffmpeg", "-y", "-i", str(p),
        "-vf", scale_filter,
        "-c:v", "libx264", "-preset", "fast", "-crf", "19", "-pix_fmt", "yuv420p",
        "-r", "30", "-c:a", "aac", "-ar", "44100", "-b:a", "128k",
        "-movflags", "+faststart",
        str(out_path),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)
    return str(out_path)


def upload_temp_https(local_path: str) -> str:
    """
    Upload local image/video to a temporary 1-hour public HTTPS endpoint so Meta's servers can fetch it.
    Tries litterbox.catbox.moe (1h expiry, up to 1GB) first, then tmpfiles.org fallback.
    """
    p = Path(local_path)
    if not p.exists():
        raise FileNotFoundError(f"File not found: {local_path}")

    errors = []
    # 1. Litterbox (1h temporary direct HTTPS URL)
    try:
        with open(p, "rb") as f:
            resp = requests.post(
                "https://litterbox.catbox.moe/resources/internals/api.php",
                data={"reqtype": "fileupload", "time": "1h"},
                files={"fileToUpload": (p.name, f)},
                timeout=300,
            )
        url = resp.text.strip()
        if resp.status_code == 200 and url.startswith("https://"):
            return url
        errors.append(f"litterbox: HTTP {resp.status_code} {url[:120]}")
    except Exception as e:
        errors.append(f"litterbox: {e}")

    # 2. tmpfiles.org fallback
    try:
        with open(p, "rb") as f:
            resp = requests.post(
                "https://tmpfiles.org/api/v1/upload",
                files={"file": (p.name, f)},
                timeout=300,
            )
        j = resp.json()
        raw_url = (j.get("data") or {}).get("url", "")
        if raw_url:
            direct = raw_url.replace("http://tmpfiles.org/", "https://tmpfiles.org/dl/").replace("https://tmpfiles.org/", "https://tmpfiles.org/dl/")
            return direct
        errors.append(f"tmpfiles: {j}")
    except Exception as e:
        errors.append(f"tmpfiles: {e}")

    raise RuntimeError(f"Failed to upload temporary HTTPS media: {'; '.join(errors)}")


# =====================================================================
# THREADS API (graph.threads.net/v1.0)
# =====================================================================

def threads_profile() -> Dict[str, Any]:
    token = _maybe_refresh_token("threads")
    res = _api_request(
        "GET",
        f"{THREADS_GRAPH}/me",
        params={
            "fields": "id,username,name,threads_profile_picture_url,threads_biography",
            "access_token": token,
        },
    )
    if res.get("id"):
        update_section_creds("threads", {"user_id": str(res["id"]), "username": res.get("username") or ""})
    return res


def _threads_user_id() -> str:
    creds = load_creds()["threads"]
    if creds.get("user_id"):
        return str(creds["user_id"])
    prof = threads_profile()
    return str(prof["id"])


def _wait_threads_container(container_id: str, token: str, max_wait_s: int = 180) -> Dict[str, Any]:
    deadline = time.time() + max_wait_s
    last = {}
    while time.time() < deadline:
        last = _api_request(
            "GET",
            f"{THREADS_GRAPH}/{container_id}",
            params={"fields": "status,error_message", "access_token": token},
        )
        st = (last.get("status") or "").upper()
        if st in ("FINISHED", "PUBLISHED"):
            return last
        if st in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Threads container {container_id} failed: {last}")
        time.sleep(4)
    raise RuntimeError(f"Threads container {container_id} timed out after {max_wait_s}s: {last}")


def threads_publish(
    text: str,
    media_type: str = "TEXT",
    media_url: Optional[str] = None,
    local_path: Optional[str] = None,
    reply_to_id: Optional[str] = None,
    topic_tag: Optional[str] = None,
) -> Dict[str, Any]:
    token = _maybe_refresh_token("threads")
    uid = _threads_user_id()
    mtype = media_type.upper()

    if local_path and not media_url:
        path_to_upload = prepare_social_video(local_path, max_width=1080) if mtype == "VIDEO" else local_path
        media_url = upload_temp_https(path_to_upload)

    payload: Dict[str, Any] = {
        "media_type": mtype,
        "text": text,
        "access_token": token,
    }
    if mtype == "IMAGE":
        if not media_url:
            raise ValueError("IMAGE post requires media_url or local_path")
        payload["image_url"] = media_url
    elif mtype == "VIDEO":
        if not media_url:
            raise ValueError("VIDEO post requires media_url or local_path")
        payload["video_url"] = media_url
    if reply_to_id:
        payload["reply_to_id"] = str(reply_to_id)
    if topic_tag:
        payload["topic_tag"] = topic_tag.strip()

    created = _api_request("POST", f"{THREADS_GRAPH}/{uid}/threads", data=payload)
    creation_id = created["id"]

    if mtype in ("VIDEO", "IMAGE"):
        _wait_threads_container(creation_id, token, max_wait_s=240 if mtype == "VIDEO" else 60)
    else:
        time.sleep(1.5)

    pub = _api_request(
        "POST",
        f"{THREADS_GRAPH}/{uid}/threads_publish",
        data={"creation_id": creation_id, "access_token": token},
    )
    post_id = pub["id"]
    details = _api_request(
        "GET",
        f"{THREADS_GRAPH}/{post_id}",
        params={"fields": "id,text,media_type,permalink,timestamp,username", "access_token": token},
    )
    return {"ok": True, "post_id": post_id, "permalink": details.get("permalink"), "details": details}


def threads_publish_chain(
    posts: List[str],
    first_media_type: str = "TEXT",
    first_media_url: Optional[str] = None,
    first_local_path: Optional[str] = None,
    topic_tag: Optional[str] = None,
) -> Dict[str, Any]:
    if not posts:
        raise ValueError("posts list cannot be empty")
    published = []
    parent_id = None
    for idx, txt in enumerate(posts):
        if idx == 0:
            res = threads_publish(
                text=txt,
                media_type=first_media_type,
                media_url=first_media_url,
                local_path=first_local_path,
                topic_tag=topic_tag,
            )
        else:
            res = threads_publish(text=txt, media_type="TEXT", reply_to_id=parent_id)
        parent_id = res["post_id"]
        published.append(res)
        if idx + 1 < len(posts):
            time.sleep(2)
    return {"ok": True, "count": len(published), "root_permalink": published[0].get("permalink"), "posts": published}


def threads_list_posts(limit: int = 15) -> Dict[str, Any]:
    token = _maybe_refresh_token("threads")
    uid = _threads_user_id()
    res = _api_request(
        "GET",
        f"{THREADS_GRAPH}/{uid}/threads",
        params={
            "fields": "id,text,media_type,permalink,timestamp,username,is_quote_post",
            "limit": max(1, min(50, int(limit))),
            "access_token": token,
        },
    )
    return {"count": len(res.get("data") or []), "posts": res.get("data") or []}


def threads_get_replies(post_id: str, limit: int = 25) -> Dict[str, Any]:
    token = _maybe_refresh_token("threads")
    res = _api_request(
        "GET",
        f"{THREADS_GRAPH}/{post_id}/replies",
        params={
            "fields": "id,text,username,timestamp,permalink,has_replies,hide_status",
            "limit": max(1, min(50, int(limit))),
            "access_token": token,
        },
    )
    return {"post_id": post_id, "count": len(res.get("data") or []), "replies": res.get("data") or []}


def threads_insights(post_id: Optional[str] = None) -> Dict[str, Any]:
    token = _maybe_refresh_token("threads")
    if post_id:
        res = _api_request(
            "GET",
            f"{THREADS_GRAPH}/{post_id}/insights",
            params={"metric": "views,likes,replies,reposts,quotes,shares", "access_token": token},
        )
        return {"scope": "post", "post_id": post_id, "metrics": res.get("data") or []}
    uid = _threads_user_id()
    res = _api_request(
        "GET",
        f"{THREADS_GRAPH}/{uid}/threads_insights",
        params={"metric": "views,likes,replies,reposts,quotes,followers_count", "access_token": token},
    )
    return {"scope": "account", "user_id": uid, "metrics": res.get("data") or []}


def threads_keyword_search(query: str, search_type: str = "RECENT", limit: int = 25) -> Dict[str, Any]:
    token = _maybe_refresh_token("threads")
    res = _api_request(
        "GET",
        f"{THREADS_GRAPH}/threads_keyword_search",
        params={
            "q": query,
            "search_type": search_type.upper(),
            "fields": "id,text,media_type,permalink,timestamp,username,has_replies",
            "limit": max(1, min(50, int(limit))),
            "access_token": token,
        },
    )
    return {"source": "threads_api", "query": query, "count": len(res.get("data") or []), "results": res.get("data") or []}


def threads_web_search_cdp(query: str, limit: int = 15) -> Dict[str, Any]:
    """
    Search public Threads posts via logged-in Android Chrome CDP (bypasses App Review wait for keyword_search).
    Requires Chrome open with `adb forward tcp:9222 localabstract:chrome_devtools_remote`.
    """
    cdp_script = Path("/data/data/com.termux/files/home/android-control-mcp/chrome_cdp.py")
    if not cdp_script.exists():
        raise RuntimeError("chrome_cdp.py not found")
    enc_q = urllib.parse.quote(query)
    search_url = f"https://www.threads.com/search?q={enc_q}&serp_type=recent"

    subprocess.run(["python3", str(cdp_script), "open", search_url], check=True, capture_output=True, text=True, timeout=20)
    time.sleep(4)

    js = f"""
    (() => {{
      const posts = [];
      const seen = new Set();
      const links = Array.from(document.querySelectorAll('a[href*="/post/"]'));
      for (const a of links) {{
        const href = a.href;
        if (seen.has(href)) continue;
        seen.add(href);
        const card = a.closest('div[data-pressable-container="true"]') || a.closest('article') || a.parentElement?.parentElement?.parentElement;
        const txt = (card ? card.innerText : a.innerText || '').trim();
        const m = href.match(/threads\\.(?:net|com)\\/@([^/]+)\\/post\\/([^/?]+)/);
        posts.push({{
          username: m ? m[1] : '',
          post_code: m ? m[2] : '',
          permalink: href,
          text: txt.slice(0, 500),
        }});
        if (posts.length >= {int(limit)}) break;
      }}
      return posts;
    }})()
    """
    out = subprocess.check_output(["python3", str(cdp_script), "eval", js], text=True, timeout=25)
    try:
        parsed = json.loads(out)
        val = parsed.get("value") if isinstance(parsed, dict) and "value" in parsed else parsed
    except Exception:
        val = []
    return {"source": "chrome_cdp_web", "query": query, "url": search_url, "count": len(val or []), "results": val or []}


# =====================================================================
# INSTAGRAM API WITH INSTAGRAM LOGIN (graph.instagram.com/v22.0)
# =====================================================================

def ig_profile() -> Dict[str, Any]:
    token = _maybe_refresh_token("instagram")
    res = _api_request(
        "GET",
        f"{IG_GRAPH}/me",
        params={
            "fields": "id,user_id,username,name,account_type,followers_count,follows_count,media_count,biography",
            "access_token": token,
        },
    )
    uid = str(res.get("user_id") or res.get("id") or "")
    if uid:
        update_section_creds("instagram", {"user_id": uid, "username": res.get("username") or ""})
    return res


def _ig_user_id() -> str:
    creds = load_creds()["instagram"]
    if creds.get("user_id"):
        return str(creds["user_id"])
    prof = ig_profile()
    return str(prof.get("user_id") or prof["id"])


def _wait_ig_container(container_id: str, token: str, max_wait_s: int = 240) -> Dict[str, Any]:
    deadline = time.time() + max_wait_s
    last = {}
    while time.time() < deadline:
        last = _api_request(
            "GET",
            f"{IG_GRAPH}/{container_id}",
            params={"fields": "status_code,status", "access_token": token},
        )
        st = (last.get("status_code") or "").upper()
        if st in ("FINISHED", "PUBLISHED"):
            return last
        if st in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram container {container_id} failed: {last}")
        time.sleep(5)
    raise RuntimeError(f"Instagram container {container_id} timed out after {max_wait_s}s: {last}")


def ig_publish_reel(
    caption: str,
    video_url: Optional[str] = None,
    local_path: Optional[str] = None,
    share_to_feed: bool = True,
    thumb_offset_ms: int = 0,
) -> Dict[str, Any]:
    token = _maybe_refresh_token("instagram")
    uid = _ig_user_id()

    if local_path and not video_url:
        ready_path = prepare_social_video(local_path, max_width=1080)
        video_url = upload_temp_https(ready_path)
    if not video_url:
        raise ValueError("ig_publish_reel requires either video_url or local_path")

    payload: Dict[str, Any] = {
        "media_type": "REELS",
        "video_url": video_url,
        "caption": caption,
        "share_to_feed": "true" if share_to_feed else "false",
        "access_token": token,
    }
    if thumb_offset_ms > 0:
        payload["thumb_offset"] = str(int(thumb_offset_ms))

    created = _api_request("POST", f"{IG_GRAPH}/{uid}/media", data=payload)
    creation_id = created["id"]
    _wait_ig_container(creation_id, token, max_wait_s=300)

    pub = _api_request(
        "POST",
        f"{IG_GRAPH}/{uid}/media_publish",
        data={"creation_id": creation_id, "access_token": token},
    )
    media_id = pub["id"]
    details = _api_request(
        "GET",
        f"{IG_GRAPH}/{media_id}",
        params={"fields": "id,caption,media_type,permalink,timestamp,shortcode", "access_token": token},
    )
    return {"ok": True, "media_id": media_id, "permalink": details.get("permalink"), "details": details}


def ig_publish_photo(caption: str, image_url: Optional[str] = None, local_path: Optional[str] = None) -> Dict[str, Any]:
    token = _maybe_refresh_token("instagram")
    uid = _ig_user_id()
    if local_path and not image_url:
        image_url = upload_temp_https(local_path)
    if not image_url:
        raise ValueError("ig_publish_photo requires image_url or local_path")

    created = _api_request(
        "POST",
        f"{IG_GRAPH}/{uid}/media",
        data={"image_url": image_url, "caption": caption, "access_token": token},
    )
    creation_id = created["id"]
    _wait_ig_container(creation_id, token, max_wait_s=90)

    pub = _api_request(
        "POST",
        f"{IG_GRAPH}/{uid}/media_publish",
        data={"creation_id": creation_id, "access_token": token},
    )
    media_id = pub["id"]
    details = _api_request(
        "GET",
        f"{IG_GRAPH}/{media_id}",
        params={"fields": "id,caption,media_type,permalink,timestamp", "access_token": token},
    )
    return {"ok": True, "media_id": media_id, "permalink": details.get("permalink"), "details": details}


def ig_list_media(limit: int = 15) -> Dict[str, Any]:
    token = _maybe_refresh_token("instagram")
    uid = _ig_user_id()
    res = _api_request(
        "GET",
        f"{IG_GRAPH}/{uid}/media",
        params={
            "fields": "id,caption,media_type,media_product_type,permalink,timestamp,like_count,comments_count",
            "limit": max(1, min(50, int(limit))),
            "access_token": token,
        },
    )
    return {"count": len(res.get("data") or []), "media": res.get("data") or []}


def ig_get_comments(media_id: str, limit: int = 25) -> Dict[str, Any]:
    token = _maybe_refresh_token("instagram")
    res = _api_request(
        "GET",
        f"{IG_GRAPH}/{media_id}/comments",
        params={
            "fields": "id,text,username,timestamp,like_count",
            "limit": max(1, min(50, int(limit))),
            "access_token": token,
        },
    )
    return {"media_id": media_id, "count": len(res.get("data") or []), "comments": res.get("data") or []}


def ig_reply_comment(comment_id: str, message: str) -> Dict[str, Any]:
    token = _maybe_refresh_token("instagram")
    res = _api_request(
        "POST",
        f"{IG_GRAPH}/{comment_id}/replies",
        data={"message": message, "access_token": token},
    )
    return {"ok": True, "reply_id": res.get("id")}


def ig_get_dms(limit: int = 15) -> Dict[str, Any]:
    token = _maybe_refresh_token("instagram")
    uid = _ig_user_id()
    res = _api_request(
        "GET",
        f"{IG_GRAPH}/{uid}/conversations",
        params={
            "platform": "instagram",
            "fields": "id,updated_time,participants,messages.limit(5){id,from,message,created_time}",
            "limit": max(1, min(25, int(limit))),
            "access_token": token,
        },
    )
    return {"count": len(res.get("data") or []), "conversations": res.get("data") or []}


def ig_send_dm(recipient_id: str, text: str) -> Dict[str, Any]:
    token = _maybe_refresh_token("instagram")
    uid = _ig_user_id()
    res = _api_request(
        "POST",
        f"{IG_GRAPH}/{uid}/messages",
        params={"access_token": token},
        json_body={"recipient": {"id": str(recipient_id)}, "message": {"text": text}},
    )
    return {"ok": True, "result": res}


def ig_insights(media_id: Optional[str] = None) -> Dict[str, Any]:
    token = _maybe_refresh_token("instagram")
    if media_id:
        res = _api_request(
            "GET",
            f"{IG_GRAPH}/{media_id}/insights",
            params={"metric": "views,reach,likes,comments,shares,saved,total_interactions", "access_token": token},
        )
        return {"scope": "media", "media_id": media_id, "metrics": res.get("data") or []}
    uid = _ig_user_id()
    res = _api_request(
        "GET",
        f"{IG_GRAPH}/{uid}/insights",
        params={"metric": "reach,views,profile_views,follower_count", "period": "day", "access_token": token},
    )
    return {"scope": "account", "user_id": uid, "metrics": res.get("data") or []}


def auth_status() -> Dict[str, Any]:
    creds = load_creds()
    out: Dict[str, Any] = {}
    for platform, fn in (("threads", threads_profile), ("instagram", ig_profile)):
        sec = creds[platform]
        has_token = bool((sec.get("access_token") or "").strip())
        item: Dict[str, Any] = {
            "configured_app_id": bool(sec.get("app_id")),
            "has_token": has_token,
            "username": sec.get("username") or "",
            "user_id": sec.get("user_id") or "",
        }
        if has_token:
            try:
                prof = fn()
                item["connected"] = True
                item["profile"] = prof
            except Exception as e:
                item["connected"] = False
                item["error"] = str(e)
        else:
            item["connected"] = False
        out[platform] = item
    return out
