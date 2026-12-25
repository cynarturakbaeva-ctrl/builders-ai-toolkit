#!/data/data/com.termux/files/usr/bin/python3
"""
Gemini Neon Cloud Montage Automator (via Android Chrome CDP on 127.0.0.1:9222)
Uploads a zipped batch of 360p clips directly into Gemini Web (Task mode) using chunked JS DataTransfer,
waits for Gemini's cloud VM to finish 1080p Pro FFmpeg rendering, and downloads the final master MP4
via authenticated Chrome cookies.

Usage:
  python3 builders-ai/gemini_cloud_montage.py /sdcard/Movies/BuildersAI_PoolBunker_BA/clips_16.zip \
    --out /sdcard/Download/BuildersAI_Pool_Bunker_2min_1080p.mp4
"""

import argparse
import asyncio
import base64
import json
import os
import sys
import time
import aiohttp
import requests

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(SCRIPT_DIR)
sys.path.insert(0, os.path.join(REPO_ROOT, "android-control-mcp"))
sys.path.insert(0, SCRIPT_DIR)
import chrome_cdp
import flow_before_after as fba


DEFAULT_PROMPT = """I uploaded {zip_name} containing sequential 9:16 vertical construction timelapse clips (clip_01.mp4 .. clip_16.mp4, ~8s each, 360x640, 24fps, with native ASMR audio).

Please run Python/FFmpeg in your environment to create a crisp, viral-ready ~2-minute 1080x1920 vertical master video named `{out_name}` and make it downloadable:
1. Unzip {zip_name} and verify all clips in order.
2. Remove duplicate boundary frames (trim 0.167s head on chained same-camera cuts, 0.083s tail on all clips) for zero freeze/stutter.
3. Upscale cleanly from 360x640 to 1080x1920 (24fps) with Lanczos 3x + hqdn3d=1.5:1.5:4:4 + unsharp=5:5:0.75:5:5:0.0 + subtle cinematic color grading.
4. Stitch seamlessly with tight 0.083s xfade=fade on same-camera cuts and 0.292s xfade=fade on perspective shifts, synced audio acrossfade, 45 Hz highpass, 2-pass YouTube loudnorm (-14 to -15 LUFS), and 0.9s audio+video fade-out.
5. Encode as H.264 (libx264, crf 18, yuv420p, +faststart) + AAC 192k 48kHz stereo and provide `{out_name}` as a downloadable file.
6. Also generate a viral YouTube Title, Description with Chapters, Hashtags, and SEO Tags."""


