#!/data/data/com.termux/files/usr/bin/python3
"""
Meta Social MCP Server v1.0 (stdio JSON-RPC 2.0)
Connects Antigravity directly to:
- Official Threads API (graph.threads.net/v1.0): publish text/photo/video/chains, replies, insights, keyword search
- Official Instagram Login API (graph.instagram.com/v22.0): publish Reels/photos, comments/replies, DMs, insights
- Built-in Chrome CDP Threads web lead search fallback for finding KZ/CIS clients immediately
"""

import json
import sys
from typing import Any, Dict, List

import meta_client

SERVER_NAME = "meta-social"
SERVER_VERSION = "1.0.0"


def log(msg: str) -> None:
    sys.stderr.write(f"[meta-social-mcp] {msg}\n")
    sys.stderr.flush()


def make_result(data: Any, is_error: bool = False) -> Dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=2)}],
        "isError": is_error,
    }


TOOLS: List[Dict[str, Any]] = [
    {
        "name": "meta_auth_status",
        "description": "Check connection status and connected profiles for both Threads and Instagram.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "meta_save_tokens",
        "description": "Save Meta App ID, App Secret, and/or directly pasted 60-day Access Token for 'threads' or 'instagram', and immediately verify connection.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "platform": {"type": "string", "enum": ["threads", "instagram"]},
                "access_token": {"type": "string", "description": "Long-lived access token generated from Meta Developer Dashboard or OAuth."},
                "app_id": {"type": "string", "description": "Optional Meta App ID (Threads App ID or Instagram App ID)."},
                "app_secret": {"type": "string", "description": "Optional Meta App Secret."},
                "redirect_uri": {"type": "string", "description": "Optional OAuth redirect URI (default https://localhost/)."},
            },
            "required": ["platform"],
        },
    },
    {
        "name": "meta_oauth_url",
        "description": "Generate an official OAuth 2.0 authorization URL for Threads or Instagram.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "platform": {"type": "string", "enum": ["threads", "instagram"]},
                "app_id": {"type": "string"},
                "redirect_uri": {"type": "string"},
            },
            "required": ["platform"],
        },
    },
    {
        "name": "meta_exchange_code",
        "description": "Complete OAuth login by exchanging a redirect URL or authorization code for a 60-day long-lived token.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "platform": {"type": "string", "enum": ["threads", "instagram"]},
                "code_or_url": {"type": "string"},
            },
            "required": ["platform", "code_or_url"],
        },
    },
    {
        "name": "threads_publish",
        "description": "Publish a TEXT, IMAGE, or VIDEO post to Threads (supports local file path auto-converted & hosted, or public media_url).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Post text / promotional caption."},
                "media_type": {"type": "string", "enum": ["TEXT", "IMAGE", "VIDEO"], "default": "TEXT"},
                "local_path": {"type": "string", "description": "Local file path (e.g. /sdcard/Download/video.mp4) for VIDEO or IMAGE."},
                "media_url": {"type": "string", "description": "Optional public HTTPS URL if already hosted."},
                "reply_to_id": {"type": "string", "description": "Optional Threads post ID to reply to."},
                "topic_tag": {"type": "string", "description": "Optional Threads topic tag (e.g. 'AI Video')."},
            },
            "required": ["text"],
        },
    },
    {
        "name": "threads_publish_chain",
        "description": "Publish a multi-post Threads chain (e.g., Post 1: showcase video + hook, Post 2: promotional offer & contact CTA).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "posts": {"type": "array", "items": {"type": "string"}, "description": "Ordered list of thread texts."},
                "first_media_type": {"type": "string", "enum": ["TEXT", "IMAGE", "VIDEO"], "default": "TEXT"},
                "first_local_path": {"type": "string", "description": "Optional local video/image path for the first post."},
                "first_media_url": {"type": "string"},
                "topic_tag": {"type": "string"},
            },
            "required": ["posts"],
        },
    },
    {
        "name": "threads_list_posts",
        "description": "List recent posts from your Threads profile.",
        "inputSchema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "default": 15}},
        },
    },
    {
        "name": "threads_get_replies",
        "description": "Read replies/comments on a Threads post.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "post_id": {"type": "string"},
                "limit": {"type": "integer", "default": 25},
            },
            "required": ["post_id"],
        },
    },
    {
        "name": "threads_reply",
        "description": "Reply to a Threads post or comment.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "post_id": {"type": "string"},
                "text": {"type": "string"},
            },
            "required": ["post_id", "text"],
        },
    },
    {
        "name": "threads_insights",
        "description": "Get Threads views, likes, replies, reposts, quotes for a specific post_id or whole account.",
        "inputSchema": {
            "type": "object",
            "properties": {"post_id": {"type": "string", "description": "Omit for account-level insights."}},
        },
    },
    {
        "name": "threads_search_clients",
        "description": "Search Threads posts by keyword (e.g. 'монтажер керек', 'ищу рилсмейкера', 'AI видео'). Supports 'auto' (tries API then Chrome CDP web), 'api', or 'web_cdp'.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search keyword or phrase."},
                "mode": {"type": "string", "enum": ["auto", "api", "web_cdp"], "default": "auto"},
                "search_type": {"type": "string", "enum": ["RECENT", "TOP"], "default": "RECENT"},
                "limit": {"type": "integer", "default": 15},
            },
            "required": ["query"],
        },
    },
    {
        "name": "ig_publish_reel",
        "description": "Publish a Reel to Instagram with promotional caption (auto-prepares 1080p H.264 from local_path or uses video_url).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "caption": {"type": "string", "description": "Reel caption with CTA & hashtags."},
                "local_path": {"type": "string", "description": "Local MP4 path (e.g. /sdcard/Download/BuildersAI_Pool_Bunker_Viral_2K.mp4)."},
                "video_url": {"type": "string", "description": "Optional public HTTPS video URL."},
                "share_to_feed": {"type": "boolean", "default": True},
                "thumb_offset_ms": {"type": "integer", "default": 0},
            },
            "required": ["caption"],
        },
    },
    {
        "name": "ig_publish_photo",
        "description": "Publish a photo post to Instagram.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "caption": {"type": "string"},
                "local_path": {"type": "string"},
                "image_url": {"type": "string"},
            },
            "required": ["caption"],
        },
    },
    {
        "name": "ig_list_media",
        "description": "List recent Instagram Reels and posts with likes, comments, and permalinks.",
        "inputSchema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "default": 15}},
        },
    },
    {
        "name": "ig_get_comments",
        "description": "Read comments on an Instagram Reel or post.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "media_id": {"type": "string"},
                "limit": {"type": "integer", "default": 25},
            },
            "required": ["media_id"],
        },
    },
    {
        "name": "ig_reply_comment",
        "description": "Reply to a comment on Instagram.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "comment_id": {"type": "string"},
                "message": {"type": "string"},
            },
            "required": ["comment_id", "message"],
        },
    },
    {
        "name": "ig_get_dms",
        "description": "Read recent Instagram Direct Message (DM) conversations with potential clients.",
        "inputSchema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "default": 15}},
        },
    },
    {
        "name": "ig_send_dm",
        "description": "Reply to a client in Instagram Direct Messages (within 24h window).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "recipient_id": {"type": "string"},
                "text": {"type": "string"},
            },
            "required": ["recipient_id", "text"],
        },
    },
    {
        "name": "ig_insights",
        "description": "Get Instagram insights (views, reach, likes, comments, shares, saved) for a media_id or account.",
        "inputSchema": {
            "type": "object",
            "properties": {"media_id": {"type": "string"}},
        },
    },
]


