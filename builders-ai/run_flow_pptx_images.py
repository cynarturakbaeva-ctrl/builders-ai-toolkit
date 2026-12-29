#!/usr/bin/env python3
"""Generate 16:9 presentation artworks in Google Flow Web (0 credits) via Chrome DevTools CDP."""
import argparse
import asyncio
import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
sys.path.insert(0, str(REPO_ROOT / "android-control-mcp"))
sys.path.insert(0, str(HERE))
import chrome_cdp
import flow_before_after as fba

CDP_HEADERS = {"Host": "localhost"}


def find_flow_tab_idx(account_hint: str = ""):
    req = urllib.request.Request("http://127.0.0.1:9222/json/list", headers=CDP_HEADERS)
    tabs = [t for t in json.loads(urllib.request.urlopen(req, timeout=5).read()) if t.get("type") == "page"]
    if account_hint:
        for i, t in enumerate(tabs):
            if f"flow.google.com/{account_hint}" in t.get("url", ""):
                return i, t
    for i, t in enumerate(tabs):
        if "flow.google.com" in t.get("url", ""):
            return i, t
    raise RuntimeError("No Google Flow tab found in Android Chrome (open labs.google/fx/tools/flow or flow.google.com)")


async def ensure_english_ui(idx: int):
    async def _fn(session, tab, cdp):
        url = tab.get("url", "")
        trig = await cdp.eval_js('document.querySelector(\'button[aria-label="Settings trigger"]\')?.innerText || ""')
        print(f"Tab #{idx} url={url[:80]} trig={trig!r}", flush=True)
        if not trig and "hl=en" not in url:
            sep = "&" if "?" in url else "?"
            await cdp.send("Page.navigate", {"url": url + sep + "hl=en"})
            await asyncio.sleep(5)
            trig = await cdp.eval_js('document.querySelector(\'button[aria-label="Settings trigger"]\')?.innerText || ""')
            print(f"After hl=en trig={trig!r}", flush=True)
        await cdp.eval_js("""(() => {
            for (const b of document.querySelectorAll('button')) {
                const t = (b.innerText || '').trim().toLowerCase();
                if (t === 'i agree' || t === 'continue' || t === 'got it' || t === 'dismiss') b.click();
            }
        })()""")

    await chrome_cdp.with_tab(idx, _fn)


async def main():
    ap = argparse.ArgumentParser(description="Generate 0-credit 16:9 artworks in Google Flow Web via Chrome CDP")
    ap.add_argument(
        "plan",
        nargs="?",
        default=str(HERE / "project_kazakh_history_pptx.json"),
        help="Path to keyframes JSON plan",
    )
    ap.add_argument("--account", default="", help="Optional Google Flow account path hint (e.g. u/4)")
    ap.add_argument("--cooldown", type=float, default=7.0, help="Calm cooldown seconds between generations")
    args = ap.parse_args()

    try:
        subprocess.run(
            ["adb", "shell", "am start -n com.android.chrome/com.google.android.apps.chrome.Main"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
        )
    except Exception:
        pass

    with open(args.plan, "r", encoding="utf-8") as f:
        plan = json.load(f)
    state_path = os.path.join(plan["work_dir"], "state.json")

    idx, tab = find_flow_tab_idx(args.account)
    print(f"Found Flow tab #{idx}: {tab['url']}", flush=True)
    await ensure_english_ui(idx)

    for kf in plan["keyframes"]:
        idx, _ = find_flow_tab_idx(args.account)
        await fba.run_keyframes_stage(plan, state_path, idx, {kf["id"]})
        print(f"Calm cooldown {args.cooldown:.0f}s after {kf['id']}...", flush=True)
        await asyncio.sleep(args.cooldown)

    print(f"ALL_{len(plan['keyframes'])}_FLOW_ARTWORKS_GENERATED!", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
