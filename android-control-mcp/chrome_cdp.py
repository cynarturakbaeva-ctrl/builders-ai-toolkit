#!/data/data/com.termux/files/usr/bin/python3
"""
Ultra-fast Android Chrome DevTools Protocol (CDP) controller over UiDaemon bridge (127.0.0.1:9222).
Uses Termux built-in `aiohttp` (zero extra dependencies) — controls the user's REAL Android Chrome
with all logged-in Google accounts, cookies, and sessions at DOM speed (~20-50ms, zero screenshots!).

CLI usage:
  python3 ~/android-control-mcp/chrome_cdp.py version
  python3 ~/android-control-mcp/chrome_cdp.py tabs
  python3 ~/android-control-mcp/chrome_cdp.py open "https://console.cloud.google.com" [--new]
  python3 ~/android-control-mcp/chrome_cdp.py dom [--tab 0]
  python3 ~/android-control-mcp/chrome_cdp.py text [--tab 0]
  python3 ~/android-control-mcp/chrome_cdp.py click "Enable" [--wait 10] [--tab 0]
  python3 ~/android-control-mcp/chrome_cdp.py fill "App name" "BuildersAI" [--enter] [--tab 0]
  python3 ~/android-control-mcp/chrome_cdp.py wait "Download JSON" [--timeout 15] [--tab 0]
  python3 ~/android-control-mcp/chrome_cdp.py eval "document.title" [--tab 0]
"""

import argparse
import asyncio
import json
import sys
import time
import urllib.parse
from typing import Any, Dict, List, Optional

import aiohttp

CDP_BASE = "http://127.0.0.1:9222"


async def cdp_http(session: aiohttp.ClientSession, path: str, method: str = "GET") -> Any:
    url = f"{CDP_BASE}{path}"
    async with session.request(method, url, headers={"Host": "localhost"}, timeout=aiohttp.ClientTimeout(total=10)) as resp:
        txt = await resp.text()
        if resp.status >= 400:
            raise RuntimeError(f"CDP HTTP {resp.status}: {txt[:300]}")
        try:
            return json.loads(txt)
        except Exception:
            return txt


async def get_tabs(session: aiohttp.ClientSession) -> List[Dict[str, Any]]:
    raw = await cdp_http(session, "/json/list")
    return [t for t in raw if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]


