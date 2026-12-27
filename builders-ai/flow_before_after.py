#!/data/data/com.termux/files/home/builders-ai/flow_before_after.py
"""
Builders AI — Autonomous Before/After (Start -> End) Google Flow Web Director v2.0
Zero LLM quota per keyframe/clip, zero screenshots, zero Android PhotoPicker!

Stage 1 (`--stage keyframes`):
  - Generates all Before/After keyframes in Nano Banana 3 (9:16, 1k, x1 = 0 credits!).
  - Each chained keyframe attaches the previous keyframe directly from Flow's built-in
    project asset picker by exact image URL (100% camera & background lock!).
  - Downloads every keyframe PNG locally and builds `kf_collage.jpg` for 1-glance QC.

Stage 2 (`--stage videos`):
  - Switches Flow Web to Video · Frames · 9:16 · Omni 1.2 Flash · 360p · x1 (8 credits/clip).
  - For every clip, selects exact Start (BEFORE) and End (AFTER) keyframes from Flow's
    project picker by URL, inserts motion/ASMR prompt via trusted CDP Input.insertText,
    clicks Start generation via trusted CDP mouse event, polls for new <video> (or retries
    automatically on Flow's transient "Failed" error), and downloads MP4 directly from Chrome!

Usage:
  python3 -u ~/builders-ai/flow_before_after.py ~/builders-ai/project_pool_bunker_keyframes.json --stage keyframes
  python3 -u ~/builders-ai/flow_before_after.py ~/builders-ai/project_pool_bunker_keyframes.json --stage videos
"""

import argparse
import asyncio
import base64
import json
import os
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Set

import requests
from PIL import Image, ImageDraw

sys.path.insert(0, "/data/data/com.termux/files/home/android-control-mcp")
import chrome_cdp


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def load_state(path: str) -> Dict[str, Any]:
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"keyframes": {}, "clips": {}}


