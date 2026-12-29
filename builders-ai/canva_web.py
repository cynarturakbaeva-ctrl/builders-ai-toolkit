#!/usr/bin/env python3
"""Fast Canva Web DevTools (CDP) controller over Android Chrome (127.0.0.1:9222).

Enables full desktop Canva editor access (30+ animations, designer templates,
typography & layer controls inside same-origin iframe[0].contentDocument).
"""
import asyncio
import base64
import json
import subprocess
import sys
import urllib.request

import aiohttp

DESKTOP_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
CDP_HOST = "http://127.0.0.1:9222"
CDP_HEADERS = {"Host": "localhost"}


def wake_chrome():
    try:
        subprocess.run(
            ["adb", "shell", "am start -n com.android.chrome/com.google.android.apps.chrome.Main"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
        )
    except Exception:
        pass


def cdp_get(path: str, timeout: int = 5) -> bytes:
    req = urllib.request.Request(f"{CDP_HOST}{path}", headers=CDP_HEADERS)
    return urllib.request.urlopen(req, timeout=timeout).read()


def pick_tab():
    tabs = json.loads(cdp_get("/json/list"))
    pages = [t for t in tabs if t.get("type") == "page"]
    if not pages:
        raise RuntimeError("No open Chrome page tab found on 127.0.0.1:9222")
    for t in pages:
        if "canva.com" in t.get("url", ""):
            return t
    return pages[0]


async def run_cdp(fn, desktop=True):
    wake_chrome()
    await asyncio.sleep(0.8)
    tab = pick_tab()
    tid = tab["id"]
    try:
        cdp_get(f"/json/activate/{tid}", timeout=3)
    except Exception:
        pass
    async with aiohttp.ClientSession() as sess:
        async with sess.ws_connect(
            tab["webSocketDebuggerUrl"], headers=CDP_HEADERS, max_msg_size=0
        ) as ws:
            rid = 0

            async def send(method, params=None, timeout=12):
                nonlocal rid
                rid += 1
                await ws.send_json({"id": rid, "method": method, "params": params or {}})

                async def _wait():
                    while True:
                        m = await ws.receive_json()
                        if m.get("id") == rid:
                            return m.get("result", {})

                return await asyncio.wait_for(_wait(), timeout=timeout)

            await send("Page.enable")
            if desktop:
                await send(
                    "Emulation.setUserAgentOverride",
                    {"userAgent": DESKTOP_UA, "platform": "Win32"},
                )
                await send(
                    "Emulation.setDeviceMetricsOverride",
                    {"width": 1280, "height": 800, "deviceScaleFactor": 1, "mobile": False},
                )
            return await fn(send, tab)


async def cmd_open(url, wait_s=5):
    async def fn(send, tab):
        await send("Page.navigate", {"url": url})
        await asyncio.sleep(wait_s)
        ev = await send(
            "Runtime.evaluate",
            {
                "expression": """JSON.stringify({
                    url: location.href,
                    title: document.title,
                    iframes: document.querySelectorAll('iframe').length,
                    buttons: [...document.querySelectorAll('button,a')].map(e => (e.innerText || e.getAttribute('aria-label') || '').trim()).filter(Boolean).slice(0, 30),
                    templates: [...document.querySelectorAll('a[href*="/templates/"]')].slice(0, 15).map(a => ({
                        text: (a.innerText || a.getAttribute('aria-label') || '').trim().slice(0, 70),
                        href: a.href
                    })),
                    snippet: document.body.innerText.slice(0, 500)
                })""",
                "returnByValue": True,
            },
        )
        print(ev.get("result", {}).get("value"))

    await run_cdp(fn)


async def cmd_eval(expr):
    async def fn(send, tab):
        ev = await send(
            "Runtime.evaluate",
            {"expression": expr, "returnByValue": True, "awaitPromise": True},
            timeout=20,
        )
        print(ev.get("result", {}).get("value"))

    await run_cdp(fn)


async def cmd_shot(out_path):
    async def fn(send, tab):
        shot = await send("Page.captureScreenshot", {"format": "jpeg", "quality": 80}, timeout=15)
        if shot.get("data"):
            with open(out_path, "wb") as f:
                f.write(base64.b64decode(shot["data"]))
            print("SHOT_OK:", out_path)

    await run_cdp(fn)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "open"
    if cmd == "open":
        url = sys.argv[2] if len(sys.argv) > 2 else "https://www.canva.com/presentations/templates/"
        wait_s = float(sys.argv[3]) if len(sys.argv) > 3 else 5
        asyncio.run(cmd_open(url, wait_s))
    elif cmd == "eval":
        asyncio.run(cmd_eval(sys.argv[2]))
    elif cmd == "shot":
        asyncio.run(cmd_shot(sys.argv[2]))