def handle_tool(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    try:
        if name == "meta_auth_status":
            return make_result(meta_client.auth_status())

        if name == "meta_save_tokens":
            platform = args["platform"]
            updates = {}
            for k in ("access_token", "app_id", "app_secret", "redirect_uri"):
                if args.get(k):
                    updates[k] = args[k].strip()
            if updates.get("access_token"):
                # Default 60-day lifetime marker for freshly generated tokens
                updates["expires_at"] = int(__import__("time").time() + 58 * 86400)
            meta_client.update_section_creds(platform, updates)
            res: Dict[str, Any] = {"ok": True, "platform": platform}
            if updates.get("access_token"):
                res["profile"] = meta_client.threads_profile() if platform == "threads" else meta_client.ig_profile()
            return make_result(res)

        if name == "meta_oauth_url":
            return make_result(meta_client.build_oauth_url(args["platform"], args.get("app_id"), args.get("redirect_uri")))

        if name == "meta_exchange_code":
            return make_result(meta_client.exchange_oauth_code(args["platform"], args["code_or_url"]))

        if name == "threads_publish":
            return make_result(meta_client.threads_publish(
                text=args["text"],
                media_type=args.get("media_type", "TEXT"),
                media_url=args.get("media_url"),
                local_path=args.get("local_path"),
                reply_to_id=args.get("reply_to_id"),
                topic_tag=args.get("topic_tag"),
            ))

        if name == "threads_publish_chain":
            return make_result(meta_client.threads_publish_chain(
                posts=args["posts"],
                first_media_type=args.get("first_media_type", "TEXT"),
                first_media_url=args.get("first_media_url"),
                first_local_path=args.get("first_local_path"),
                topic_tag=args.get("topic_tag"),
            ))

        if name == "threads_list_posts":
            return make_result(meta_client.threads_list_posts(args.get("limit", 15)))

        if name == "threads_get_replies":
            return make_result(meta_client.threads_get_replies(args["post_id"], args.get("limit", 25)))

        if name == "threads_reply":
            return make_result(meta_client.threads_publish(text=args["text"], media_type="TEXT", reply_to_id=args["post_id"]))

        if name == "threads_insights":
            return make_result(meta_client.threads_insights(args.get("post_id")))

        if name == "threads_search_clients":
            mode = args.get("mode", "auto")
            q = args["query"]
            limit = int(args.get("limit", 15))
            if mode == "web_cdp":
                return make_result(meta_client.threads_web_search_cdp(q, limit=limit))
            if mode == "api":
                return make_result(meta_client.threads_keyword_search(q, args.get("search_type", "RECENT"), limit=limit))
            # auto: try API first; if error or 0 results (unapproved app), fall back to Chrome CDP web search
            try:
                api_res = meta_client.threads_keyword_search(q, args.get("search_type", "RECENT"), limit=limit)
                if api_res.get("count", 0) > 0:
                    return make_result(api_res)
            except Exception:
                pass
            return make_result(meta_client.threads_web_search_cdp(q, limit=limit))

        if name == "ig_publish_reel":
            return make_result(meta_client.ig_publish_reel(
                caption=args["caption"],
                video_url=args.get("video_url"),
                local_path=args.get("local_path"),
                share_to_feed=bool(args.get("share_to_feed", True)),
                thumb_offset_ms=int(args.get("thumb_offset_ms", 0)),
            ))

        if name == "ig_publish_photo":
            return make_result(meta_client.ig_publish_photo(
                caption=args["caption"],
                image_url=args.get("image_url"),
                local_path=args.get("local_path"),
            ))

        if name == "ig_list_media":
            return make_result(meta_client.ig_list_media(args.get("limit", 15)))

        if name == "ig_get_comments":
            return make_result(meta_client.ig_get_comments(args["media_id"], args.get("limit", 25)))

        if name == "ig_reply_comment":
            return make_result(meta_client.ig_reply_comment(args["comment_id"], args["message"]))

        if name == "ig_get_dms":
            return make_result(meta_client.ig_get_dms(args.get("limit", 15)))

        if name == "ig_send_dm":
            return make_result(meta_client.ig_send_dm(args["recipient_id"], args["text"]))

        if name == "ig_insights":
            return make_result(meta_client.ig_insights(args.get("media_id")))

        return make_result({"error": f"Unknown tool: {name}"}, is_error=True)
    except Exception as e:
        log(f"Tool '{name}' error: {e}")
        return make_result({"error": str(e)}, is_error=True)


def write_rpc(msg: Dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> None:
    log("Started meta-social MCP server v1.0 (stdio)")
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
