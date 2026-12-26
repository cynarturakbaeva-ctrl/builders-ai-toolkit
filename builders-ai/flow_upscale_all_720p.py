#!/data/data/com.termux/files/usr/bin/python3
"""
Autonomous Google Flow Web Free 720p AI Upscaler & Downloader (0 credits, 0 LLM quota!)
Iterates through all clips in a Flow project, opens each video tile by thumbnail URL base,
clicks More options -> Download media -> 720p Upscaled, waits for the 720x1280 (~4.5 Mbps)
MP4 to arrive in /sdcard/Download/, and moves it cleanly to `<out_dir>/clip_XX.mp4`.

Usage:
  python3 -u ~/builders-ai/flow_upscale_all_720p.py --from 2 --to 16
"""

import argparse
import asyncio
import glob
import json
import os
import shutil
import subprocess
import sys
import time
from typing import Any, Dict, List

sys.path.insert(0, "/data/data/com.termux/files/home/android-control-mcp")
sys.path.insert(0, "/data/data/com.termux/files/home/builders-ai")
import chrome_cdp
import flow_before_after as fba

PROJECT_URL = "https://flow.google.com/u/8/project/13f5b499-f111-4a1d-bd06-2b8706b7cff0"
GALLERY_JSON = "/sdcard/Movies/BuildersAI_PoolBunker_BA/gallery_videos.json"
OUT_DIR = "/sdcard/Movies/BuildersAI_PoolBunker_720p"
DL_DIR = "/sdcard/Download"


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def probe_wh_br(path: str) -> Dict[str, Any]:
    try:
        out = subprocess.check_output(
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=width,height,bit_rate:format=duration",
                "-of", "json", path,
            ],
            text=True,
            timeout=15,
        )
        d = json.loads(out)
        s = (d.get("streams") or [{}])[0]
        f = d.get("format") or {}
        return {
            "w": int(s.get("width") or 0),
            "h": int(s.get("height") or 0),
            "kbps": int(int(s.get("bit_rate") or 0) / 1000),
            "dur": float(f.get("duration") or 0.0),
        }
    except Exception:
        return {"w": 0, "h": 0, "kbps": 0, "dur": 0.0}


async def ensure_on_grid(cdp: chrome_cdp.CDPSession) -> None:
    url = await cdp.eval_js("location.href") or ""
    if "/edit/" in url:
        await fba.trusted_click_selector(cdp, 'button[aria-label="Back button to go to previous page"]')
        await asyncio.sleep(1.5)
        url = await cdp.eval_js("location.href") or ""
    if "13f5b499-f111-4a1d-bd06-2b8706b7cff0" not in url or "/edit/" in url:
        await cdp.send("Page.navigate", {"url": PROJECT_URL})
        await asyncio.sleep(4.5)


async def open_video_by_thumb_base(cdp: chrome_cdp.CDPSession, thumb_base: str) -> bool:
    await cdp.eval_js(
        """
        (() => {
          const vp = document.querySelector('cdk-virtual-scroll-viewport.page-container, cdk-virtual-scroll-viewport');
          if (vp) { vp.scrollTop = 0; vp.dispatchEvent(new Event('scroll', {bubbles:true})); }
        })()
        """
    )
    await asyncio.sleep(0.4)
    for _ in range(25):
        xy = await cdp.eval_js(
            f"""
            (() => {{
              const base = {json.dumps(thumb_base)};
              const imgs = Array.from(document.querySelectorAll('img[alt="Generated video thumbnail"]'));
              const hit = imgs.find(i => (i.src||'').split('?')[0].split('=')[0] === base);
              if (!hit) return null;
              hit.scrollIntoView({{block: 'center'}});
              const r = hit.getBoundingClientRect();
              if (r.width < 20 || r.height < 20 || r.top < 40 || r.top > 600) return null;
              return {{x: r.left + r.width/2, y: r.top + r.height/2}};
            }})()
            """
        )
        if xy:
            await fba.trusted_click_xy(cdp, xy["x"], xy["y"])
            await asyncio.sleep(2.2)
            cur = await cdp.eval_js("location.href") or ""
            if "/edit/" in cur:
                return True
        at_end = await cdp.eval_js(
            """
            (() => {
              const vp = document.querySelector('cdk-virtual-scroll-viewport.page-container, cdk-virtual-scroll-viewport');
              if (!vp) return true;
              const prev = vp.scrollTop;
              vp.scrollTop += 340;
              vp.dispatchEvent(new Event('scroll', {bubbles: true}));
              return vp.scrollTop === prev;
            })()
            """
        )
        if at_end:
            break
        await asyncio.sleep(0.3)
    return False


