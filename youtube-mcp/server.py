#!/data/data/com.termux/files/usr/bin/python3
"""
YouTube MCP Server v1.0 (stdio JSON-RPC 2.0)
Connects Antigravity directly to YouTube Data API v3 & YouTube Analytics API v2:
- Channel & video stats (public + private/unlisted via OAuth)
- Full Studio Analytics (views, watch time, avg view duration, avg view %, retention curve, traffic sources, subs)
- Comments read & reply
- Metadata updates (title, description, tags, privacy)
- Resumable local MP4 video upload & custom thumbnail upload
- Niche/competitor search
"""

import json
import os
import sys
from typing import Any, Dict, List, Optional

import yt_auth

SERVER_NAME = "youtube"
SERVER_VERSION = "1.0.0"


def log(msg: str) -> None:
    sys.stderr.write(f"[youtube-mcp] {msg}\n")
    sys.stderr.flush()


def make_result(data: Any, is_error: bool = False) -> Dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=2)}],
        "isError": is_error,
    }


TOOLS: List[Dict[str, Any]] = [
    {
        "name": "auth_status",
        "description": "Check YouTube OAuth/API-key connection status, auto-import client_secret*.json from /sdcard/Download if present, and show connected channel info.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "generate_login_url": {
                    "type": "boolean",
                    "description": "If true and client_secret.json exists without a token, generate and return an OAuth login URL.",
                }
            },
        },
    },
    {
        "name": "complete_oauth",
        "description": "Complete YouTube OAuth login by passing the redirect URL (http://127.0.0.1:8765/?code=...) or authorization code obtained after opening the login URL.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "code_or_url": {"type": "string", "description": "Full redirect URL or raw authorization code."}
            },
            "required": ["code_or_url"],
        },
    },
    {
        "name": "get_channel_stats",
        "description": "Get channel statistics and info (subscribers, views, video count, handle, uploads playlist). Defaults to the authenticated user's own channel.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "handle": {"type": "string", "description": "Optional @handle (e.g. '@BuildersAI'). Omit for own channel."},
                "channel_id": {"type": "string", "description": "Optional UC... channel ID. Omit for own channel."},
            },
        },
    },
    {
        "name": "list_videos",
        "description": "List recent videos (including Shorts, public/unlisted/private for own channel) with views, likes, comments, duration, privacy status, and publish date.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "max_results": {"type": "integer", "description": "Number of videos to return (1-50, default 15)."},
                "handle": {"type": "string", "description": "Optional @handle of another channel. Omit for own channel."},
                "channel_id": {"type": "string", "description": "Optional channel ID. Omit for own channel."},
            },
        },
    },
    {
        "name": "get_video_details",
        "description": "Get complete metadata, statistics, tags, duration, privacy status, and thumbnails for a video by ID or URL.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "video": {"type": "string", "description": "YouTube video ID or URL (watch, shorts, youtu.be)."}
            },
            "required": ["video"],
        },
    },
    {
        "name": "get_video_analytics",
        "description": "Get private YouTube Studio Analytics for a specific video: views, watch minutes, avg view duration, avg view %, likes, comments, shares, subs gained/lost, traffic sources, daily trend, and audience retention curve.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "video": {"type": "string", "description": "YouTube video ID or URL."},
                "days": {"type": "integer", "description": "Lookback window in days (default 28)."},
                "start_date": {"type": "string", "description": "Optional YYYY-MM-DD start date."},
                "end_date": {"type": "string", "description": "Optional YYYY-MM-DD end date."},
                "include_retention": {"type": "boolean", "description": "Include audience retention curve (default true)."},
                "include_traffic": {"type": "boolean", "description": "Include traffic source breakdown (default true)."},
                "include_daily": {"type": "boolean", "description": "Include daily breakdown (default false)."},
            },
            "required": ["video"],
        },
    },
    {
        "name": "get_channel_analytics",
        "description": "Get channel-wide YouTube Studio Analytics over a date range: totals, top videos, traffic sources, and daily trend.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "days": {"type": "integer", "description": "Lookback window in days (default 28)."},
                "start_date": {"type": "string", "description": "Optional YYYY-MM-DD start date."},
                "end_date": {"type": "string", "description": "Optional YYYY-MM-DD end date."},
                "top_videos_limit": {"type": "integer", "description": "Number of top videos to return (default 10)."},
            },
        },
    },
    {
        "name": "get_comments",
        "description": "Read top-level comments on a YouTube video.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "video": {"type": "string", "description": "YouTube video ID or URL."},
                "max_results": {"type": "integer", "description": "Number of comments (1-50, default 20)."},
                "order": {"type": "string", "enum": ["relevance", "time"], "description": "Sort order (default relevance)."},
            },
            "required": ["video"],
        },
    },
    {
        "name": "reply_comment",
        "description": "Post a reply to a YouTube comment thread.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "parent_id": {"type": "string", "description": "Top-level comment ID (comment_id from get_comments)."},
                "text": {"type": "string", "description": "Reply text to post."},
            },
            "required": ["parent_id", "text"],
        },
    },
    {
        "name": "update_video_metadata",
        "description": "Update title, description, tags, category_id, or privacy_status of one of your videos. Unspecified fields are preserved automatically.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "video": {"type": "string", "description": "YouTube video ID or URL."},
                "title": {"type": "string", "description": "New video title (max 100 chars)."},
                "description": {"type": "string", "description": "New video description."},
                "tags": {"type": "array", "items": {"type": "string"}, "description": "New list of tags."},
                "category_id": {"type": "string", "description": "YouTube category ID (e.g. '28' Science & Tech, '26' Howto & Style, '24' Entertainment)."},
                "privacy_status": {"type": "string", "enum": ["private", "unlisted", "public"], "description": "New privacy status."},
            },
            "required": ["video"],
        },
    },
    {
        "name": "upload_video",
        "description": "Upload a local video file (.mp4) directly to your YouTube channel via resumable upload. Defaults to privacy_status='private' for safety.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "file_path": {"type": "string", "description": "Absolute local path to video file (e.g. /sdcard/Download/video.mp4)."},
                "title": {"type": "string", "description": "Video title (max 100 chars)."},
                "description": {"type": "string", "description": "Video description (include #Shorts for Shorts)."},
                "tags": {"type": "array", "items": {"type": "string"}, "description": "List of tags."},
                "category_id": {"type": "string", "description": "Category ID (default '28' Science & Tech)."},
                "privacy_status": {"type": "string", "enum": ["private", "unlisted", "public"], "description": "Privacy status (default 'private')."},
                "made_for_kids": {"type": "boolean", "description": "Whether video is made for kids (default false)."},
            },
            "required": ["file_path", "title"],
        },
    },
    {
        "name": "set_thumbnail",
        "description": "Upload a custom thumbnail image (.jpg or .png) for one of your videos.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "video": {"type": "string", "description": "YouTube video ID or URL."},
                "image_path": {"type": "string", "description": "Absolute path to JPG/PNG thumbnail image."},
            },
            "required": ["video", "image_path"],
        },
    },
    {
        "name": "search_youtube",
        "description": "Search public YouTube videos (useful for competitor research, trending topics, and SEO title inspiration).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query."},
                "max_results": {"type": "integer", "description": "Number of results (1-25, default 10)."},
                "order": {"type": "string", "enum": ["relevance", "date", "viewCount", "rating"], "description": "Sort order (default relevance)."},
                "video_duration": {"type": "string", "enum": ["any", "short", "medium", "long"], "description": "Filter by duration (short = under 4 min)."},
            },
            "required": ["query"],
        },
    },
]