async def run_cloud_montage(zip_path: str, out_path: str, prompt_text: str, timeout_sec: int) -> None:
    if not os.path.isfile(zip_path):
        raise FileNotFoundError(f"Zip not found: {zip_path}")

    async with aiohttp.ClientSession() as s:
        tabs = await chrome_cdp.get_tabs(s)
        g_idx = next((i for i, t in enumerate(tabs) if "gemini.google.com" in (t.get("url") or "")), None)
        if g_idx is None:
            raise RuntimeError("No open gemini.google.com tab found in Chrome.")

    print(f"Connected to Gemini tab #{g_idx}")
    zip_name = os.path.basename(zip_path)

    async def upload_and_send(session, tab, cdp):
        await fba.trusted_click_selector(cdp, 'button[aria-label="Close banner"]')
        await asyncio.sleep(0.25)
        await fba.trusted_click_button_text(cdp, "Task")
        await asyncio.sleep(0.5)
        await fba.trusted_click_selector(cdp, 'button[aria-label="Upload & tools"]')
        await asyncio.sleep(0.6)

        raw = open(zip_path, "rb").read()
        print(f"Injecting {zip_name} ({len(raw)/(1024*1024):.2f} MB)...")
        await cdp.eval_js("window.__zipChunks = []; true;")
        chunk_sz = 512 * 1024
        for off in range(0, len(raw), chunk_sz):
            b64 = base64.b64encode(raw[off:off + chunk_sz]).decode("ascii")
            await cdp.eval_js(f"window.__zipChunks.push({json.dumps(b64)}); true;")
        inj = await cdp.eval_js(f"""
        (() => {{
          const inp = Array.from(document.querySelectorAll('input[type="file"]')).find(i => (i.accept||'').includes('.zip'));
          if (!inp) return {{ok: false, reason: 'no_zip_input'}};
          const parts = window.__zipChunks.map(b64 => {{
            const s = atob(b64); const a = new Uint8Array(s.length);
            for (let i = 0; i < s.length; i++) a[i] = s.charCodeAt(i);
            return a;
          }});
          window.__zipChunks = null;
          const file = new File(parts, {json.dumps(zip_name)}, {{type: 'application/zip'}});
          const dt = new DataTransfer(); dt.items.add(file);
          inp.files = dt.files;
          inp.dispatchEvent(new Event('input', {{bubbles: true}}));
          inp.dispatchEvent(new Event('change', {{bubbles: true}}));
          return {{ok: true, size: file.size}};
        }})()
        """)
        if not inj or not inj.get("ok"):
            raise RuntimeError(f"Zip injection failed: {inj}")

        await cdp.send("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Escape", "windowsVirtualKeyCode": 27})
        await cdp.send("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Escape", "windowsVirtualKeyCode": 27})
        await asyncio.sleep(3.0)

        await cdp.eval_js("""
        (() => {
          const box = document.querySelector('rich-textarea [contenteditable="true"], [role="textbox"][contenteditable="true"], [contenteditable="true"], textarea');
          if (box) box.focus();
        })()
        """)
        await cdp.send("Input.insertText", {"text": prompt_text})
        await asyncio.sleep(0.5)
        await cdp.eval_js("if (document.activeElement && document.activeElement.blur) document.activeElement.blur();")
        await asyncio.sleep(0.6)

        send_xy = await cdp.eval_js("""
        (() => {
          const b = Array.from(document.querySelectorAll('button')).find(x =>
            /send|submit|отправить/i.test((x.getAttribute('aria-label')||'') + ' ' + (x.innerText||'')) && x.getBoundingClientRect().width > 10
          );
          if (!b) return null;
          const r = b.getBoundingClientRect();
          return {x: r.left + r.width/2, y: r.top + r.height/2};
        })()
        """)
        if not send_xy:
            raise RuntimeError("Send button not found")
        await fba.trusted_click_xy(cdp, send_xy["x"], send_xy["y"])
        print("Submitted cloud montage task to Gemini Neon.")

    await chrome_cdp.with_tab(g_idx, upload_and_send)

    # Poll until Gemini finishes and exposes <video src="...download...">
    t0 = time.monotonic()
    vid_url = None
    while time.monotonic() - t0 < timeout_sec:
        await asyncio.sleep(10)
        async def poll(session, tab, cdp):
            return await cdp.eval_js("""
            (() => {
              const stopBtn = Array.from(document.querySelectorAll('button')).find(b =>
                /stop|cancel|остановить/i.test((b.getAttribute('aria-label')||'') + ' ' + (b.innerText||'')) && b.getBoundingClientRect().width > 10
              );
              const vids = Array.from(document.querySelectorAll('video')).map(v => v.currentSrc || v.src || '').filter(Boolean);
              return {generating: !!stopBtn, vids};
            })()
            """)
        try:
            st = await chrome_cdp.with_tab(g_idx, poll)
            print(f"[{int(time.monotonic()-t0)}s] generating={st['generating']} vids={len(st['vids'])}", flush=True)
            if not st["generating"] and st["vids"]:
                vid_url = st["vids"][-1]
                break
        except Exception as e:
            print(f"[{int(time.monotonic()-t0)}s] poll retry: {e}", flush=True)

    if not vid_url:
        raise TimeoutError("Timed out waiting for Gemini Neon output video URL.")

    async def download_master(session, tab, cdp):
        ck = await cdp.send("Network.getCookies", {"urls": ["https://gemini.google.com", "https://google.com", "https://contribution.usercontent.google.com", "https://googleusercontent.com"]})
        sess = requests.Session()
        for c in ck.get("cookies") or []:
            sess.cookies.set(c["name"], c["value"], domain=c.get("domain", "").lstrip("."))
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        with sess.get(vid_url, stream=True, timeout=180) as r:
            r.raise_for_status()
            total = 0
            with open(out_path, "wb") as f:
                for chunk in r.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        f.write(chunk)
                        total += len(chunk)
        print(f"Downloaded master video: {out_path} ({total/(1024*1024):.2f} MB)")

    await chrome_cdp.with_tab(g_idx, download_master)


def main() -> None:
    p = argparse.ArgumentParser(description="Gemini Neon Cloud Montage Automator")
    p.add_argument("zip_path", help="Path to clips_16.zip")
    p.add_argument("--out", required=True, help="Output MP4 path")
    p.add_argument("--timeout", type=int, default=600)
    args = p.parse_args()
    prompt = DEFAULT_PROMPT.format(zip_name=os.path.basename(args.zip_path), out_name=os.path.basename(args.out))
    asyncio.run(run_cloud_montage(args.zip_path, args.out, prompt, args.timeout))


if __name__ == "__main__":
    main()