def save_state(path: str, state: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def ffprobe_duration(path: str) -> float:
    try:
        out = subprocess.check_output(
            [
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", path,
            ],
            text=True,
            timeout=15,
        ).strip()
        return float(out)
    except Exception:
        return 0.0


async def trusted_click_xy(cdp: chrome_cdp.CDPSession, x: float, y: float) -> None:
    await cdp.send("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1})
    await asyncio.sleep(0.05)
    await cdp.send("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1})


async def trusted_click_selector(cdp: chrome_cdp.CDPSession, selector: str) -> Dict[str, Any]:
    xy = await cdp.eval_js(
        f"""
        (() => {{
          const el = document.querySelector({json.dumps(selector)});
          if (!el) return null;
          el.scrollIntoView({{block: 'center', inline: 'center'}});
          const r = el.getBoundingClientRect();
          if (r.width < 1 || r.height < 1) return null;
          return {{x: r.left + r.width/2, y: r.top + r.height/2, disabled: !!(el.disabled || el.getAttribute('aria-disabled') === 'true')}};
        }})()
        """
    )
    if not xy:
        return {"ok": False, "reason": "not_found", "selector": selector}
    if xy.get("disabled"):
        return {"ok": False, "reason": "disabled", "selector": selector}
    await trusted_click_xy(cdp, xy["x"], xy["y"])
    return {"ok": True, **xy}


async def trusted_click_button_text(cdp: chrome_cdp.CDPSession, exact_text: str) -> Dict[str, Any]:
    xy = await cdp.eval_js(
        f"""
        (() => {{
          const target = {json.dumps(exact_text.lower().strip())};
          const btns = Array.from(document.querySelectorAll('button'));
          const b = btns.find(el => {{
            const r = el.getBoundingClientRect();
            if (r.width < 2 || r.height < 2) return false;
            return (el.innerText || '').replace(/\\s+/g, ' ').trim().toLowerCase() === target;
          }}) || btns.find(el => {{
            const r = el.getBoundingClientRect();
            if (r.width < 2 || r.height < 2) return false;
            return (el.innerText || '').replace(/\\s+/g, ' ').trim().toLowerCase().includes(target);
          }});
          if (!b) return null;
          b.scrollIntoView({{block: 'center', inline: 'center'}});
          const r = b.getBoundingClientRect();
          return {{x: r.left + r.width/2, y: r.top + r.height/2, text: (b.innerText||'').replace(/\\s+/g,' ').trim()}};
        }})()
        """
    )
    if not xy:
        return {"ok": False, "reason": "not_found", "text": exact_text}
    await trusted_click_xy(cdp, xy["x"], xy["y"])
    return {"ok": True, **xy}


async def clear_attached_chips(cdp: chrome_cdp.CDPSession) -> None:
    """Remove any attached ingredient/frame chips in the prompt composer before next generation."""
    for _ in range(4):
        removed = await cdp.eval_js(
            """
            (() => {
              // Remove buttons inside prompt area (y > 420) that have close/remove aria or tiny close icon next to chip
              const btns = Array.from(document.querySelectorAll('button'));
              for (const b of btns) {
                const r = b.getBoundingClientRect();
                if (r.width < 2 || r.height < 2 || r.top < 380) continue;
                const aria = (b.getAttribute('aria-label') || '').toLowerCase();
                const txt = (b.innerText || '').trim().toLowerCase();
                if (aria.includes('remove') || aria.includes('clear') || aria.includes('delete') || txt === 'cancel' || (txt === 'close' && r.width < 36 && r.top > 420 && r.top < 590)) {
                  b.click();
                  return true;
                }
              }
              return false;
            })()
            """
        )
        if not removed:
            break
        await asyncio.sleep(0.2)


async def set_prompt_trusted(cdp: chrome_cdp.CDPSession, prompt: str) -> Dict[str, Any]:
    xy = await cdp.eval_js(
        """
        (() => {
          const box = document.querySelector('[role="textbox"][aria-label="What do you want to create?"]')
                   || document.querySelector('[contenteditable="true"][role="textbox"]')
                   || document.querySelector('[contenteditable="true"]');
          if (!box) return null;
          box.scrollIntoView({block: 'center'});
          const r = box.getBoundingClientRect();
          box.focus();
          const sel = window.getSelection();
          const range = document.createRange();
          range.selectNodeContents(box);
          sel.removeAllRanges();
          sel.addRange(range);
          return {x: r.left + Math.min(40, r.width/2), y: r.top + Math.min(20, r.height/2)};
        })()
        """
    )
    if not xy:
        return {"ok": False, "reason": "no_prompt_box"}
    await cdp.send("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Backspace", "windowsVirtualKeyCode": 8})
    await cdp.send("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Backspace", "windowsVirtualKeyCode": 8})
    await asyncio.sleep(0.1)
    await cdp.send("Input.insertText", {"text": prompt})
    await asyncio.sleep(0.35)
    # Blur textbox so Android soft keyboard closes and submit button settles at stable coordinates!
    length = await cdp.eval_js(
        """
        (() => {
          const box = document.querySelector('[role="textbox"][aria-label="What do you want to create?"]')
                   || document.querySelector('[contenteditable="true"]');
          const len = box ? (box.innerText || '').trim().length : 0;
          if (box) box.blur();
          if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
          return len;
        })()
        """
    )
    await asyncio.sleep(0.6)
    return {"ok": True, "len": int(length or 0)}


async def submit_and_verify(cdp: chrome_cdp.CDPSession) -> Dict[str, Any]:
    """Click Start generation using trusted CDP mouse event and verify prompt cleared or Queued appeared."""
    for try_idx in range(4):
        # Ensure keyboard is closed and viewport settled
        await cdp.eval_js("if (document.activeElement && document.activeElement.blur) document.activeElement.blur();")
        await asyncio.sleep(0.35)
        go = await trusted_click_selector(cdp, 'button[aria-label="Start generation"]')
        if not go.get("ok"):
            await asyncio.sleep(0.5)
            continue
        # Wait up to 3s for prompt box to clear or Queued/% to appear
        for _ in range(8):
            await asyncio.sleep(0.4)
            st = await cdp.eval_js(
                """
                (() => {
                  const box = document.querySelector('[role="textbox"][aria-label="What do you want to create?"]');
                  const rem = box ? (box.innerText || '').trim().length : 0;
                  const txt = document.body.innerText || '';
                  return {rem, queued: /Queued|\\b\\d{1,3}%/.test(txt)};
                })()
                """
            )
            if st and (st.get("rem", 999) < 10 or st.get("queued")):
                return {"ok": True, "try": try_idx + 1, **go, **st}
        log(f"  Submit try {try_idx + 1} did not clear prompt (xy={go.get('x')},{go.get('y')}), retrying...")
    return {"ok": False, "reason": "submit_did_not_trigger"}


async def pick_asset_by_url(cdp: chrome_cdp.CDPSession, target_url: str) -> Dict[str, Any]:
    """Inside an open Flow asset picker overlay (Add ingredients / Start / End), click the exact asset matching target_url."""
    # Match base /asb/<ID> ignoring query params and Google image size suffix (=s512-rw vs =s128-rw)
    key = target_url.split("?")[0].split("=")[0]
    # Reset the picker's cdk-virtual-scroll-viewport (the one containing .asset-thumbnail, i.e. last viewport)
    await cdp.eval_js(
        """
        (() => {
          const vps = Array.from(document.querySelectorAll('cdk-virtual-scroll-viewport'));
          const vp = vps.find(v => v.querySelector('.asset-thumbnail')) || vps[vps.length - 1];
          if (vp) {
            vp.scrollTop = 0;
            vp.dispatchEvent(new Event('scroll', {bubbles: true}));
          }
        })()
        """
    )
    await asyncio.sleep(0.25)
    for scroll_try in range(45):
        xy = await cdp.eval_js(
            f"""
            (() => {{
              const key = {json.dumps(key)};
              const matchUrl = (u) => (u || '').split('?')[0].split('=')[0] === key;
              const imgs = Array.from(document.querySelectorAll('.asset-thumbnail img'));
              const hit = imgs.find(i => matchUrl(i.src));
              if (!hit) return null;
              hit.scrollIntoView({{block: 'center'}});
              const target = hit.closest('button,[role="button"],[role="option"],.asset-list-item,li,a') || hit;
              const r = target.getBoundingClientRect();
              if (r.width < 10 || r.height < 10 || r.top < 30 || r.top > 780) return null;
              return {{x: r.left + r.width/2, y: r.top + r.height/2, w: Math.round(r.width), h: Math.round(r.height)}};
            }})()
            """
        )
        if xy:
            await trusted_click_xy(cdp, xy["x"], xy["y"])
            await asyncio.sleep(0.6)
            return {"ok": True, **xy}
        # Scroll the picker's cdk-virtual-scroll-viewport down
        await cdp.eval_js(
            """
            (() => {
              const vps = Array.from(document.querySelectorAll('cdk-virtual-scroll-viewport'));
              const vp = vps.find(v => v.querySelector('.asset-thumbnail')) || vps[vps.length - 1];
              if (vp) {
                vp.scrollTop += 220;
                vp.dispatchEvent(new Event('scroll', {bubbles: true}));
              }
            })()
            """
        )
        await asyncio.sleep(0.25)
    return {"ok": False, "reason": "asset_not_found_in_picker", "key": key[-30:]}


async def ensure_image_mode(cdp: chrome_cdp.CDPSession, aspect: str = "9:16") -> None:
    trig = await cdp.eval_js("document.querySelector('button[aria-label=\"Settings trigger\"]')?.innerText.replace(/\\s+/g,' ').trim() || ''")
    want_icon = "crop_9_16" if aspect == "9:16" else "crop_16_9"
    if "Nano Banana" in (trig or "") and want_icon in (trig or "") and "x1" in (trig or ""):
        return
    await trusted_click_selector(cdp, 'button[aria-label="Settings trigger"]')
    await asyncio.sleep(0.45)
    await trusted_click_button_text(cdp, "image Image")
    await asyncio.sleep(0.3)
    await trusted_click_button_text(cdp, "1k")
    await asyncio.sleep(0.25)
    await trusted_click_button_text(cdp, "x1")
    await asyncio.sleep(0.25)
    ar_aria = await cdp.eval_js("document.querySelector('button[aria-label^=\"Aspect ratio\"]')?.getAttribute('aria-label') || ''")
    if ar_aria and aspect not in ar_aria:
        await trusted_click_selector(cdp, 'button[aria-label^="Aspect ratio"]')
        await asyncio.sleep(0.35)
        await trusted_click_button_text(cdp, aspect)
        await asyncio.sleep(0.3)
    await trusted_click_selector(cdp, 'button[aria-label="Settings trigger"]')
    await asyncio.sleep(0.35)


async def ensure_video_frames_mode(cdp: chrome_cdp.CDPSession, resolution: str = "360p", aspect: str = "9:16", duration_sec: int = 8) -> None:
    trig = await cdp.eval_js("document.querySelector('button[aria-label=\"Settings trigger\"]')?.innerText.replace(/\\s+/g,' ').trim() || ''")
    want_icon = "crop_9_16" if aspect == "9:16" else "crop_16_9"
    want_dur = f"{duration_sec}s"
    has_frames_bar = await cdp.eval_js(
        "!!document.querySelector('button[aria-label=\"Swap first and last frames\"]')"
    )
    if "Video" in (trig or "") and resolution in (trig or "") and want_dur in (trig or "") and want_icon in (trig or "") and "x1" in (trig or "") and has_frames_bar:
        return
    await trusted_click_selector(cdp, 'button[aria-label="Settings trigger"]')
    await asyncio.sleep(0.45)
    for lbl in ("videocam Video", "crop_free Frames", f"{want_icon} {aspect}", resolution, "x1"):
        await trusted_click_button_text(cdp, lbl)
        await asyncio.sleep(0.25)
    # Set Length range slider (Flow Omni 1.2 Flash: min=0 -> 3s, step=1 -> val = duration_sec - 3, max=12 -> 15s)
    await cdp.eval_js(
        f"""
        (() => {{
          const rng = document.querySelector('input[type="range"][aria-label="Length"]') || document.querySelector('input[type="range"]');
          if (!rng) return false;
          const mn = Number(rng.min || 0), mx = Number(rng.max || 12);
          const targetIdx = Math.max(mn, Math.min(mx, {int(duration_sec)} - 3));
          const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
          setter.call(rng, String(targetIdx));
          rng.dispatchEvent(new Event('input', {{bubbles: true}}));
          rng.dispatchEvent(new Event('change', {{bubbles: true}}));
          return rng.value;
        }})()
        """
    )
    await asyncio.sleep(0.3)
    await trusted_click_selector(cdp, 'button[aria-label="Settings trigger"]')
    await asyncio.sleep(0.35)


async def download_url_from_browser(cdp: chrome_cdp.CDPSession, src: str, out_path: str) -> int:
    meta = await cdp.eval_js(
        f"""
        (async () => {{
          const resp = await fetch({json.dumps(src)}, {{credentials: 'include'}});
          if (!resp.ok) throw new Error('HTTP ' + resp.status);
          const buf = await resp.arrayBuffer();
          window.__dlBytes = new Uint8Array(buf);
          return {{ok: true, size: window.__dlBytes.length}};
        }})()
        """,
        await_promise=True,
    )
    total = int(meta["size"])
    chunk_size = 512 * 1024
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "wb") as f:
        offset = 0
        while offset < total:
            end = min(offset + chunk_size, total)
            b64_chunk = await cdp.eval_js(
                f"""
                (() => {{
                  const slice = window.__dlBytes.subarray({offset}, {end});
                  let s = '';
                  const step = 0x8000;
                  for (let i = 0; i < slice.length; i += step) {{
                    s += String.fromCharCode.apply(null, slice.subarray(i, i + step));
                  }}
                  return btoa(s);
                }})()
                """
            )
            f.write(base64.b64decode(b64_chunk))
            offset = end
    await cdp.eval_js("window.__dlBytes = null; true;")
    return total


