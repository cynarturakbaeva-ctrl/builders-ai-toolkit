#!/data/data/com.termux/files/usr/bin/python3
"""
One-time YouTube OAuth 2.0 setup CLI for Termux.
Usage:
  python3 ~/youtube-mcp/auth.py              # Auto-import client_secret from /sdcard/Download + local browser login
  python3 ~/youtube-mcp/auth.py --url-only   # Print OAuth URL (use with --finish "<url>")
  python3 ~/youtube-mcp/auth.py --finish URL # Complete login from pasted redirect URL
  python3 ~/youtube-mcp/auth.py --status     # Check current connection & channel
  python3 ~/youtube-mcp/auth.py --api-key K  # Save public-only YouTube Data API key
"""

import argparse
import http.server
import os
import socket
import subprocess
import sys
import threading
import urllib.parse

import yt_auth


def _find_free_port(preferred: int = 8765) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", preferred))
            return preferred
        except OSError:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]


def _try_open_browser(url: str) -> bool:
    for cmd in (
        ["termux-open-url", url],
        ["am", "start", "-a", "android.intent.action.VIEW", "-d", url],
    ):
        try:
            res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
            if res.returncode == 0:
                return True
        except Exception:
            continue
    return False


def _print_channel_summary() -> None:
    try:
        data = yt_auth.yt_data_request(
            "GET",
            "channels",
            params={"part": "snippet,statistics", "mine": "true"},
            require_oauth=True,
        )
        items = data.get("items") or []
        if not items:
            print("Ескерту: Бұл Google аккаунтында YouTube каналы табылмады.")
            return
        ch = items[0]
        sn = ch.get("snippet", {})
        st = ch.get("statistics", {})
        print("\n✅ YouTube каналы сәтті қосылды!")
        print(f"   Канал:       {sn.get('title')} ({sn.get('customUrl', ch.get('id'))})")
        print(f"   Channel ID:  {ch.get('id')}")
        print(f"   Жазылушылар: {st.get('subscriberCount', '?')}")
        print(f"   Видеолар:    {st.get('videoCount', '?')}")
        print(f"   Қаралымдар:  {st.get('viewCount', '?')}")
    except Exception as e:
        print(f"\n⚠️ Токен сақталды, бірақ каналды тексеруде қате шықты:\n   {e}")


def interactive_login(port: int) -> None:
    path = yt_auth.auto_import_client_secret()
    if not path:
        print("❌ client_secret.json табылмады!")
        print("   Google Cloud Console-дан OAuth Client ID (Desktop app) JSON файлын жүктеп алыңыз.")
        print("   /sdcard/Download/ ішіне түссе жеткілікті — скрипт өзі тауып алады.")
        sys.exit(1)

    print(f"✓ client_secret.json табылды: {path}")
    actual_port = _find_free_port(port)
    redirect_uri = f"http://127.0.0.1:{actual_port}"
    auth_info = yt_auth.build_auth_url(redirect_uri)

    result = {"code": None, "error": None, "state": None}
    done = threading.Event()

    class CallbackHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            if "error" in qs:
                result["error"] = qs["error"][0]
                body = f"<h2>Қате: {result['error']}</h2><p>Termux-қа оралыңыз.</p>"
            elif "code" in qs:
                result["code"] = qs["code"][0]
                result["state"] = (qs.get("state") or [None])[0]
                body = (
                    "<html><meta charset='utf-8'><body style='font-family:sans-serif;text-align:center;padding:40px'>"
                    "<h1>✅ YouTube сәтті қосылды!</h1>"
                    "<p>Енді осы бетті жауып, Termux-қа оралыңыз.</p>"
                    "</body></html>"
                )
            else:
                self.send_response(404)
                self.end_headers()
                return

            raw = body.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            done.set()

    server = http.server.HTTPServer(("127.0.0.1", actual_port), CallbackHandler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()

    print("\nТөмендегі сілтемені браузерде ашып, YouTube каналыңыз бар Google аккаунтымен растаңыз:\n")
    print(auth_info["url"])
    print()

    if _try_open_browser(auth_info["url"]):
        print("🌐 Браузер автоматты түрде ашылды. Растауды күтіп тұрмын (5 минут)...")
    else:
        print("👆 Сілтемені басып немесе көшіріп браузерде ашыңыз. Растауды күтіп тұрмын...")

    try:
        if not done.wait(timeout=300):
            print("\n⏱ Уақыт бітті. Егер браузер `127.0.0.1` бетіне өтсе, мекенжай жолындағы URL-ды көшіріп:")
            print('   python3 ~/youtube-mcp/auth.py --finish "<URL>"')
            sys.exit(1)
    finally:
        server.shutdown()
        server.server_close()

    if result["error"]:
        print(f"\n❌ Авторизация тоқтатылды: {result['error']}")
        sys.exit(1)

    if result["state"] and result["state"] != auth_info["state"]:
        print("\n❌ OAuth state сәйкес келмеді.")
        sys.exit(1)

    yt_auth.exchange_code(
        result["code"],
        redirect_uri=redirect_uri,
        code_verifier=auth_info["code_verifier"],
    )
    _print_channel_summary()


def main() -> None:
    parser = argparse.ArgumentParser(description="YouTube MCP OAuth 2.0 Setup")
    parser.add_argument("--port", type=int, default=8765, help="Local callback port (default 8765)")
    parser.add_argument("--url-only", action="store_true", help="Only print OAuth URL without running local server")
    parser.add_argument("--finish", type=str, help="Complete OAuth using pasted redirect URL or code")
    parser.add_argument("--api-key", type=str, help="Save a YouTube Data API v3 public API key")
    parser.add_argument("--status", action="store_true", help="Check current auth status")
    args = parser.parse_args()

    if args.api_key:
        with open(yt_auth.API_KEY_PATH, "w", encoding="utf-8") as f:
            f.write(args.api_key.strip() + "\n")
        yt_auth._chmod_600(yt_auth.API_KEY_PATH)
        print(f"✅ API key сақталды: {yt_auth.API_KEY_PATH}")
        return

    if args.status:
        tok = yt_auth.load_token()
        if tok:
            print(f"OAuth token: бар ({yt_auth.TOKEN_PATH})")
            _print_channel_summary()
        else:
            print("OAuth token: жоқ")
            print(f"client_secret.json: {'бар' if yt_auth.auto_import_client_secret() else 'жоқ'}")
            print(f"api_key.txt: {'бар' if yt_auth.load_api_key() else 'жоқ'}")
        return

    if args.url_only:
        info = yt_auth.build_auth_url(f"http://127.0.0.1:{args.port}")
        print(info["url"])
        return

    if args.finish:
        yt_auth.exchange_code(args.finish)
        _print_channel_summary()
        return

    interactive_login(args.port)


if __name__ == "__main__":
    main()
