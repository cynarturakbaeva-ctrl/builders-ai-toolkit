#!/data/data/com.termux/files/usr/bin/python3
"""
Shared Google OAuth 2.0 + YouTube Data API v3 / Analytics API v2 client.
Zero external dependencies beyond `requests` (standard in Termux).
"""

import base64
import glob
import hashlib
import json
import os
import re
import secrets
import shutil
import time
import urllib.parse
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

import requests

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CLIENT_SECRET_PATH = os.path.join(BASE_DIR, "client_secret.json")
TOKEN_PATH = os.path.join(BASE_DIR, "token.json")
API_KEY_PATH = os.path.join(BASE_DIR, "api_key.txt")
PENDING_AUTH_PATH = os.path.join(BASE_DIR, "pending_auth.json")

SCOPES = [
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.force-ssl",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]

YT_DATA_BASE = "https://www.googleapis.com/youtube/v3"
YT_UPLOAD_BASE = "https://www.googleapis.com/upload/youtube/v3"
YT_ANALYTICS_BASE = "https://youtubeanalytics.googleapis.com/v2"
GOOGLE_AUTH_URI = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"


def _chmod_600(path: str) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def save_json_secret(path: str, data: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    _chmod_600(tmp)
    os.replace(tmp, path)
    _chmod_600(path)


def auto_import_client_secret() -> Optional[str]:
    """If client_secret.json is missing, auto-import newest client_secret*.json from /sdcard/Download."""
    if os.path.isfile(CLIENT_SECRET_PATH):
        return CLIENT_SECRET_PATH

    search_dirs = [
        "/sdcard/Download",
        os.path.expanduser("~/storage/downloads"),
        os.path.expanduser("~"),
    ]
    candidates: List[str] = []
    for d in search_dirs:
        if not os.path.isdir(d):
            continue
        for pat in ("client_secret*.json", "*oauth*client*.json", "*googleusercontent*.json"):
            candidates.extend(glob.glob(os.path.join(d, pat)))

    valid: List[Tuple[float, str]] = []
    for path in set(candidates):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and ("installed" in data or "web" in data):
                valid.append((os.path.getmtime(path), path))
        except Exception:
            continue

    if not valid:
        return None

    valid.sort(reverse=True)
    newest = valid[0][1]
    shutil.copy2(newest, CLIENT_SECRET_PATH)
    _chmod_600(CLIENT_SECRET_PATH)
    return CLIENT_SECRET_PATH


def load_client_config() -> Tuple[Dict[str, Any], str]:
    path = auto_import_client_secret()
    if not path or not os.path.isfile(path):
        raise FileNotFoundError(
            f"client_secret.json табылмады ({CLIENT_SECRET_PATH} және /sdcard/Download/ ішінде жоқ)."
        )
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    if "installed" in raw:
        return raw["installed"], "installed"
    if "web" in raw:
        return raw["web"], "web"
    raise ValueError("client_secret.json форматы дұрыс емес ('installed' немесе 'web' кілті жоқ).")


def load_api_key() -> Optional[str]:
    env_key = os.environ.get("YOUTUBE_API_KEY", "").strip()
    if env_key:
        return env_key
    if os.path.isfile(API_KEY_PATH):
        key = open(API_KEY_PATH, "r", encoding="utf-8").read().strip()
        if key:
            return key
    return None


def load_token() -> Optional[Dict[str, Any]]:
    if not os.path.isfile(TOKEN_PATH):
        return None
    try:
        with open(TOKEN_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def build_pkce_pair() -> Tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def build_auth_url(redirect_uri: str) -> Dict[str, str]:
    cfg, client_type = load_client_config()
    verifier, challenge = build_pkce_pair()
    state = secrets.token_urlsafe(24)
    auth_uri = cfg.get("auth_uri") or GOOGLE_AUTH_URI

    params = {
        "client_id": cfg["client_id"],
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    url = f"{auth_uri}?{urllib.parse.urlencode(params)}"
    pending = {
        "state": state,
        "code_verifier": verifier,
        "redirect_uri": redirect_uri,
        "client_type": client_type,
        "created_at": int(time.time()),
    }
    save_json_secret(PENDING_AUTH_PATH, pending)
    return {"url": url, **pending}


def exchange_code(code_or_url: str, redirect_uri: Optional[str] = None, code_verifier: Optional[str] = None) -> Dict[str, Any]:
    raw = code_or_url.strip()
    code = raw
    if raw.startswith("http://") or raw.startswith("https://") or "code=" in raw:
        parsed = urllib.parse.urlparse(raw)
        qs = urllib.parse.parse_qs(parsed.query)
        if "error" in qs:
            raise RuntimeError(f"Google OAuth қатесі: {qs['error'][0]}")
        if "code" not in qs:
            raise ValueError("Сілтеме ішінде 'code=' параметрі табылмады.")
        code = qs["code"][0]
        if not redirect_uri and parsed.scheme and parsed.netloc:
            redirect_uri = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"

    pending: Dict[str, Any] = {}
    if os.path.isfile(PENDING_AUTH_PATH):
        try:
            pending = json.load(open(PENDING_AUTH_PATH, "r", encoding="utf-8"))
        except Exception:
            pending = {}

    redirect_uri = redirect_uri or pending.get("redirect_uri") or "http://127.0.0.1:8765"
    code_verifier = code_verifier or pending.get("code_verifier")

    cfg, _ = load_client_config()
    token_uri = cfg.get("token_uri") or GOOGLE_TOKEN_URI
    payload: Dict[str, Any] = {
        "client_id": cfg["client_id"],
        "code": code,
        "grant_type": "authorization_code",
        "redirect_uri": redirect_uri,
    }
    if cfg.get("client_secret"):
        payload["client_secret"] = cfg["client_secret"]
    if code_verifier:
        payload["code_verifier"] = code_verifier

    resp = requests.post(token_uri, data=payload, timeout=25)
    if resp.status_code != 200:
        raise RuntimeError(f"Token алмасу қатесі ({resp.status_code}): {resp.text[:500]}")

    tok = resp.json()
    now = int(time.time())
    existing = load_token() or {}
    saved = {
        "access_token": tok["access_token"],
        "refresh_token": tok.get("refresh_token") or existing.get("refresh_token"),
        "token_type": tok.get("token_type", "Bearer"),
        "scope": tok.get("scope", " ".join(SCOPES)),
        "expires_at": now + int(tok.get("expires_in", 3600)),
        "token_uri": token_uri,
        "client_id": cfg["client_id"],
        "client_secret": cfg.get("client_secret", ""),
        "updated_at": now,
    }
    save_json_secret(TOKEN_PATH, saved)
    try:
        if os.path.isfile(PENDING_AUTH_PATH):
            os.remove(PENDING_AUTH_PATH)
    except OSError:
        pass
    return saved


def get_valid_access_token() -> Optional[str]:
    tok = load_token()
    if not tok:
        return None
    now = int(time.time())
    if tok.get("access_token") and int(tok.get("expires_at", 0)) - 120 > now:
        return tok["access_token"]

    refresh_token = tok.get("refresh_token")
    if not refresh_token:
        return tok.get("access_token")

    client_id = tok.get("client_id")
    client_secret = tok.get("client_secret", "")
    token_uri = tok.get("token_uri") or GOOGLE_TOKEN_URI
    if not client_id:
        cfg, _ = load_client_config()
        client_id = cfg["client_id"]
        client_secret = cfg.get("client_secret", "")
        token_uri = cfg.get("token_uri") or GOOGLE_TOKEN_URI

    payload = {
        "client_id": client_id,
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    }
    if client_secret:
        payload["client_secret"] = client_secret

    resp = requests.post(token_uri, data=payload, timeout=20)
    if resp.status_code != 200:
        raise RuntimeError(
            f"OAuth токенін жаңарту сәтсіз ({resp.status_code}): {resp.text[:300]}. "
            f"`python3 ~/youtube-mcp/auth.py` арқылы қайта кіріңіз."
        )

    new_tok = resp.json()
    tok["access_token"] = new_tok["access_token"]
    tok["expires_at"] = now + int(new_tok.get("expires_in", 3600))
    if new_tok.get("refresh_token"):
        tok["refresh_token"] = new_tok["refresh_token"]
    tok["updated_at"] = now
    save_json_secret(TOKEN_PATH, tok)
    return tok["access_token"]


def extract_video_id(val: str) -> str:
    s = (val or "").strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", s):
        return s
    patterns = [
        r"(?:v=|/shorts/|youtu\.be/|/embed/|/live/)([A-Za-z0-9_-]{11})",
    ]
    for p in patterns:
        m = re.search(p, s)
        if m:
            return m.group(1)
    return s


def parse_iso_duration_sec(iso: str) -> int:
    m = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    if not m:
        return 0
    h = int(m.group(1) or 0)
    mi = int(m.group(2) or 0)
    s = int(m.group(3) or 0)
    return h * 3600 + mi * 60 + s


def _raise_api_error(resp: requests.Response, api_name: str) -> None:
    try:
        err = resp.json().get("error", {})
        msg = err.get("message") or resp.text[:400]
        reasons = [e.get("reason", "") for e in (err.get("errors") or [])]
    except Exception:
        msg = resp.text[:400]
        reasons = []
    hint = ""
    if "accessNotConfigured" in reasons or "has not been used" in msg or "is disabled" in msg:
        hint = f" (Google Cloud Console-да {api_name} API қосулы екенін тексеріңіз.)"
    elif resp.status_code == 401:
        hint = " (`python3 ~/youtube-mcp/auth.py` арқылы қайта авторизация жасаңыз.)"
    raise RuntimeError(f"{api_name} қатесі ({resp.status_code}): {msg}{hint}")


def yt_data_request(
    method: str,
    endpoint: str,
    params: Optional[Dict[str, Any]] = None,
    json_body: Optional[Dict[str, Any]] = None,
    require_oauth: bool = False,
    timeout: int = 25,
) -> Dict[str, Any]:
    params = dict(params or {})
    headers: Dict[str, str] = {}
    token = get_valid_access_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    elif not require_oauth:
        api_key = load_api_key()
        if api_key:
            params["key"] = api_key
        else:
            raise RuntimeError(
                "YouTube авторизациясы жоқ. `python3 ~/youtube-mcp/auth.py` арқылы OAuth қосыңыз (немесе `--api-key`)."
            )
    else:
        raise RuntimeError(
            "Бұл әрекетке YouTube OAuth керек. `python3 ~/youtube-mcp/auth.py` арқылы кіріңіз."
        )

    url = f"{YT_DATA_BASE}/{endpoint.lstrip('/')}"
    resp = requests.request(method.upper(), url, params=params, json=json_body, headers=headers, timeout=timeout)
    if resp.status_code >= 400:
        _raise_api_error(resp, "YouTube Data API v3")
    if not resp.content:
        return {"ok": True}
    return resp.json()


def yt_analytics_request(params: Dict[str, Any], timeout: int = 25) -> Dict[str, Any]:
    token = get_valid_access_token()
    if not token:
        raise RuntimeError(
            "YouTube Analytics API үшін OAuth қажет. `python3 ~/youtube-mcp/auth.py` іске қосыңыз."
        )
    headers = {"Authorization": f"Bearer {token}"}
    url = f"{YT_ANALYTICS_BASE}/reports"
    resp = requests.get(url, params=params, headers=headers, timeout=timeout)
    if resp.status_code >= 400:
        _raise_api_error(resp, "YouTube Analytics API v2")
    return resp.json()


def format_analytics_rows(raw: Dict[str, Any]) -> List[Dict[str, Any]]:
    headers = [c["name"] for c in (raw.get("columnHeaders") or [])]
    rows = raw.get("rows") or []
    return [dict(zip(headers, r)) for r in rows]


def default_date_range(days: int = 28, start_date: Optional[str] = None, end_date: Optional[str] = None) -> Tuple[str, str]:
    today = date.today()
    e = end_date or today.isoformat()
    s = start_date or (today - timedelta(days=max(1, int(days)))).isoformat()
    return s, e


def resumable_upload_video(
    file_path: str,
    title: str,
    description: str = "",
    tags: Optional[List[str]] = None,
    category_id: str = "28",
    privacy_status: str = "private",
    made_for_kids: bool = False,
    notify_subscribers: bool = True,
    publish_at: Optional[str] = None,
    default_language: Optional[str] = None,
) -> Dict[str, Any]:
    if not os.path.isfile(file_path):
        raise FileNotFoundError(f"Видео файл табылмады: {file_path}")
    token = get_valid_access_token()
    if not token:
        raise RuntimeError("Видео жүктеу үшін OAuth қажет.")

    file_size = os.path.getsize(file_path)
    metadata: Dict[str, Any] = {
        "snippet": {
            "title": title[:100],
            "description": description,
            "categoryId": str(category_id or "28"),
        },
        "status": {
            "privacyStatus": "private" if publish_at else privacy_status,
            "selfDeclaredMadeForKids": bool(made_for_kids),
            "embeddable": True,
            "publicStatsViewable": True,
        },
    }
    if publish_at:
        metadata["status"]["publishAt"] = publish_at
    if default_language:
        metadata["snippet"]["defaultLanguage"] = default_language
        metadata["snippet"]["defaultAudioLanguage"] = default_language
    if tags:
        metadata["snippet"]["tags"] = [str(t).strip() for t in tags if str(t).strip()]

    init_headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=UTF-8",
        "X-Upload-Content-Length": str(file_size),
        "X-Upload-Content-Type": "video/*",
    }
    init_params = {
        "uploadType": "resumable",
        "part": "snippet,status",
        "notifySubscribers": "true" if notify_subscribers else "false",
    }
    init_resp = requests.post(
        f"{YT_UPLOAD_BASE}/videos",
        params=init_params,
        headers=init_headers,
        json=metadata,
        timeout=30,
    )
    if init_resp.status_code >= 400:
        _raise_api_error(init_resp, "YouTube Upload API")

    upload_url = init_resp.headers.get("Location")
    if not upload_url:
        raise RuntimeError("Resumable upload Location header алынбады.")

    chunk_size = 4 * 1024 * 1024  # 4 MB chunks (RAM-friendly on Android)
    with open(file_path, "rb") as f:
        offset = 0
        while offset < file_size:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            end = offset + len(chunk) - 1
            headers = {
                "Authorization": f"Bearer {token}",
                "Content-Length": str(len(chunk)),
                "Content-Type": "video/*",
                "Content-Range": f"bytes {offset}-{end}/{file_size}",
            }
            resp = requests.put(upload_url, headers=headers, data=chunk, timeout=180)
            if resp.status_code in (200, 201):
                return resp.json()
            elif resp.status_code == 308:
                offset += len(chunk)
                continue
            else:
                _raise_api_error(resp, "YouTube Upload PUT")

    raise RuntimeError("Видео жүктеу аяқталмады (жауап келмеді).")


def upload_thumbnail(video_id: str, image_path: str) -> Dict[str, Any]:
    if not os.path.isfile(image_path):
        raise FileNotFoundError(f"Сурет файлы табылмады: {image_path}")
    token = get_valid_access_token()
    if not token:
        raise RuntimeError("Thumbnail қою үшін OAuth қажет.")
    ext = os.path.splitext(image_path)[1].lower()
    mime = "image/png" if ext == ".png" else "image/jpeg"
    with open(image_path, "rb") as f:
        data = f.read()
    resp = requests.post(
        f"{YT_UPLOAD_BASE}/thumbnails/set",
        params={"videoId": extract_video_id(video_id), "uploadType": "media"},
        headers={"Authorization": f"Bearer {token}", "Content-Type": mime},
        data=data,
        timeout=60,
    )
    if resp.status_code >= 400:
        _raise_api_error(resp, "YouTube Thumbnail API")
    return resp.json()