def build_kf_collage(plan: Dict[str, Any], state: Dict[str, Any]) -> str:
    work_dir = plan["work_dir"]
    kfs = plan["keyframes"]
    aspect = plan.get("aspect", "9:16")
    cols = 4 if aspect == "16:9" else 6
    rows = (len(kfs) + cols - 1) // cols
    tw, th, hh = (240, 135, 22) if aspect == "16:9" else (150, 266, 22)
    canvas = Image.new("RGB", (cols * tw, rows * (th + hh)), (18, 18, 22))
    draw = ImageDraw.Draw(canvas)
    for idx, kf in enumerate(kfs):
        r, c = divmod(idx, cols)
        x0, y0 = c * tw, r * (th + hh)
        draw.rectangle([x0, y0, x0 + tw, y0 + hh], fill=(32, 36, 48))
        draw.text((x0 + 6, y0 + 4), kf["id"], fill=(245, 245, 250))
        local = (state.get("keyframes") or {}).get(kf["id"], {}).get("local_path")
        if local and os.path.isfile(local):
            im = Image.open(local).convert("RGB").resize((tw, th), Image.LANCZOS)
            canvas.paste(im, (x0, y0 + hh))
            im.close()
    out = os.path.join(work_dir, "kf_collage.jpg")
    canvas.save(out, quality=85)
    log(f"Keyframe collage saved: {out} ({os.path.getsize(out)/1024:.0f} KB)")
    return out