async def upscale_one_clip(cid: int, thumb_base: str, title: str, tab_idx: int) -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    out_path = os.path.join(OUT_DIR, f"clip_{cid:02d}.mp4")
    if os.path.isfile(out_path):
        info = probe_wh_br(out_path)
        if info["w"] >= 700 and info["dur"] > 5.0:
            log(f"Skip Clip {cid:02d} (already 720p: {info['w']}x{info['h']} {info['kbps']}kbps)")
            return

    for attempt in (1, 2, 3):
        t0 = time.monotonic()
        try:
            async def _run(session, tab, cdp):
                log(f"=== Clip {cid:02d} (attempt {attempt}) — {title[:45]} ===")
                await ensure_on_grid(cdp)
                opened = await open_video_by_thumb_base(cdp, thumb_base)
                if not opened:
                    raise RuntimeError(f"Could not locate/open video tile {thumb_base[-28:]}")

                # Wait for top More options button
                more_xy = None
                for _ in range(10):
                    more_xy = await cdp.eval_js(
                        """
                        (() => {
                          const btns = Array.from(document.querySelectorAll('button[aria-label="More options"]'));
                          const top = btns.find(b => b.getBoundingClientRect().top < 120 && b.getBoundingClientRect().width > 10) || btns[0];
                          if (!top) return null;
                          const r = top.getBoundingClientRect();
                          return {x: r.left + r.width/2, y: r.top + r.height/2};
                        })()
                        """
                    )
                    if more_xy:
                        break
                    await asyncio.sleep(0.3)
                if not more_xy:
                    raise RuntimeError("More options button not found")

                before_files = set(glob.glob(os.path.join(DL_DIR, "*.mp4")))
                await fba.trusted_click_xy(cdp, more_xy["x"], more_xy["y"])
                await asyncio.sleep(0.65)

                r_dl = await fba.trusted_click_button_text(cdp, "Download media")
                if not r_dl.get("ok"):
                    raise RuntimeError(f"Download media click failed: {r_dl}")
                await asyncio.sleep(0.65)

                r_720 = await fba.trusted_click_button_text(cdp, "720p Upscaled")
                if not r_720.get("ok"):
                    raise RuntimeError(f"720p Upscaled click failed: {r_720}")
                log(f"  Triggered 720p Upscaled, waiting for download...")

                # Poll /sdcard/Download for new completed .mp4 (ignore .crdownload)
                dl_file = None
                poll0 = time.monotonic()
                while time.monotonic() - poll0 < 120.0:
                    await asyncio.sleep(2.0)
                    now_files = set(glob.glob(os.path.join(DL_DIR, "*.mp4")))
                    fresh = sorted(now_files - before_files, key=os.path.getmtime)
                    if fresh:
                        cand = fresh[-1]
                        # Ensure file finished writing (size stable across 1.2s)
                        s1 = os.path.getsize(cand)
                        await asyncio.sleep(1.2)
                        s2 = os.path.getsize(cand)
                        if s2 > 500000 and s1 == s2:
                            dl_file = cand
                            break
                    el = int(time.monotonic() - poll0)
                    if el in (20, 45, 75, 100):
                        log(f"  upscaling ({el}s)...")

                if not dl_file:
                    raise TimeoutError(f"720p Upscaled download timed out for Clip {cid:02d}")

                shutil.move(dl_file, out_path)
                info = probe_wh_br(out_path)
                mb = os.path.getsize(out_path) / (1024 * 1024)
                log(
                    f"  ✅ Clip {cid:02d} 720p SAVED in {int(time.monotonic()-t0)}s: "
                    f"{info['w']}x{info['h']} | {info['kbps']} kbps | {mb:.2f} MB | {info['dur']:.2f}s"
                )
                if info["w"] < 700 or info["dur"] < 5.0:
                    os.remove(out_path)
                    raise RuntimeError(f"Downloaded file not 720p: {info}")

                # Navigate back to project grid
                await fba.trusted_click_selector(cdp, 'button[aria-label="Back button to go to previous page"]')
                await asyncio.sleep(1.2)

            await chrome_cdp.with_tab(tab_idx, _run)
            return
        except Exception as e:
            log(f"  ⚠️ Clip {cid:02d} attempt {attempt} failed: {e}")
            await asyncio.sleep(3.0)
    raise RuntimeError(f"Clip {cid:02d} failed after 3 attempts")


async def main_async(from_id: int, to_id: int, tab_idx: int) -> None:
    raw = json.load(open(GALLERY_JSON, "r", encoding="utf-8"))
    ordered = list(reversed(raw))  # index 0 = old Clip 01, index 1..15 = Clip 02..16
    t_all = time.monotonic()
    for cid in range(from_id, min(to_id, len(ordered)) + 1):
        item = ordered[cid - 1]
        base = item["src"].split("?")[0].split("=")[0]
        await upscale_one_clip(cid, base, item.get("title", ""), tab_idx)
    log(f"🎉 ALL REQUESTED 720p UPSCALED CLIPS DONE in {int(time.monotonic()-t_all)}s!")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--from", dest="from_id", type=int, default=2)
    p.add_argument("--to", dest="to_id", type=int, default=16)
    p.add_argument("--tab", type=int, default=0)
    args = p.parse_args()
    asyncio.run(main_async(args.from_id, args.to_id, args.tab))


if __name__ == "__main__":
    main()
