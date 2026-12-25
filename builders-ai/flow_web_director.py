#!/data/data/com.termux/files/usr/bin/python3
"""
Autonomous Google Flow Web Director v1.0 (Zero-LLM-Quota Production Engine)
Drives Google Flow Web (flow.google.com) directly via Android Chrome CDP (127.0.0.1:9222):
- Zero screenshots, zero Android PhotoPicker, zero keyboard typing, zero LLM turns per clip!
- Intercepts <input type="file"> via JS DataTransfer to attach exact last-frame PNG in ~50ms.
- Configures Video · 360p · 8s · 9:16 · x1 (8 credits/clip) automatically.
- Polls DOM for newly completed <video> element, downloads MP4 directly via authenticated
  Chrome fetch() -> base64 -> local disk, verifies duration with ffprobe, and extracts
  exact last frame with ffmpeg -sseof -0.6 for seamless frame-to-frame chaining.

Usage:
  python3 ~/builders-ai/flow_web_director.py ~/builders-ai/project_pool_bunker.json --only 1
  python3 ~/builders-ai/flow_web_director.py ~/builders-ai/project_pool_bunker.json --from 2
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

sys.path.insert(0, "/data/data/com.termux/files/home/android-control-mcp")
import chrome_cdp


def log(msg: str) -> None:
    ts = time.strftime("%H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


def run_ffprobe_duration(path: str) -> float:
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


def extract_last_frame(video_path: str, frame_path: str) -> bool:
    os.makedirs(os.path.dirname(frame_path), exist_ok=True)
    # Grab last decoded frame safely on FFmpeg 9.x (avoid -vsync 0 and tiny -sseof)
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-sseof", "-0.6", "-i", video_path,
        "-update", "1", "-frames:v", "1",
        frame_path,
    ]
    # Note: -update 1 -frames:v 1 grabs FIRST frame from -0.6s; to get EXACT LAST frame,
    # dump tail frames to temp dir and pick the very last PNG!
    tmp_dir = frame_path + "_tail"
    os.makedirs(tmp_dir, exist_ok=True)
    for fn in os.listdir(tmp_dir):
        try:
            os.remove(os.path.join(tmp_dir, fn))
        except OSError:
            pass
    cmd_tail = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-sseof", "-0.6", "-i", video_path,
        os.path.join(tmp_dir, "f_%03d.png"),
    ]
    r = subprocess.run(cmd_tail, capture_output=True, text=True, timeout=30)
    pngs = sorted(f for f in os.listdir(tmp_dir) if f.endswith(".png"))
    if pngs:
        last_png = os.path.join(tmp_dir, pngs[-1])
        os.replace(last_png, frame_path)
        for fn in pngs[:-1]:
            try:
                os.remove(os.path.join(tmp_dir, fn))
            except OSError:
                pass
        try:
            os.rmdir(tmp_dir)
        except OSError:
            pass
        return os.path.isfile(frame_path) and os.path.getsize(frame_path) > 5000
    # Fallback
    subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    return os.path.isfile(frame_path) and os.path.getsize(frame_path) > 5000


async def install_file_hook(cdp: chrome_cdp.CDPSession) -> None:
    await cdp.eval_js(
        """
        (() => {
          if (!window.__flowHookInstalled) {
            window.__flowHookInstalled = true;
            window.__origInputClick = HTMLInputElement.prototype.click;
            HTMLInputElement.prototype.click = function() {
              if (this.type === 'file') {
                window.__caughtFileInput = this;
                return;
              }
              return window.__origInputClick.apply(this, arguments);
            };
          }
          return true;
        })()
        """
    )


async def ensure_video_settings(cdp: chrome_cdp.CDPSession, resolution: str = "360p", aspect: str = "9:16") -> Dict[str, Any]:
    trig_text = await cdp.eval_js(
        """
        (() => {
          const b = document.querySelector('button[aria-label="Settings trigger"]');
          return b ? b.innerText.replace(/\\s+/g, ' ').trim() : '';
        })()
        """
    )
    want_aspect_icon = "crop_9_16" if aspect == "9:16" else "crop_16_9"
    # Check if already configured (Video + resolution + aspect + x1 + Start button visible)
    has_start = await cdp.eval_js(
        "!!Array.from(document.querySelectorAll('button')).find(b => b.innerText.trim() === 'Start')"
    )
    if (
        "Video" in (trig_text or "")
        and resolution in (trig_text or "")
        and want_aspect_icon in (trig_text or "")
        and "x1" in (trig_text or "")
        and has_start
    ):
        return {"ok": True, "already_set": True, "trigger": trig_text}

    await cdp.eval_js(chrome_cdp.make_click_js('[aria-label="Settings trigger"]'))
    await asyncio.sleep(0.4)
    clicks = [
        "videocam Video",
        "crop_free Frames",
        f"{want_aspect_icon} {aspect}",
        resolution,
        "x1",
    ]
    for label in clicks:
        await cdp.eval_js(chrome_cdp.make_click_js(label))
        await asyncio.sleep(0.22)

    # Close settings popover
    await cdp.eval_js(chrome_cdp.make_click_js('[aria-label="Settings trigger"]'))
    await asyncio.sleep(0.35)
    new_trig = await cdp.eval_js(
        "document.querySelector('button[aria-label=\"Settings trigger\"]')?.innerText.replace(/\\s+/g, ' ').trim() || ''"
    )
    return {"ok": True, "already_set": False, "trigger": new_trig}


async def clear_start_frame(cdp: chrome_cdp.CDPSession) -> None:
    # If Start slot already has an attached thumbnail with a close/remove button, click remove
    await cdp.eval_js(
        """
        (() => {
          const btns = Array.from(document.querySelectorAll('button'));
          for (const b of btns) {
            const aria = (b.getAttribute('aria-label') || '').toLowerCase();
            if (aria.includes('remove') && (aria.includes('frame') || aria.includes('start') || aria.includes('image'))) {
              b.click();
              return true;
            }
          }
          return false;
        })()
        """
    )


async def attach_start_frame(cdp: chrome_cdp.CDPSession, png_path: str) -> Dict[str, Any]:
    await install_file_hook(cdp)
    await clear_start_frame(cdp)
    await asyncio.sleep(0.3)

    # Click the Start <button>
    r_start = await cdp.eval_js(
        """
        (() => {
          const btn = Array.from(document.querySelectorAll('button')).find(b => b.innerText.trim() === 'Start');
          if (!btn) return {ok: false, reason: 'no_start_btn'};
          btn.click();
          return {ok: true};
        })()
        """
    )
    if not r_start or not r_start.get("ok"):
        return {"ok": False, "step": "click_start", "detail": r_start}
    await asyncio.sleep(0.5)

    # Click Upload media -> triggers hidden file input captured by __caughtFileInput
    await cdp.eval_js("window.__caughtFileInput = null;")
    r_up = await cdp.eval_js(chrome_cdp.make_click_js('[aria-label="Upload media"]'))
    if not r_up or not r_up.get("ok"):
        return {"ok": False, "step": "click_upload", "detail": r_up}
    await asyncio.sleep(0.4)

    with open(png_path, "rb") as f:
        b64_data = base64.b64encode(f.read()).decode("ascii")
    fname = os.path.basename(png_path)

    # Inject PNG directly into the file input via DataTransfer + dispatch change!
    res = await cdp.eval_js(
        f"""
        (() => {{
          const inp = window.__caughtFileInput || document.querySelector('input[type="file"]');
          if (!inp) return {{ok: false, reason: 'no_file_input'}};
          const bstr = atob({json.dumps(b64_data)});
          const arr = new Uint8Array(bstr.length);
          for (let i = 0; i < bstr.length; i++) arr[i] = bstr.charCodeAt(i);
          const file = new File([arr], {json.dumps(fname)}, {{type: 'image/png'}});
          const dt = new DataTransfer();
          dt.items.add(file);
          inp.files = dt.files;
          inp.dispatchEvent(new Event('input', {{bubbles: true}}));
          inp.dispatchEvent(new Event('change', {{bubbles: true}}));
          return {{ok: true, size: arr.length, name: file.name}};
        }})()
        """
    )
    if not res or not res.get("ok"):
        return {"ok": False, "step": "inject_file", "detail": res}

    # Wait up to 25s for upload & auto-attach (picker closes or Start button disappears / shows preview)
    t0 = time.monotonic()
    while time.monotonic() - t0 < 25.0:
        state = await cdp.eval_js(
            """
            (() => {
              const closeBtn = document.querySelector('button[aria-label="Close"]');
              const startBtn = Array.from(document.querySelectorAll('button')).find(b => b.innerText.trim() === 'Start');
              const cropBtn = Array.from(document.querySelectorAll('button')).find(b => /crop and save|save|confirm/i.test(b.innerText || ''));
              if (cropBtn) {
                cropBtn.click();
                return {status: 'clicked_crop'};
              }
              if (!closeBtn && !startBtn) return {status: 'attached'};
              return {status: 'waiting', hasClose: !!closeBtn, hasStart: !!startBtn};
            })()
            """
        )
        if state and state.get("status") == "attached":
            return {"ok": True, "attached_ms": int((time.monotonic() - t0) * 1000)}
        await asyncio.sleep(0.5)

    # Check if picker stayed open showing uploaded asset thumbnail we need to click
    pick = await cdp.eval_js(
        """
        (() => {
          const imgs = Array.from(document.querySelectorAll('img')).filter(img => {
            const r = img.getBoundingClientRect();
            return r.width > 40 && r.height > 40 && r.top > 90 && r.top < 500;
          });
          if (imgs.length) {
            imgs[0].click();
            return {ok: true, clicked_img: true, count: imgs.length};
          }
          return {ok: false, count: 0};
        })()
        """
    )
    await asyncio.sleep(1.0)
    return {"ok": True, "fallback_pick": pick, "ms": int((time.monotonic() - t0) * 1000)}


async def set_prompt(cdp: chrome_cdp.CDPSession, prompt: str) -> Dict[str, Any]:
    focused = await cdp.eval_js(
        """
        (() => {
          const box = document.querySelector('[role="textbox"][aria-label="What do you want to create?"]')
                   || document.querySelector('[contenteditable="true"][role="textbox"]')
                   || document.querySelector('[contenteditable="true"]');
          if (!box) return false;
          box.focus();
          const sel = window.getSelection();
          const range = document.createRange();
          range.selectNodeContents(box);
          sel.removeAllRanges();
          sel.addRange(range);
          return true;
        })()
        """
    )
    if not focused:
        return {"ok": False, "reason": "no_prompt_box"}
    await cdp.send("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Backspace", "windowsVirtualKeyCode": 8})
    await cdp.send("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Backspace", "windowsVirtualKeyCode": 8})
    await asyncio.sleep(0.1)
    await cdp.send("Input.insertText", {"text": prompt})
    await asyncio.sleep(0.4)
    length = await cdp.eval_js(
        """
        (() => {
          const box = document.querySelector('[role="textbox"][aria-label="What do you want to create?"]')
                   || document.querySelector('[contenteditable="true"]');
          return box ? (box.innerText || '').trim().length : 0;
        })()
        """
    )
    return {"ok": True, "len": int(length or 0)}


async def list_video_sources(cdp: chrome_cdp.CDPSession) -> List[Dict[str, Any]]:
    res = await cdp.eval_js(
        """
        (() => {
          const out = [];
          for (const v of document.querySelectorAll('video')) {
            const src = v.currentSrc || v.src || (v.querySelector('source') && v.querySelector('source').src) || '';
            if (src) {
              out.push({
                src,
                dur: Number.isFinite(v.duration) ? v.duration : 0,
                readyState: v.readyState,
                w: v.videoWidth || 0,
                h: v.videoHeight || 0
              });
            }
          }
          return out;
        })()
        """
    )
    return res or []


async def download_video_from_browser(cdp: chrome_cdp.CDPSession, src: str, out_path: str) -> int:
    """Fetch video bytes inside Chrome (using live session cookies/blob access) in 1MB base64 chunks."""
    meta = await cdp.eval_js(
        f"""
        (async () => {{
          const resp = await fetch({json.dumps(src)}, {{credentials: 'include'}});
          if (!resp.ok) throw new Error('HTTP ' + resp.status);
          const buf = await resp.arrayBuffer();
          window.__dlBytes = new Uint8Array(buf);
          return {{ok: true, size: window.__dlBytes.length, type: resp.headers.get('content-type') || ''}};
        }})()
        """,
        await_promise=True,
    )
    total = int(meta["size"])
    chunk_size = 512 * 1024  # 512 KB binary -> ~680 KB base64 per CDP frame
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


async def generate_one_clip(
    cdp: chrome_cdp.CDPSession,
    clip: Dict[str, Any],
    work_dir: str,
    resolution: str,
    aspect: str,
    prev_frame: Optional[str],
    timeout_sec: int = 210,
) -> Dict[str, Any]:
    cid = int(clip["id"])
    clip_path = os.path.join(work_dir, f"clip_{cid:02d}.mp4")
    frame_path = os.path.join(work_dir, f"frame_{cid:02d}.png")

    t0 = time.monotonic()
    log(f"=== Clip {cid:02d} START (chain_prev={clip.get('chain_prev')}) ===")

    # 1. Snapshot existing video URLs before generating
    before_videos = await list_video_sources(cdp)
    before_srcs: Set[str] = {v["src"] for v in before_videos}
    log(f"Existing videos in DOM: {len(before_srcs)}")

    # 2. Ensure Video · 360p · 9:16 · x1 · Frames
    st = await ensure_video_settings(cdp, resolution=resolution, aspect=aspect)
    log(f"Settings: {st}")

    # 3. Attach previous last frame if chained (or clear if standalone)
    if clip.get("chain_prev") and prev_frame and os.path.isfile(prev_frame):
        att = await attach_start_frame(cdp, prev_frame)
        log(f"Attached Start frame ({os.path.basename(prev_frame)}): {att}")
        if not att.get("ok"):
            raise RuntimeError(f"Failed to attach start frame: {att}")
        # Re-verify Video mode (Flow sometimes switches back to Image on upload!)
        st2 = await ensure_video_settings(cdp, resolution=resolution, aspect=aspect)
        if not st2.get("already_set"):
            log(f"Re-enforced Video settings after frame upload: {st2}")
    else:
        await clear_start_frame(cdp)

    # 4. Fill prompt
    pr = await set_prompt(cdp, clip["prompt"])
    log(f"Prompt filled: {pr}")
    if not pr or not pr.get("ok") or pr.get("len", 0) < 10:
        raise RuntimeError(f"Prompt fill failed: {pr}")
    await asyncio.sleep(0.4)

    # 5. Wait up to 4s for submit button enabled, then click Start generation
    go = None
    for _ in range(10):
        go = await cdp.eval_js(
            """
            (() => {
              const btn = document.querySelector('button[aria-label="Start generation"]');
              if (!btn) return {ok: false, reason: 'no_submit_btn'};
              if (btn.disabled || btn.getAttribute('aria-disabled') === 'true') return {ok: false, reason: 'submit_disabled'};
              btn.click();
              return {ok: true};
            })()
            """
        )
        if go and go.get("ok"):
            break
        await asyncio.sleep(0.4)
    log(f"Start generation: {go}")
    if not go or not go.get("ok"):
        raise RuntimeError(f"Could not click Start generation: {go}")

    # 6. Poll for new completed <video> src
    new_src: Optional[str] = None
    poll_start = time.monotonic()
    last_log = 0.0
    while time.monotonic() - poll_start < timeout_sec:
        await asyncio.sleep(3.0)
        vids = await list_video_sources(cdp)
        fresh = [v for v in vids if v["src"] not in before_srcs]
        if fresh:
            # Wait briefly for metadata/src stabilization
            cand = fresh[0]
            log(f"New <video> detected after {int(time.monotonic()-poll_start)}s: dur={cand['dur']} {cand['w']}x{cand['h']}")
            new_src = cand["src"]
            break

        # Check for policy/error toast
        elapsed = time.monotonic() - poll_start
        if elapsed - last_log >= 15.0:
            last_log = elapsed
            pct = await cdp.eval_js(
                """
                (() => {
                  const t = document.body.innerText || '';
                  const m = t.match(/\\b\\d{1,3}%/g);
                  const err = /failed|couldn't|violat|error|something went wrong/i.test(t);
                  return {pct: m ? m.slice(0, 3) : [], err};
                })()
                """
            )
            log(f"  waiting ({int(elapsed)}s)... {pct}")

    if not new_src:
        raise TimeoutError(f"Clip {cid:02d} timed out after {timeout_sec}s with no new <video> element")

    # 7. Download MP4 bytes directly from Chrome
    await asyncio.sleep(1.0)
    size = await download_video_from_browser(cdp, new_src, clip_path)
    dur = run_ffprobe_duration(clip_path)
    log(f"Downloaded {clip_path} ({size/1024:.1f} KB, dur={dur:.2f}s)")
    if size < 50000 or dur < 2.0:
        raise RuntimeError(f"Downloaded clip looks invalid: size={size}, dur={dur}")

    # 8. Extract exact last frame for next clip chaining
    ok_frame = extract_last_frame(clip_path, frame_path)
    log(f"Extracted last frame {frame_path}: ok={ok_frame} (total clip time: {int(time.monotonic()-t0)}s)")
    if not ok_frame:
        raise RuntimeError(f"Failed to extract last frame from {clip_path}")

    return {
        "id": cid,
        "clip_path": clip_path,
        "frame_path": frame_path,
        "size": size,
        "duration": dur,
        "elapsed_sec": round(time.monotonic() - t0, 1),
    }


async def run_director(plan_path: str, only: Optional[int], from_id: int, to_id: int, tab_idx: int) -> None:
    with open(plan_path, "r", encoding="utf-8") as f:
        plan = json.load(f)

    work_dir = plan["work_dir"]
    os.makedirs(work_dir, exist_ok=True)
    resolution = plan.get("resolution", "360p")
    aspect = plan.get("aspect", "9:16")
    clips = plan["clips"]

    selected = [
        c for c in clips
        if (only is not None and c["id"] == only)
        or (only is None and from_id <= c["id"] <= to_id)
    ]
    log(f"Plan: {plan['project_name']} | clips={[c['id'] for c in selected]} | {resolution} {aspect}")

    results: List[Dict[str, Any]] = []
    t_all = time.monotonic()

    async def _worker(session, tab, cdp):
        log(f"Connected to Chrome tab: {tab.get('title')} ({tab.get('url')})")
        for clip in selected:
            cid = int(clip["id"])
            prev_frame = os.path.join(work_dir, f"frame_{cid - 1:02d}.png") if cid > 1 else None
            # Retry once on transient failure
            last_err = None
            for attempt in (1, 2):
                try:
                    res = await generate_one_clip(cdp, clip, work_dir, resolution, aspect, prev_frame)
                    results.append(res)
                    last_err = None
                    break
                except Exception as e:
                    last_err = e
                    log(f"⚠️ Clip {cid:02d} attempt {attempt} error: {e}")
                    if attempt == 1:
                        await asyncio.sleep(5.0)
            if last_err is not None:
                raise last_err

    await chrome_cdp.with_tab(tab_idx, _worker)
    summary_path = os.path.join(work_dir, "run_summary.json")
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(
            {"project": plan["project_name"], "total_sec": round(time.monotonic() - t_all, 1), "clips": results},
            f,
            ensure_ascii=False,
            indent=2,
        )
    log(f"🎉 DONE! Generated {len(results)} clips in {int(time.monotonic()-t_all)}s. Summary: {summary_path}")


def main() -> None:
    p = argparse.ArgumentParser(description="Autonomous Google Flow Web Director")
    p.add_argument("plan", help="Path to project JSON plan")
    p.add_argument("--only", type=int, default=None, help="Generate only this single clip ID")
    p.add_argument("--from", dest="from_id", type=int, default=1, help="Start clip ID (inclusive)")
    p.add_argument("--to", dest="to_id", type=int, default=99, help="End clip ID (inclusive)")
    p.add_argument("--tab", type=int, default=0, help="Chrome CDP tab index (default 0)")
    args = p.parse_args()
    asyncio.run(run_director(args.plan, args.only, args.from_id, args.to_id, args.tab))


if __name__ == "__main__":
    main()