def _fix_ws_url(ws_url: str) -> str:
    # Android Chrome sometimes returns ws://localhost/... or ws://127.0.0.1/... without port 9222
    parsed = urllib.parse.urlparse(ws_url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 9222
    return urllib.parse.urlunparse((parsed.scheme, f"{host}:{port}", parsed.path, "", parsed.query, ""))


class CDPSession:
    def __init__(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        self.ws = ws
        self._id = 0

    async def send(self, method: str, params: Optional[Dict[str, Any]] = None, timeout: float = 15.0) -> Dict[str, Any]:
        self._id += 1
        req_id = self._id
        payload = {"id": req_id, "method": method, "params": params or {}}
        await self.ws.send_str(json.dumps(payload))
        deadline = time.monotonic() + timeout
        while True:
            rem = deadline - time.monotonic()
            if rem <= 0:
                raise TimeoutError(f"CDP timeout on {method}")
            msg = await self.ws.receive(timeout=rem)
            if msg.type == aiohttp.WSMsgType.TEXT:
                data = json.loads(msg.data)
                if data.get("id") == req_id:
                    if "error" in data:
                        raise RuntimeError(f"CDP {method} error: {data['error']}")
                    return data.get("result") or {}
            elif msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                raise RuntimeError("CDP WebSocket closed")

    async def eval_js(self, expr: str, await_promise: bool = True) -> Any:
        res = await self.send(
            "Runtime.evaluate",
            {
                "expression": expr,
                "returnByValue": True,
                "awaitPromise": await_promise,
                "userGesture": True,
            },
        )
        if "exceptionDetails" in res:
            exc = res["exceptionDetails"]
            desc = (exc.get("exception") or {}).get("description") or exc.get("text") or str(exc)
            raise RuntimeError(f"JS error: {desc}")
        return (res.get("result") or {}).get("value")


async def with_tab(tab_idx: int, fn):
    async with aiohttp.ClientSession() as session:
        tabs = await get_tabs(session)
        if not tabs:
            raise RuntimeError("Ашық Chrome вкладкасы табылмады (Chrome ашық екенін тексеріңіз).")
        if tab_idx < 0 or tab_idx >= len(tabs):
            tab_idx = 0
        tab = tabs[tab_idx]
        if tab_idx != 0 and tab.get("id"):
            try:
                await cdp_http(session, f"/json/activate/{tab['id']}")
                await asyncio.sleep(0.25)
            except Exception:
                pass
        ws_url = _fix_ws_url(tab["webSocketDebuggerUrl"])
        async with session.ws_connect(ws_url, headers={"Host": "localhost"}, max_msg_size=16 * 1024 * 1024, timeout=10) as ws:
            cdp = CDPSession(ws)
            return await fn(session, tab, cdp)


DOM_JS = r"""
(() => {
  const isVis = (el) => {
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return false;
    const s = getComputedStyle(el);
    return s.visibility !== 'hidden' && s.display !== 'none' && parseFloat(s.opacity) > 0;
  };
  const q = 'a,button,input,textarea,select,[role="button"],[role="link"],[role="tab"],[role="menuitem"],[role="option"],[role="checkbox"],[role="radio"],[contenteditable="true"]';
  const out = [];
  const seen = new Set();
  for (const el of document.querySelectorAll(q)) {
    if (!isVis(el)) continue;
    const tag = el.tagName.toLowerCase();
    const role = el.getAttribute('role') || '';
    const text = (el.innerText || el.value || el.getAttribute('aria-label') || el.getAttribute('placeholder') || el.getAttribute('title') || '').replace(/\s+/g, ' ').trim();
    if (!text && tag !== 'input' && tag !== 'textarea' && tag !== 'select') continue;
    const r = el.getBoundingClientRect();
    const key = `${tag}|${text.slice(0,40)}|${Math.round(r.left)}|${Math.round(r.top)}`;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push({
      tag,
      type: el.getAttribute('type') || role || '',
      text: text.slice(0, 120),
      id: el.id || '',
      name: el.getAttribute('name') || '',
      aria: (el.getAttribute('aria-label') || '').slice(0, 80),
      placeholder: (el.getAttribute('placeholder') || '').slice(0, 80),
      xy: [Math.round(r.left + r.width / 2), Math.round(r.top + r.height / 2)]
    });
    if (out.length >= 120) break;
  }
  return {title: document.title, url: location.href, readyState: document.readyState, count: out.length, items: out};
})()
"""


def make_click_js(query: str, index: int = 0) -> str:
    q_json = json.dumps(query)
    return f"""
(() => {{
  const query = {q_json};
  const idx = {int(index)};
  const isVis = (el) => {{
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return false;
    const s = getComputedStyle(el);
    return s.visibility !== 'hidden' && s.display !== 'none' && parseFloat(s.opacity) > 0;
  }};
  let matches = [];
  if (/^[#\\.\\[]/.test(query) || query.includes('>') || query.includes('=')) {{
    try {{ matches = Array.from(document.querySelectorAll(query)).filter(isVis); }} catch (e) {{}}
  }}
  if (!matches.length) {{
    const needle = query.toLowerCase().trim();
    const sel = 'button,a,[role="button"],[role="link"],[role="option"],[role="menuitem"],[role="tab"],[role="radio"],[role="checkbox"],input[type="submit"],input[type="button"],label,span,div';
    const exact = [], partial = [];
    for (const el of document.querySelectorAll(sel)) {{
      if (!isVis(el)) continue;
      const t = (el.innerText || el.value || el.getAttribute('aria-label') || '').replace(/\\s+/g, ' ').trim().toLowerCase();
      if (!t || t.length > 160) continue;
      if (t === needle) exact.push(el);
      else if (t.includes(needle)) partial.push(el);
    }}
    matches = exact.length ? exact : partial;
  }}
  if (!matches.length) return {{ok: false, reason: 'not_found'}};
  const target = matches[Math.min(idx, matches.length - 1)];
  target.scrollIntoView({{block: 'center', inline: 'center'}});
  target.focus && target.focus();
  target.click();
  const label = (target.innerText || target.value || target.getAttribute('aria-label') || target.tagName).replace(/\\s+/g, ' ').trim();
  return {{ok: true, clicked: label.slice(0, 100), tag: target.tagName.toLowerCase(), total_matches: matches.length}};
}})()
"""


def make_fill_js(query: str, value: str, press_enter: bool = False) -> str:
    q_json = json.dumps(query)
    v_json = json.dumps(value)
    return f"""
(() => {{
  const query = {q_json};
  const val = {v_json};
  const pressEnter = {'true' if press_enter else 'false'};
  const isVis = (el) => {{
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return false;
    const s = getComputedStyle(el);
    return s.visibility !== 'hidden' && s.display !== 'none';
  }};
  let target = null;
  if (/^[#\\.\\[]/.test(query)) {{
    try {{ target = Array.from(document.querySelectorAll(query)).find(isVis); }} catch (e) {{}}
  }}
  if (!target) {{
    const needle = query.toLowerCase().trim();
    const inputs = Array.from(document.querySelectorAll('input,textarea,[contenteditable="true"]')).filter(isVis);
    for (const el of inputs) {{
      const aria = (el.getAttribute('aria-label') || '').toLowerCase();
      const ph = (el.getAttribute('placeholder') || '').toLowerCase();
      const nm = (el.getAttribute('name') || '').toLowerCase();
      let lbl = '';
      if (el.id) {{
        const l = document.querySelector(`label[for="${{CSS.escape(el.id)}}"]`);
        if (l) lbl = (l.innerText || '').toLowerCase();
      }}
      if (!lbl && el.closest('label')) lbl = (el.closest('label').innerText || '').toLowerCase();
      if ([aria, ph, nm, lbl].some(s => s && s.includes(needle))) {{
        target = el;
        break;
      }}
    }}
    if (!target && !needle && inputs.length) target = inputs[0];
  }}
  if (!target) return {{ok: false, reason: 'input_not_found'}};
  target.scrollIntoView({{block: 'center'}});
  target.focus();
  if (target.isContentEditable) {{
    target.textContent = val;
  }} else {{
    const proto = target.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
    if (setter) setter.call(target, val);
    else target.value = val;
  }}
  target.dispatchEvent(new Event('input', {{bubbles: true}}));
  target.dispatchEvent(new Event('change', {{bubbles: true}}));
  if (pressEnter) {{
    target.dispatchEvent(new KeyboardEvent('keydown', {{key: 'Enter', code: 'Enter', keyCode: 13, bubbles: true}}));
    target.dispatchEvent(new KeyboardEvent('keyup', {{key: 'Enter', code: 'Enter', keyCode: 13, bubbles: true}}));
  }}
  return {{ok: true, filled: target.tagName.toLowerCase(), length: val.length}};
}})()
"""


async def cmd_main(args: argparse.Namespace) -> Any:
    if args.cmd == "version":
        async with aiohttp.ClientSession() as s:
            return await cdp_http(s, "/json/version")

    if args.cmd == "tabs":
        async with aiohttp.ClientSession() as s:
            tabs = await get_tabs(s)
            return {
                "count": len(tabs),
                "tabs": [
                    {"index": i, "id": t.get("id"), "title": t.get("title"), "url": t.get("url")}
                    for i, t in enumerate(tabs)
                ],
            }

    if args.cmd == "open":
        async with aiohttp.ClientSession() as s:
            if args.new:
                enc = urllib.parse.quote(args.url, safe=":/?&=%#")
                tab = await cdp_http(s, f"/json/new?{enc}", method="PUT")
                return {"ok": True, "created": True, "id": tab.get("id"), "url": tab.get("url")}
        async def _nav(session, tab, cdp: CDPSession):
            await cdp.send("Page.enable")
            res = await cdp.send("Page.navigate", {"url": args.url})
            deadline = time.monotonic() + float(args.wait)
            while time.monotonic() < deadline:
                state = await cdp.eval_js("document.readyState")
                if state == "complete":
                    break
                await asyncio.sleep(0.25)
            info = await cdp.eval_js("({title: document.title, url: location.href, readyState: document.readyState})")
            return {"ok": True, "frameId": res.get("frameId"), **(info or {})}
        return await with_tab(args.tab, _nav)

    if args.cmd == "dom":
        return await with_tab(args.tab, lambda s, t, cdp: cdp.eval_js(DOM_JS))

    if args.cmd == "text":
        return await with_tab(
            args.tab,
            lambda s, t, cdp: cdp.eval_js(
                "({title: document.title, url: location.href, text: (document.body?.innerText || '').slice(0, 6000)})"
            ),
        )

    if args.cmd == "click":
        async def _click(session, tab, cdp: CDPSession):
            deadline = time.monotonic() + float(args.wait)
            js = make_click_js(args.query, args.index)
            while True:
                res = await cdp.eval_js(js)
                if res and res.get("ok"):
                    return res
                if time.monotonic() >= deadline:
                    return res or {"ok": False, "reason": "timeout"}
                await asyncio.sleep(0.3)
        return await with_tab(args.tab, _click)

    if args.cmd == "fill":
        return await with_tab(
            args.tab,
            lambda s, t, cdp: cdp.eval_js(make_fill_js(args.query, args.value, args.enter)),
        )

    if args.cmd == "wait":
        async def _wait(session, tab, cdp: CDPSession):
            t0 = time.monotonic()
            deadline = t0 + float(args.timeout)
            q_json = json.dumps(args.query.lower())
            js = f"(document.body?.innerText || '').toLowerCase().includes({q_json})"
            while time.monotonic() < deadline:
                found = await cdp.eval_js(js)
                if found:
                    return {"ok": True, "found": args.query, "ms": int((time.monotonic() - t0) * 1000)}
                await asyncio.sleep(0.3)
            return {"ok": False, "reason": "timeout", "query": args.query}
        return await with_tab(args.tab, _wait)

    if args.cmd == "eval":
        return await with_tab(args.tab, lambda s, t, cdp: cdp.eval_js(args.expr))

    raise ValueError(f"Unknown command: {args.cmd}")


def main() -> None:
    p = argparse.ArgumentParser(description="Android Chrome CDP Controller")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("version")
    sub.add_parser("tabs")

    sp = sub.add_parser("open")
    sp.add_argument("url")
    sp.add_argument("--new", action="store_true")
    sp.add_argument("--tab", type=int, default=0)
    sp.add_argument("--wait", type=float, default=10.0)

    for name in ("dom", "text"):
        sp = sub.add_parser(name)
        sp.add_argument("--tab", type=int, default=0)

    sp = sub.add_parser("click")
    sp.add_argument("query")
    sp.add_argument("--index", type=int, default=0)
    sp.add_argument("--wait", type=float, default=5.0)
    sp.add_argument("--tab", type=int, default=0)

    sp = sub.add_parser("fill")
    sp.add_argument("query")
    sp.add_argument("value")
    sp.add_argument("--enter", action="store_true")
    sp.add_argument("--tab", type=int, default=0)

    sp = sub.add_parser("wait")
    sp.add_argument("query")
    sp.add_argument("--timeout", type=float, default=15.0)
    sp.add_argument("--tab", type=int, default=0)

    sp = sub.add_parser("eval")
    sp.add_argument("expr")
    sp.add_argument("--tab", type=int, default=0)

    args = p.parse_args()
    out = asyncio.run(cmd_main(args))
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