async def run_keyframes_stage(plan: Dict[str, Any], state_path: str, tab_idx: int, only_ids: Optional[Set[str]]) -> None:
    work_dir = plan["work_dir"]
    os.makedirs(work_dir, exist_ok=True)
    state = load_state(state_path)
    aspect = plan.get("aspect", "9:16")

    async def _worker(session, tab, cdp):
        log(f"Keyframes stage connected: {tab.get('title')} ({tab.get('url')})")
        # Ensure kf_00 local file is downloaded if URL already exists in state
        for kf in plan["keyframes"]:
            kid = kf["id"]
            if only_ids and kid not in only_ids:
                continue
            existing = state["keyframes"].get(kid)
            if existing and existing.get("url"):
                lp = os.path.join(work_dir, f"{kid}.png")
                if not os.path.isfile(lp):
                    try:
                        sz = await download_url_from_browser(cdp, existing["url"], lp)
                        existing["local_path"] = lp
                        save_state(state_path, state)
                        log(f"Downloaded existing {kid} ({sz/1024:.1f} KB)")
                    except Exception as e:
                        log(f"Warn downloading {kid}: {e}")
                log(f"Skip {kid} (already generated)")
                continue

            t0 = time.monotonic()
            log(f"=== Generating Keyframe {kid} (ref={kf.get('ref')}) ===")
            await ensure_image_mode(cdp, aspect=aspect)
            await clear_attached_chips(cdp)
            await asyncio.sleep(0.25)

            # Snapshot existing generated gallery image URLs
            before = set(
                await cdp.eval_js(
                    "Array.from(document.querySelectorAll('img')).filter(i=>i.naturalWidth>200 && (i.src||'').includes('/asb/')).map(i=>i.src)"
                )
                or []
            )

            # Attach reference keyframe if chained
            ref_id = kf.get("ref")
            if ref_id:
                ref_url = (state["keyframes"].get(ref_id) or {}).get("url")
                if not ref_url:
                    raise RuntimeError(f"Missing reference keyframe URL for {ref_id}")
                await trusted_click_selector(cdp, 'button[aria-label="Add ingredients to the prompt box"]')
                await asyncio.sleep(0.7)
                pk = await pick_asset_by_url(cdp, ref_url)
                log(f"  Attached ref {ref_id}: {pk}")
                if not pk.get("ok"):
                    raise RuntimeError(f"Could not attach {ref_id}: {pk}")
                # Close picker if still open
                await cdp.eval_js(chrome_cdp.make_click_js('[aria-label="Close"]'))
                await asyncio.sleep(0.3)

            # Fill prompt & trusted click Start generation with verification
            pr = await set_prompt_trusted(cdp, kf["prompt"])
            log(f"  Prompt len={pr.get('len')}")
            go = await submit_and_verify(cdp)
            log(f"  Submit: {go}")
            if not go or not go.get("ok"):
                raise RuntimeError(f"Submit failed for {kid}: {go}")

            # Wait up to 65s for new /asb/ image
            new_url = None
            poll0 = time.monotonic()
            while time.monotonic() - poll0 < 65.0:
                await asyncio.sleep(2.0)
                imgs = await cdp.eval_js(
                    "Array.from(document.querySelectorAll('img')).filter(i=>i.naturalWidth>200 && (i.src||'').includes('/asb/')).map(i=>({src:i.src, w:i.naturalWidth, h:i.naturalHeight}))"
                ) or []
                fresh = [i for i in imgs if i["src"] not in before]
                if fresh:
                    new_url = fresh[0]["src"]
                    log(f"  ✅ {kid} READY in {int(time.monotonic()-poll0)}s ({fresh[0]['w']}x{fresh[0]['h']})")
                    break
            if not new_url:
                raise TimeoutError(f"Keyframe {kid} timed out")

            lp = os.path.join(work_dir, f"{kid}.png")
            sz = await download_url_from_browser(cdp, new_url, lp)
            state["keyframes"][kid] = {
                "url": new_url,
                "local_path": lp,
                "size": sz,
                "elapsed_sec": round(time.monotonic() - t0, 1),
            }
            save_state(state_path, state)
            await asyncio.sleep(0.6)

    await chrome_cdp.with_tab(tab_idx, _worker)
    build_kf_collage(plan, load_state(state_path))
    log("🎉 ALL KEYFRAMES COMPLETE!")