def _resolve_channel(handle: Optional[str] = None, channel_id: Optional[str] = None) -> Dict[str, Any]:
    params: Dict[str, Any] = {"part": "snippet,statistics,contentDetails"}
    require_oauth = False
    if channel_id:
        params["id"] = channel_id.strip()
    elif handle:
        h = handle.strip()
        if not h.startswith("@"):
            h = "@" + h
        params["forHandle"] = h
    else:
        params["mine"] = "true"
        require_oauth = True

    data = yt_auth.yt_data_request("GET", "channels", params=params, require_oauth=require_oauth)
    items = data.get("items") or []
    if not items:
        raise RuntimeError("Канал табылмады.")
    return items[0]


def _format_video_item(v: Dict[str, Any]) -> Dict[str, Any]:
    sn = v.get("snippet") or {}
    st = v.get("statistics") or {}
    cd = v.get("contentDetails") or {}
    status = v.get("status") or {}
    dur_sec = yt_auth.parse_iso_duration_sec(cd.get("duration", ""))
    vid = v.get("id")
    return {
        "video_id": vid,
        "url": f"https://www.youtube.com/watch?v={vid}",
        "title": sn.get("title"),
        "published_at": sn.get("publishedAt"),
        "privacy": status.get("privacyStatus"),
        "duration_sec": dur_sec,
        "is_short_candidate": dur_sec > 0 and dur_sec <= 180,
        "views": int(st.get("viewCount", 0)) if "viewCount" in st else None,
        "likes": int(st.get("likeCount", 0)) if "likeCount" in st else None,
        "comments": int(st.get("commentCount", 0)) if "commentCount" in st else None,
        "tags_count": len(sn.get("tags") or []),
    }


def handle_tool(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    try:
        if name == "auth_status":
            cs = yt_auth.auto_import_client_secret()
            tok = yt_auth.load_token()
            api_key = yt_auth.load_api_key()
            res: Dict[str, Any] = {
                "client_secret_found": bool(cs),
                "client_secret_path": cs,
                "oauth_connected": bool(tok),
                "api_key_set": bool(api_key),
            }
            if tok:
                ch = _resolve_channel()
                sn = ch.get("snippet", {})
                st = ch.get("statistics", {})
                res["channel"] = {
                    "id": ch.get("id"),
                    "title": sn.get("title"),
                    "handle": sn.get("customUrl"),
                    "subscribers": int(st.get("subscriberCount", 0)),
                    "views": int(st.get("viewCount", 0)),
                    "videos": int(st.get("videoCount", 0)),
                }
            elif cs and args.get("generate_login_url"):
                info = yt_auth.build_auth_url("http://127.0.0.1:8765")
                res["login_url"] = info["url"]
                res["instructions"] = (
                    "Сілтемені браузерде ашып растаңыз. 127.0.0.1 бетіне өткен соң "
                    "мекенжай жолындағы толық URL-ды `complete_oauth` құралына жіберіңіз."
                )
            return make_result(res)

        if name == "complete_oauth":
            yt_auth.exchange_code(args["code_or_url"])
            ch = _resolve_channel()
            sn = ch.get("snippet", {})
            st = ch.get("statistics", {})
            return make_result({
                "ok": True,
                "channel": {
                    "id": ch.get("id"),
                    "title": sn.get("title"),
                    "handle": sn.get("customUrl"),
                    "subscribers": int(st.get("subscriberCount", 0)),
                    "videos": int(st.get("videoCount", 0)),
                    "views": int(st.get("viewCount", 0)),
                },
            })

        if name == "get_channel_stats":
            ch = _resolve_channel(args.get("handle"), args.get("channel_id"))
            sn = ch.get("snippet", {})
            st = ch.get("statistics", {})
            cd = ch.get("contentDetails", {})
            return make_result({
                "channel_id": ch.get("id"),
                "title": sn.get("title"),
                "handle": sn.get("customUrl"),
                "description": (sn.get("description") or "")[:500],
                "published_at": sn.get("publishedAt"),
                "country": sn.get("country"),
                "subscribers": int(st.get("subscriberCount", 0)),
                "hidden_subscriber_count": st.get("hiddenSubscriberCount", False),
                "total_views": int(st.get("viewCount", 0)),
                "video_count": int(st.get("videoCount", 0)),
                "uploads_playlist_id": (cd.get("relatedPlaylists") or {}).get("uploads"),
            })

        if name == "list_videos":
            limit = max(1, min(50, int(args.get("max_results", 15))))
            ch = _resolve_channel(args.get("handle"), args.get("channel_id"))
            uploads_id = ((ch.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads")
            if not uploads_id:
                raise RuntimeError("Uploads playlist ID табылмады.")
            pl = yt_auth.yt_data_request(
                "GET",
                "playlistItems",
                params={"part": "contentDetails", "playlistId": uploads_id, "maxResults": limit},
                require_oauth=not (args.get("handle") or args.get("channel_id")),
            )
            vids = [it["contentDetails"]["videoId"] for it in (pl.get("items") or []) if it.get("contentDetails", {}).get("videoId")]
            if not vids:
                return make_result({"channel": ch.get("snippet", {}).get("title"), "videos": []})
            details = yt_auth.yt_data_request(
                "GET",
                "videos",
                params={"part": "snippet,statistics,contentDetails,status", "id": ",".join(vids)},
                require_oauth=not (args.get("handle") or args.get("channel_id")),
            )
            return make_result({
                "channel": ch.get("snippet", {}).get("title"),
                "count": len(details.get("items") or []),
                "videos": [_format_video_item(v) for v in (details.get("items") or [])],
            })

        if name == "get_video_details":
            vid = yt_auth.extract_video_id(args["video"])
            data = yt_auth.yt_data_request(
                "GET",
                "videos",
                params={"part": "snippet,statistics,contentDetails,status", "id": vid},
            )
            items = data.get("items") or []
            if not items:
                raise RuntimeError(f"Видео табылмады: {vid}")
            v = items[0]
            out = _format_video_item(v)
            sn = v.get("snippet") or {}
            out["description"] = sn.get("description")
            out["tags"] = sn.get("tags") or []
            out["category_id"] = sn.get("categoryId")
            out["channel_title"] = sn.get("channelTitle")
            out["channel_id"] = sn.get("channelId")
            out["made_for_kids"] = (v.get("status") or {}).get("selfDeclaredMadeForKids")
            return make_result(out)

        if name == "get_video_analytics":
            vid = yt_auth.extract_video_id(args["video"])
            start_d, end_d = yt_auth.default_date_range(
                int(args.get("days", 28)), args.get("start_date"), args.get("end_date")
            )
            out: Dict[str, Any] = {"video_id": vid, "start_date": start_d, "end_date": end_d}

            summary_raw = yt_auth.yt_analytics_request({
                "ids": "channel==MINE",
                "startDate": start_d,
                "endDate": end_d,
                "metrics": "views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,likes,dislikes,comments,shares,subscribersGained,subscribersLost",
                "filters": f"video=={vid}",
            })
            rows = yt_auth.format_analytics_rows(summary_raw)
            out["summary"] = rows[0] if rows else {"note": "YouTube Analytics деректері әлі өңделіп жатыр (әдетте жүктегеннен кейін бірнеше сағат/1 күн кешігеді)."}

            if args.get("include_traffic", True):
                try:
                    tr_raw = yt_auth.yt_analytics_request({
                        "ids": "channel==MINE",
                        "startDate": start_d,
                        "endDate": end_d,
                        "dimensions": "insightTrafficSourceType",
                        "metrics": "views,estimatedMinutesWatched",
                        "filters": f"video=={vid}",
                        "sort": "-views",
                    })
                    out["traffic_sources"] = yt_auth.format_analytics_rows(tr_raw)
                except Exception as e:
                    out["traffic_sources_error"] = str(e)

            if args.get("include_retention", True):
                try:
                    ret_raw = yt_auth.yt_analytics_request({
                        "ids": "channel==MINE",
                        "startDate": start_d,
                        "endDate": end_d,
                        "dimensions": "elapsedVideoTimeRatio",
                        "metrics": "audienceWatchRatio,relativeRetentionPerformance",
                        "filters": f"video=={vid};audienceType==ORGANIC",
                    })
                    ret_rows = yt_auth.format_analytics_rows(ret_raw)
                    # Sample every 5% (20 points) to keep payload concise
                    if len(ret_rows) > 25:
                        step = max(1, len(ret_rows) // 20)
                        sampled = ret_rows[::step]
                        if ret_rows[-1] not in sampled:
                            sampled.append(ret_rows[-1])
                        ret_rows = sampled
                    out["retention_curve"] = ret_rows
                except Exception as e:
                    out["retention_error"] = str(e)

            if args.get("include_daily", False):
                try:
                    d_raw = yt_auth.yt_analytics_request({
                        "ids": "channel==MINE",
                        "startDate": start_d,
                        "endDate": end_d,
                        "dimensions": "day",
                        "metrics": "views,estimatedMinutesWatched,averageViewPercentage,likes,subscribersGained",
                        "filters": f"video=={vid}",
                        "sort": "day",
                    })
                    out["daily"] = yt_auth.format_analytics_rows(d_raw)
                except Exception as e:
                    out["daily_error"] = str(e)

            # Also attach live public/Studio Data API counters (real-time, zero Analytics delay)
            try:
                live = yt_auth.yt_data_request("GET", "videos", params={"part": "snippet,statistics,contentDetails,status", "id": vid})
                if live.get("items"):
                    out["realtime_stats"] = _format_video_item(live["items"][0])
            except Exception:
                pass

            return make_result(out)

        if name == "get_channel_analytics":
            start_d, end_d = yt_auth.default_date_range(
                int(args.get("days", 28)), args.get("start_date"), args.get("end_date")
            )
            top_limit = max(1, min(25, int(args.get("top_videos_limit", 10))))
            out: Dict[str, Any] = {"start_date": start_d, "end_date": end_d}

            tot_raw = yt_auth.yt_analytics_request({
                "ids": "channel==MINE",
                "startDate": start_d,
                "endDate": end_d,
                "metrics": "views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,likes,comments,shares,subscribersGained,subscribersLost",
            })
            tot_rows = yt_auth.format_analytics_rows(tot_raw)
            out["totals"] = tot_rows[0] if tot_rows else {}

            top_raw = yt_auth.yt_analytics_request({
                "ids": "channel==MINE",
                "startDate": start_d,
                "endDate": end_d,
                "dimensions": "video",
                "metrics": "views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,likes,subscribersGained",
                "sort": "-views",
                "maxResults": top_limit,
            })
            top_rows = yt_auth.format_analytics_rows(top_raw)
            if top_rows:
                vids = [r["video"] for r in top_rows if r.get("video")]
                try:
                    meta = yt_auth.yt_data_request("GET", "videos", params={"part": "snippet", "id": ",".join(vids)})
                    titles = {it["id"]: it["snippet"]["title"] for it in (meta.get("items") or [])}
                    for r in top_rows:
                        r["title"] = titles.get(r.get("video"), "")
                except Exception:
                    pass
            out["top_videos"] = top_rows

            tr_raw = yt_auth.yt_analytics_request({
                "ids": "channel==MINE",
                "startDate": start_d,
                "endDate": end_d,
                "dimensions": "insightTrafficSourceType",
                "metrics": "views,estimatedMinutesWatched",
                "sort": "-views",
            })
            out["traffic_sources"] = yt_auth.format_analytics_rows(tr_raw)
            return make_result(out)

        if name == "get_comments":
            vid = yt_auth.extract_video_id(args["video"])
            limit = max(1, min(50, int(args.get("max_results", 20))))
            data = yt_auth.yt_data_request(
                "GET",
                "commentThreads",
                params={
                    "part": "snippet",
                    "videoId": vid,
                    "maxResults": limit,
                    "order": args.get("order", "relevance"),
                    "textFormat": "plainText",
                },
            )
            comments = []
            for it in data.get("items") or []:
                top = (it.get("snippet") or {}).get("topLevelComment") or {}
                csn = top.get("snippet") or {}
                comments.append({
                    "comment_id": top.get("id"),
                    "author": csn.get("authorDisplayName"),
                    "text": csn.get("textDisplay"),
                    "likes": csn.get("likeCount", 0),
                    "published_at": csn.get("publishedAt"),
                    "reply_count": (it.get("snippet") or {}).get("totalReplyCount", 0),
                })
            return make_result({"video_id": vid, "count": len(comments), "comments": comments})

        if name == "reply_comment":
            data = yt_auth.yt_data_request(
                "POST",
                "comments",
                params={"part": "snippet"},
                json_body={"snippet": {"parentId": args["parent_id"], "textOriginal": args["text"]}},
                require_oauth=True,
            )
            return make_result({"ok": True, "reply_id": data.get("id"), "text": args["text"]})

        if name == "update_video_metadata":
            vid = yt_auth.extract_video_id(args["video"])
            cur = yt_auth.yt_data_request(
                "GET", "videos", params={"part": "snippet,status", "id": vid}, require_oauth=True
            )
            items = cur.get("items") or []
            if not items:
                raise RuntimeError(f"Видео табылмады: {vid}")
            sn = items[0].get("snippet") or {}
            st = items[0].get("status") or {}

            body: Dict[str, Any] = {
                "id": vid,
                "snippet": {
                    "title": (args["title"] if "title" in args else sn.get("title", ""))[:100],
                    "description": args["description"] if "description" in args else sn.get("description", ""),
                    "categoryId": str(args.get("category_id") or sn.get("categoryId") or "28"),
                },
            }
            if "tags" in args:
                body["snippet"]["tags"] = [str(t).strip() for t in (args["tags"] or []) if str(t).strip()]
            elif sn.get("tags"):
                body["snippet"]["tags"] = sn["tags"]

            parts = ["snippet"]
            if "privacy_status" in args:
                body["status"] = {"privacyStatus": args["privacy_status"]}
                if "selfDeclaredMadeForKids" in st:
                    body["status"]["selfDeclaredMadeForKids"] = st["selfDeclaredMadeForKids"]
                parts.append("status")

            updated = yt_auth.yt_data_request(
                "PUT", "videos", params={"part": ",".join(parts)}, json_body=body, require_oauth=True
            )
            return make_result({"ok": True, "video_id": vid, "title": updated.get("snippet", {}).get("title"), "privacy": (updated.get("status") or {}).get("privacyStatus")})

        if name == "upload_video":
            res = yt_auth.resumable_upload_video(
                file_path=args["file_path"],
                title=args["title"],
                description=args.get("description", ""),
                tags=args.get("tags"),
                category_id=str(args.get("category_id", "28")),
                privacy_status=args.get("privacy_status", "private"),
                made_for_kids=bool(args.get("made_for_kids", False)),
            )
            vid = res.get("id")
            return make_result({
                "ok": True,
                "video_id": vid,
                "url": f"https://www.youtube.com/watch?v={vid}",
                "studio_url": f"https://studio.youtube.com/video/{vid}/edit",
                "privacy": (res.get("status") or {}).get("privacyStatus"),
                "title": (res.get("snippet") or {}).get("title"),
            })

        if name == "set_thumbnail":
            res = yt_auth.upload_thumbnail(args["video"], args["image_path"])
            return make_result({"ok": True, "video_id": yt_auth.extract_video_id(args["video"]), "result": res})

        if name == "search_youtube":
            limit = max(1, min(25, int(args.get("max_results", 10))))
            params: Dict[str, Any] = {
                "part": "snippet",
                "q": args["query"],
                "type": "video",
                "maxResults": limit,
                "order": args.get("order", "relevance"),
            }
            if args.get("video_duration") and args["video_duration"] != "any":
                params["videoDuration"] = args["video_duration"]
            data = yt_auth.yt_data_request("GET", "search", params=params)
            vids = [it["id"]["videoId"] for it in (data.get("items") or []) if it.get("id", {}).get("videoId")]
            if not vids:
                return make_result({"query": args["query"], "results": []})
            details = yt_auth.yt_data_request("GET", "videos", params={"part": "snippet,statistics,contentDetails", "id": ",".join(vids)})
            results = []
            for v in details.get("items") or []:
                item = _format_video_item(v)
                item["channel"] = (v.get("snippet") or {}).get("channelTitle")
                results.append(item)
            return make_result({"query": args["query"], "count": len(results), "results": results})

        return make_result({"error": f"Unknown tool: {name}"}, is_error=True)
    except Exception as e:
        log(f"Tool '{name}' error: {e}")
        return make_result({"error": str(e)}, is_error=True)


def write_rpc(msg: Dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> None:
    log("Started youtube MCP server v1.0 (stdio)")
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as e:
            log(f"Invalid JSON: {e}")
            continue

        req_id = req.get("id")
        method = req.get("method", "")
        params = req.get("params") or {}
        if req_id is None:
            continue

        if method == "initialize":
            write_rpc({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": params.get("protocolVersion") or "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                },
            })
        elif method == "ping":
            write_rpc({"jsonrpc": "2.0", "id": req_id, "result": {}})
        elif method == "tools/list":
            write_rpc({"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            write_rpc({"jsonrpc": "2.0", "id": req_id, "result": handle_tool(params.get("name", ""), params.get("arguments") or {})})
        elif method in ("resources/list", "prompts/list"):
            key = "resources" if method.startswith("resources") else "prompts"
            write_rpc({"jsonrpc": "2.0", "id": req_id, "result": {key: []}})
        else:
            write_rpc({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}})


if __name__ == "__main__":
    main()