async def download_video_via_cookies(cdp: chrome_cdp.CDPSession, thumb_or_vid_url: str, out_path: str) -> int:
    """Convert Flow thumbnail URL (...=s512-rw?authuser=8) to direct MP4 URL (...=mm,18,15?authuser=8) and download via Chrome cookies."""
    base = thumb_or_vid_url.split("?")[0].split("=")[0]
    qs = thumb_or_vid_url.split("?", 1)[1] if "?" in thumb_or_vid_url else "authuser=8"
    vid_url = f"{base}=mm,18,15?{qs}"

    ck = await cdp.send(
        "Network.getCookies",
        {"urls": ["https://flow.google.com", "https://google.com", "https://googleusercontent.com", "https://lh3.googleusercontent.com"]},
    )
    sess = requests.Session()
    for c in ck.get("cookies") or []:
        sess.cookies.set(c["name"], c["value"], domain=c.get("domain", "").lstrip("."))

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    resp = await asyncio.to_thread(sess.get, vid_url, timeout=45)
    if resp.status_code != 200 or len(resp.content) < 50000:
        raise RuntimeError(f"Video HTTP {resp.status_code}, size={len(resp.content)}, ct={resp.headers.get('content-type')}")
    with open(out_path, "wb") as f:
        f.write(resp.content)
    return len(resp.content)


async def run_videos_stage(plan: Dict[str, Any], state_path: str, tab_idx: int, from_id: int, to_id: int) -> None:
    work_dir = plan["work_dir"]
    os.makedirs(work_dir, exist_ok=True)
    state = load_state(state_path)
    aspect = plan.get("aspect", "9:16")
    res = plan.get("resolution", "360p")
    dur_sec = int(plan.get("duration_sec", 8))

    for clip in plan["clips"]:
        cid = int(clip["id"])
        if cid < from_id or cid > to_id:
            continue
        clip_path = os.path.join(work_dir, f"clip_{cid:02d}.mp4")
        if str(cid) in state["clips"] and os.path.isfile(clip_path) and os.path.getsize(clip_path) > 50000:
            log(f"Skip Clip {cid:02d} (already downloaded)")
            continue

        start_url = (state["keyframes"].get(clip["start_kf"]) or {}).get("url")
        end_kf_id = clip.get("end_kf")
        end_url = (state["keyframes"].get(end_kf_id) or {}).get("url") if end_kf_id else None
        if not start_url or (end_kf_id and not end_url):
            raise RuntimeError(f"Clip {cid:02d} missing keyframe URLs: start={clip['start_kf']} end={end_kf_id}")

        last_err = None
        for attempt in (1, 2, 3):
            async def _do_one(session, tab, cdp):
                t0 = time.monotonic()
                log(f"=== Clip {cid:02d} (attempt {attempt}) [{clip['start_kf']} -> {clip['end_kf']}] ===")
                await cdp.eval_js('document.querySelector(\'button[aria-label="Close"]\')?.click()')
                await asyncio.sleep(0.25)
                await ensure_video_frames_mode(cdp, resolution=res, aspect=aspect, duration_sec=dur_sec)
                await clear_attached_chips(cdp)
                await asyncio.sleep(0.3)

                before_thumbs = set(
                    await cdp.eval_js(
                        "Array.from(document.querySelectorAll('img[alt=\"Generated video thumbnail\"]')).map(i => (i.src||'').split('?')[0].split('=')[0]).filter(Boolean)"
                    )
                    or []
                )
                before_fails = int(
                    await cdp.eval_js("(document.body.innerText.match(/Sorry, this video failed|Audio generation failed/g) || []).length") or 0
                )

                r_st = await trusted_click_button_text(cdp, "Start")
                await asyncio.sleep(0.7)
                pk_st = await pick_asset_by_url(cdp, start_url)
                log(f"  Start ({clip['start_kf']}): btn={r_st.get('ok')} pick={pk_st.get('ok')}")
                if not pk_st.get("ok"):
                    await cdp.eval_js(chrome_cdp.make_click_js('[aria-label="Close"]'))
                    raise RuntimeError(f"Start frame pick failed: {pk_st}")
                await asyncio.sleep(0.35)

                if end_url:
                    r_en = await trusted_click_button_text(cdp, "End")
                    await asyncio.sleep(0.7)
                    pk_en = await pick_asset_by_url(cdp, end_url)
                    log(f"  End ({end_kf_id}): btn={r_en.get('ok')} pick={pk_en.get('ok')}")
                    if not pk_en.get("ok"):
                        await cdp.eval_js(chrome_cdp.make_click_js('[aria-label="Close"]'))
                        raise RuntimeError(f"End frame pick failed: {pk_en}")
                    await asyncio.sleep(0.35)

                await ensure_video_frames_mode(cdp, resolution=res, aspect=aspect, duration_sec=dur_sec)

                pr = await set_prompt_trusted(cdp, clip["prompt"])
                log(f"  Prompt len={pr.get('len')}")
                go = await submit_and_verify(cdp)
                log(f"  Submit: {go}")
                if not go or not go.get("ok"):
                    raise RuntimeError(f"Submit failed: {go}")

                new_thumb = None
                poll0 = time.monotonic()
                last_tick = 0.0
                while time.monotonic() - poll0 < 150.0:
                    await asyncio.sleep(2.5)
                    thumbs = await cdp.eval_js(
                        "Array.from(document.querySelectorAll('img[alt=\"Generated video thumbnail\"]')).map(i => i.src || '').filter(Boolean)"
                    ) or []
                    fresh = [u for u in thumbs if u.split("?")[0].split("=")[0] not in before_thumbs]
                    if fresh:
                        new_thumb = fresh[0]
                        log(f"  ✅ Clip {cid:02d} READY in {int(time.monotonic()-poll0)}s!")
                        break
                    fails = int(
                        await cdp.eval_js("(document.body.innerText.match(/Sorry, this video failed|Audio generation failed/g) || []).length") or 0
                    )
                    if fails > before_fails:
                        raise RuntimeError("Flow returned generation failed (refunded)")
                    el = time.monotonic() - poll0
                    if el - last_tick >= 15.0:
                        last_tick = el
                        pct = await cdp.eval_js("(document.body.innerText.match(/\\b\\d{1,3}%/g) || []).slice(0,3)")
                        log(f"  waiting ({int(el)}s)... pct={pct}")

                if not new_thumb:
                    raise TimeoutError(f"Clip {cid:02d} timed out after 150s")

                await asyncio.sleep(0.8)
                sz = await download_video_via_cookies(cdp, new_thumb, clip_path)
                dur = ffprobe_duration(clip_path)
                log(f"  💾 Saved {clip_path} ({sz/1024:.1f} KB, dur={dur:.2f}s, total={int(time.monotonic()-t0)}s)")
                if sz < 50000 or dur < 2.0:
                    raise RuntimeError(f"Invalid video file: sz={sz}, dur={dur}")

                state["clips"][str(cid)] = {
                    "path": clip_path,
                    "thumb": new_thumb,
                    "size": sz,
                    "duration": dur,
                    "elapsed_sec": round(time.monotonic() - t0, 1),
                }
                save_state(state_path, state)

            try:
                await chrome_cdp.with_tab(tab_idx, _do_one)
                last_err = None
                break
            except Exception as e:
                last_err = e
                log(f"  ⚠️ Clip {cid:02d} attempt {attempt} failed: {e}")
                await asyncio.sleep(4.0)
        if last_err is not None:
            raise last_err

    log("🎉 ALL VIDEOS COMPLETE!")


def main() -> None:
    p = argparse.ArgumentParser(description="Autonomous Before/After Google Flow Web Director")
    p.add_argument("plan", help="Path to keyframes+clips project JSON")
    p.add_argument("--stage", choices=["keyframes", "videos"], required=True)
    p.add_argument("--only", type=str, default=None, help="Comma-separated keyframe IDs (for keyframes stage)")
    p.add_argument("--from", dest="from_id", type=int, default=1, help="Start clip ID (for videos stage)")
    p.add_argument("--to", dest="to_id", type=int, default=99, help="End clip ID (for videos stage)")
    p.add_argument("--tab", type=int, default=0)
    args = p.parse_args()

    plan = json.load(open(args.plan, "r", encoding="utf-8"))
    state_path = os.path.join(plan["work_dir"], "state.json")
    if args.stage == "keyframes":
        only_ids = set(x.strip() for x in args.only.split(",") if x.strip()) if args.only else None
        asyncio.run(run_keyframes_stage(plan, state_path, args.tab, only_ids))
    else:
        asyncio.run(run_videos_stage(plan, state_path, args.tab, args.from_id, args.to_id))


if __name__ == "__main__":
    main()
