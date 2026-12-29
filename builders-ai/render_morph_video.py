#!/usr/bin/env python3
"""
DeadLine AI — High-Speed True PowerPoint Morph Video Renderer (Python + Multiprocessing + FFmpeg)
Reads the exact slide layouts from build_morph_pptx.py and renders:
  1. /sdcard/Download/Qazaq_Handygy_MORPH_16x9_FullHD.mp4 (1920x1080, 30fps, clean master)
  2. /sdcard/Download/Qazaq_Handygy_TikTok_RU_9x16.mp4    (1080x1920, 30fps, TikTok/Reels ready)
Features:
  - Quintic cinema ease-in-out interpolation of EVERY !! named object (x, y, w, h, rotation)
  - Smooth cross-fade & micro-slide for non-matching editorial text
  - Lockstep camera dolly-out on S7 -> S8 (museum wall + painting zoom out together!)
  - Synthesized cinema sub-bass / ambient chord bed + soft whoosh on every Morph transition (-14 LUFS)
  - Visual transition QC grid (render_video_qc.jpg)
"""

import argparse
import math
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from typing import Any, Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from pptx import Presentation
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_morph_pptx as v3

WORK_DIR = v3.WORK_DIR
OUT_16x9 = "/sdcard/Download/Qazaq_Handygy_MORPH_16x9_FullHD.mp4"
OUT_9x16_DEFAULT = "/sdcard/Download/Qazaq_Handygy_TikTok_RU_9x16.mp4"
FPS = 30
RW, RH = 1280, 720  # Render at crisp 720p, Lanczos upscale to 1080p in FFmpeg
PX = RW / v3.SLIDE_W  # 96.0 px/in

# Hold and transition durations (seconds) — rhythmic ~28.5s total for peak TikTok retention
HOLD_SECS = [1.5, 2.0, 2.2, 2.2, 2.2, 2.2, 1.9, 2.6]
TRANS_SECS = [1.30, 1.40, 1.40, 1.45, 1.45, 1.45, 1.80]  # 7 transitions between 8 slides

_IMG_CACHE: Dict[str, Image.Image] = {}


def ease_quint(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t * t * t * (t * (t * 6.0 - 15.0) + 10.0)


def get_img(path: str) -> Image.Image:
    im = _IMG_CACHE.get(path)
    if im is None:
        im = Image.open(path).convert("RGBA")
        _IMG_CACHE[path] = im
    return im


def render_text_bitmap(it: Dict[str, Any]) -> Tuple[Image.Image, int, int]:
    """Pre-render a text box item to a crisp transparent RGBA bitmap once."""
    w = max(8, int(round(it["width"] * PX)))
    h = max(8, int(round(it["height"] * PX)))
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    px_sz = max(10, int(round(it["size"] * 1.33)))
    fp = (
        v3.FONT_SANS_BOLD
        if it["font_name"].lower().startswith("arial")
        else (v3.FONT_SERIF_BOLD if it["bold"] else v3.FONT_SERIF_REG)
    )
    font = ImageFont.truetype(fp, px_sz)
    cy = 3
    for para in it["text"].split("\n"):
        if not para:
            cy += int(px_sz * 0.7)
            continue
        words, lines, cur = para.split(" "), [], ""
        for wd in words:
            cand = (cur + " " + wd).strip()
            if draw.textbbox((0, 0), cand, font=font)[2] <= w - 6 or not cur:
                cur = cand
            else:
                lines.append(cur)
                cur = wd
        if cur:
            lines.append(cur)
        for ln in lines:
            lw = draw.textbbox((0, 0), ln, font=font)[2]
            if it["align"] == PP_ALIGN.CENTER:
                tx = (w - lw) // 2
            elif it["align"] == PP_ALIGN.RIGHT:
                tx = w - lw - 4
            else:
                tx = 4
            draw.text((tx, cy), ln, fill=(*it["color"], 255), font=font)
            cy += int(px_sz * 1.24)
    return im, w, h


def apply_alpha(im: Image.Image, alpha_scale: float) -> Image.Image:
    if alpha_scale >= 0.995:
        return im
    if alpha_scale <= 0.005:
        return Image.new("RGBA", im.size, (0, 0, 0, 0))
    out = im.copy()
    a = out.split()[3].point(lambda p: int(p * alpha_scale))
    out.putalpha(a)
    return out


def composite_item(canvas: Image.Image, item: Dict[str, Any], left: float, top: float,
                   width: float, height: float, rot: float, alpha: float, fast: bool) -> None:
    if alpha <= 0.01 or width <= 0.02 or height <= 0.02:
        return
    x = int(round(left * PX))
    y = int(round(top * PX))
    w = int(round(width * PX))
    h = int(round(height * PX))
    # Skip completely off-screen items
    if x + w < -20 or y + h < -20 or x > RW + 20 or y > RH + 20:
        return

    kind = item["kind"]
    if kind == "rect":
        a_byte = int(round(255 * alpha))
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(RW, x + w), min(RH, y + h)
        if x1 <= x0 or y1 <= y0:
            return
        if a_byte >= 254:
            ImageDraw.Draw(canvas).rectangle([x0, y0, x1, y1], fill=(*item["color"], 255))
        else:
            ov = Image.new("RGBA", (x1 - x0, y1 - y0), (*item["color"], a_byte))
            canvas.paste(ov, (x0, y0), ov)
        return

    if kind == "pic":
        base = get_img(item["path"])
        # Crop only visible sub-region if huge zoomed-in image (e.g., 3.8x museum wall during S7->S8 dolly!)
        if w > RW * 1.4 or h > RH * 1.4:
            if abs(rot) < 0.1:
                vx0, vy0 = max(0, -x), max(0, -y)
                vx1, vy1 = min(w, RW - x), min(h, RH - y)
                if vx1 <= vx0 or vy1 <= vy0:
                    return
                sx0 = int(vx0 * base.width / w)
                sy0 = int(vy0 * base.height / h)
                sx1 = max(sx0 + 1, int(vx1 * base.width / w))
                sy1 = max(sy0 + 1, int(vy1 * base.height / h))
                sub = base.crop((sx0, sy0, sx1, sy1)).resize(
                    (vx1 - vx0, vy1 - vy0), Image.BILINEAR if fast else Image.LANCZOS
                )
                sub = apply_alpha(sub, alpha)
                canvas.paste(sub, (x + vx0, y + vy0), sub)
                return
        res = base.resize((max(1, w), max(1, h)), Image.BILINEAR if fast else Image.LANCZOS)
        if abs(rot) > 0.05:
            cx, cy = x + w // 2, y + h // 2
            res = res.rotate(-rot, resample=Image.BILINEAR, expand=True)
            x, y = cx - res.width // 2, cy - res.height // 2
        res = apply_alpha(res, alpha)
        canvas.paste(res, (x, y), res)
    elif kind == "text_bmp":
        base = get_img(item["bmp_path"])
        if base.size != (max(1, w), max(1, h)):
            res = base.resize((max(1, w), max(1, h)), Image.BILINEAR)
        else:
            res = base
        res = apply_alpha(res, alpha)
        canvas.paste(res, (x, y), res)


def render_static_slide(slide_spec: Dict[str, Any]) -> bytes:
    bg = slide_spec["bg"]
    canvas = Image.new("RGBA", (RW, RH), (*bg, 255))
    for it in slide_spec["items"]:
        composite_item(
            canvas, it, it["left"], it["top"], it["width"], it["height"],
            it.get("rotation", 0.0), 1.0, fast=False
        )
    return canvas.convert("RGB").tobytes()


def render_transition_frame(args) -> Tuple[int, bytes]:
    idx, sA, sB, raw_t = args
    e = ease_quint(raw_t)
    # Blend background color smoothly
    bg = tuple(int(round(sA["bg"][c] * (1.0 - e) + sB["bg"][c] * e)) for c in range(3))
    canvas = Image.new("RGBA", (RW, RH), (*bg, 255))

    mapA = {it["name"]: it for it in sA["items"] if it.get("name", "").startswith("!!")}
    mapB = {it["name"]: it for it in sB["items"] if it.get("name", "").startswith("!!")}

    # 1. Draw outgoing non-matched items from A (fade out in first 45%)
    fade_out = max(0.0, 1.0 - ease_quint(min(1.0, raw_t / 0.45)))
    for it in sA["items"]:
        nm = it.get("name", "")
        if nm and nm in mapB:
            continue
        if fade_out > 0.01:
            composite_item(
                canvas, it, it["left"], it["top"] - 0.18 * e,
                it["width"], it["height"], it.get("rotation", 0.0), fade_out, fast=True
            )

    # 2. Draw all items in B's exact z-order:
    #    - If matched in A -> true silky Morph interpolation (x, y, w, h, rotation)!
    #    - If new in B -> smooth fade-in in last 55% with gentle upward settle!
    fade_in = ease_quint(max(0.0, (raw_t - 0.35) / 0.65))
    for itB in sB["items"]:
        nm = itB.get("name", "")
        if nm and nm in mapA:
            itA = mapA[nm]
            left = itA["left"] + (itB["left"] - itA["left"]) * e
            top = itA["top"] + (itB["top"] - itA["top"]) * e
            width = itA["width"] + (itB["width"] - itA["width"]) * e
            height = itA["height"] + (itB["height"] - itA["height"]) * e
            rot = itA.get("rotation", 0.0) + (itB.get("rotation", 0.0) - itA.get("rotation", 0.0)) * e
            composite_item(canvas, itB, left, top, width, height, rot, 1.0, fast=True)
        else:
            if fade_in > 0.01:
                dy = 0.22 * (1.0 - fade_in)
                composite_item(
                    canvas, itB, itB["left"], itB["top"] + dy,
                    itB["width"], itB["height"], itB.get("rotation", 0.0), fade_in, fast=True
                )
    return idx, canvas.convert("RGB").tobytes()


def extract_slide_specs() -> List[Dict[str, Any]]:
    """Run build_v3 layout logic in-memory to grab exact slide item specs + pre-rendered text bitmaps."""
    # Ensure v3 assets exist
    if not os.path.isfile(os.path.join(WORK_DIR, "museum_newspaper_v3.png")):
        v3.build_v3()

    # Hook DualSlideBuilder to capture all 8 builders
    captured: List[v3.DualSlideBuilder] = []
    orig_init = v3.DualSlideBuilder.__init__

    def hooked_init(self, *a, **kw):
        orig_init(self, *a, **kw)
        captured.append(self)

    v3.DualSlideBuilder.__init__ = hooked_init
    try:
        # Run build_v3 quickly (reuses existing assets)
        v3.build_v3()
    finally:
        v3.DualSlideBuilder.__init__ = orig_init

    bmp_dir = os.path.join(WORK_DIR, "_render_txt_bmps")
    os.makedirs(bmp_dir, exist_ok=True)

    specs = []
    for s_idx, bld in enumerate(captured):
        clean_items = []
        for i_idx, it in enumerate(bld.items):
            # Look up shape name from python-pptx shapes list (1:1 order)
            sh_name = bld.slide.shapes[i_idx].name if i_idx < len(bld.slide.shapes) else ""
            entry = dict(it)
            entry["name"] = it.get("name") or sh_name
            if it["kind"] == "text":
                bmp, _, _ = render_text_bitmap(it)
                bp = os.path.join(bmp_dir, f"s{s_idx:02d}_t{i_idx:02d}.png")
                bmp.save(bp)
                entry["kind"] = "text_bmp"
                entry["bmp_path"] = bp
            clean_items.append(entry)
        specs.append({"bg": bld.bg_rgb, "items": clean_items})
    return specs


def synthesize_cinema_audio(total_sec: float, trans_times: List[float], out_wav: str) -> str:
    """Synthesize a clean dramatic cinematic D-minor ambient pad + deep pulse + soft Morph whooshes."""
    sr = 44100
    n = int(round(total_sec * sr))
    t = np.linspace(0, total_sec, n, dtype=np.float32)

    # Warm cinematic D-minor chord pad (D2, A2, D3, F3, A3) with slow breathing LFO
    lfo = 0.72 + 0.28 * np.sin(2 * np.pi * 0.18 * t)
    pad = (
        0.34 * np.sin(2 * np.pi * 73.42 * t)
        + 0.22 * np.sin(2 * np.pi * 110.00 * t)
        + 0.16 * np.sin(2 * np.pi * 146.83 * t)
        + 0.11 * np.sin(2 * np.pi * 174.61 * t)
        + 0.08 * np.sin(2 * np.pi * 220.00 * t)
    ) * lfo * 0.28

    # Deep rhythmic cinematic pulse starting right after Slide 2 drop (at trans_times[1])
    beat_start = trans_times[1] if len(trans_times) > 1 else 4.0
    beat_env = np.where(t >= beat_start, 1.0, 0.0)
    beat_phase = np.mod(t - beat_start, 0.75)
    kick = np.exp(-beat_phase * 14.0) * np.sin(2 * np.pi * (55.0 + 40.0 * np.exp(-beat_phase * 22.0)) * beat_phase)
    pulse = kick * beat_env * 0.22

    # Subtle airy cinema whoosh on every Morph transition
    rng = np.random.default_rng(1465)
    white = rng.normal(0, 1, n).astype(np.float32)
    # Low-pass smooth noise by moving average for warm air whoosh
    kernel = np.ones(45, dtype=np.float32) / 45.0
    warm_noise = np.convolve(white, kernel, mode="same")
    whoosh = np.zeros(n, dtype=np.float32)
    for ts in trans_times:
        env = np.exp(-((t - (ts + 0.55)) ** 2) / (2 * 0.26 ** 2))
        whoosh += env * warm_noise * 0.42

    mix = pad + pulse + whoosh
    # Clean fade-in (0.5s) and fade-out (1.6s)
    fi = min(n, int(0.5 * sr))
    fo = min(n, int(1.6 * sr))
    mix[:fi] *= np.linspace(0, 1, fi, dtype=np.float32)
    mix[-fo:] *= np.linspace(1, 0, fo, dtype=np.float32)

    peak = float(np.max(np.abs(mix))) or 1.0
    mix = (mix / peak * 0.78)
    pcm = (np.clip(mix, -1.0, 1.0) * 32767.0).astype(np.int16)

    import wave
    with wave.open(out_wav, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        stereo = np.stack([pcm, pcm], axis=1).reshape(-1)
        wf.writeframes(stereo.tobytes())
    return out_wav


def main():
    t0 = time.monotonic()
    print("[1/4] Extracting exact v3 slide layouts...", flush=True)
    specs = extract_slide_specs()
    assert len(specs) == 8, f"Expected 8 slides, got {len(specs)}"

    # Compute timeline
    trans_times = []
    cur = 0.0
    for i in range(7):
        cur += HOLD_SECS[i]
        trans_times.append(cur)
        cur += TRANS_SECS[i]
    total_sec = cur + HOLD_SECS[7]
    print(f"[2/4] Timeline: {total_sec:.2f}s @ {FPS}fps ({int(round(total_sec*FPS))} frames)", flush=True)

    # Render static hold frames
    static_frames = [render_static_slide(s) for s in specs]

    # Render all transition frames in parallel across CPU cores!
    jobs = []
    trans_meta = []
    job_id = 0
    for ti in range(7):
        nf = int(round(TRANS_SECS[ti] * FPS))
        trans_meta.append((ti, job_id, nf))
        for fi in range(nf):
            raw_t = (fi + 1) / (nf + 1)
            jobs.append((job_id, specs[ti], specs[ti + 1], raw_t))
            job_id += 1

    print(f"[3/4] Rendering {len(jobs)} smooth Morph transition frames in parallel...", flush=True)
    trans_results: Dict[int, bytes] = {}
    with ProcessPoolExecutor(max_workers=4) as ex:
        for jid, raw_rgb in ex.map(render_transition_frame, jobs, chunksize=8):
            trans_results[jid] = raw_rgb
    print(f"      Frames rendered in {time.monotonic() - t0:.1f}s!", flush=True)

    # Save 6-frame mid-transition QC grid (mid S1->S2, S2->S3, S4->S5, S5->S6, S6->S7, S7->S8!)
    qc_picks = [
        ("Mid S1->S2 Rotate", trans_meta[0][1] + trans_meta[0][2] // 2),
        ("Mid S2->S3 Dive", trans_meta[1][1] + trans_meta[1][2] // 2),
        ("Mid S4->S5 Odometer", trans_meta[3][1] + trans_meta[3][2] // 2),
        ("Mid S5->S6 3D Map", trans_meta[4][1] + trans_meta[4][2] // 2),
        ("Mid S6->S7 Painting", trans_meta[5][1] + trans_meta[5][2] // 2),
        ("Mid S7->S8 Dolly-Out!", trans_meta[6][1] + trans_meta[6][2] // 2),
    ]
    qc = Image.new("RGB", (480 * 3, (270 + 26) * 2), (16, 16, 20))
    dq = ImageDraw.Draw(qc)
    fl = ImageFont.truetype(v3.FONT_SANS_BOLD, 17)
    for k, (lbl, jid) in enumerate(qc_picks):
        r, c = divmod(k, 3)
        x0, y0 = c * 480, r * 296
        dq.rectangle([x0, y0, x0 + 480, y0 + 26], fill=(32, 34, 42))
        dq.text((x0 + 8, y0 + 4), lbl, fill=(246, 240, 226), font=fl)
        im_f = Image.frombytes("RGB", (RW, RH), trans_results[jid]).resize((480, 270), Image.LANCZOS)
        qc.paste(im_f, (x0, y0 + 26))
    qc_path = os.path.join(WORK_DIR, "render_video_qc.jpg")
    qc.save(qc_path, quality=90)
    print(f"      Mid-transition QC saved: {qc_path}", flush=True)

    # Synthesize clean cinema audio bed
    wav_path = os.path.join(WORK_DIR, "cinema_audio.wav")
    synthesize_cinema_audio(total_sec, trans_times, wav_path)

    # Pipe frames into FFmpeg -> 16:9 Full HD 1920x1080 Master (libx264 CRF 18, -14 LUFS)
    print(f"[4/4] Encoding 16:9 Full HD ({OUT_16x9})...", flush=True)
    cmd16 = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{RW}x{RH}", "-r", str(FPS), "-i", "pipe:0",
        "-i", wav_path,
        "-vf", "scale=1920:1080:flags=lanczos,format=yuv420p",
        "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
        "-c:v", "libx264", "-preset", "superfast", "-crf", "18", "-g", "60",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100",
        "-shortest", "-movflags", "+faststart",
        OUT_16x9,
    ]
    proc = subprocess.Popen(cmd16, stdin=subprocess.PIPE)
    for si in range(8):
        hold_n = int(round(HOLD_SECS[si] * FPS))
        sf = static_frames[si]
        for _ in range(hold_n):
            proc.stdin.write(sf)
        if si < 7:
            _, start_j, nf = trans_meta[si]
            for j in range(start_j, start_j + nf):
                proc.stdin.write(trans_results[j])
    proc.stdin.close()
    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"FFmpeg 16:9 failed rc={rc}")

    # Also build 9:16 TikTok / Reels ready vertical edition with fast bokeh studio backdrop + POV hook!
    ap = argparse.ArgumentParser(description="Render 16:9 Full HD + 9:16 TikTok PowerPoint Morph videos")
    ap.add_argument("--lang", choices=("ru", "kz"), default="ru", help="TikTok POV hook language (default: ru)")
    ap.add_argument(
        "--handle",
        default=os.environ.get("WATERMARK_HANDLE", "@builders_ai"),
        help="Watermark handle shown below the frame",
    )
    ap.add_argument("--gallery", action="store_true", help="Copy 9:16 video to /sdcard/DCIM/Camera and run termux-media-scan")
    args = ap.parse_args()

    out_9x16 = OUT_9x16_DEFAULT if args.lang == "ru" else "/sdcard/Download/Qazaq_Handygy_MORPH_TikTok_9x16.mp4"
    print(f"      Encoding 9:16 TikTok edition ({out_9x16})...", flush=True)
    ov = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    f_hook = ImageFont.truetype(v3.FONT_SANS_BOLD, 46 if args.lang == "ru" else 48)
    f_cta = ImageFont.truetype(v3.FONT_SANS_BOLD, 30)
    hook_lines = (
        ["POV: Ты умеешь делать", "презентации в PowerPoint"]
        if args.lang == "ru"
        else ["POV: PowerPoint-та", "презентация жасай аласың"]
    )
    for idx_l, ln in enumerate(hook_lines):
        bb = od.textbbox((0, 0), ln, font=f_hook)
        tw = bb[2] - bb[0]
        od.text(((1080 - tw) // 2, 345 + idx_l * 64), ln, fill=(250, 246, 238, 245), font=f_hook)
    title_str = "Казахское ханство (1465–2026)" if args.lang == "ru" else "Қазақ хандығы (1465–2026)"
    cta = f"{title_str}  •  {args.handle}"
    bb2 = od.textbbox((0, 0), cta, font=f_cta)
    od.text(((1080 - (bb2[2] - bb2[0])) // 2, 1345), cta, fill=(214, 178, 108, 225), font=f_cta)
    ov_path = os.path.join(WORK_DIR, f"tiktok_overlay_{args.lang}.png")
    ov.save(ov_path)

    # 20x faster bokeh blur: downscale BG to 135x240 -> light boxblur -> upscale to 1080x1920
    cmd9 = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", OUT_16x9, "-i", ov_path,
        "-filter_complex",
        "[0:v]scale=135:240:force_original_aspect_ratio=increase,crop=135:240,boxblur=4:2,scale=1080:1920:flags=bilinear,eq=brightness=-0.34:saturation=0.85[bg];"
        "[0:v]scale=1040:585:flags=lanczos,pad=1048:593:4:4:color=0xC8A04A[fg];"
        "[bg][fg]overlay=(W-w)/2:(H-h)/2[v1];"
        "[v1][1:v]overlay=0:0,format=yuv420p[vout]",
        "-map", "[vout]", "-map", "0:a",
        "-c:v", "libx264", "-preset", "superfast", "-crf", "19", "-g", "60",
        "-c:a", "copy", "-movflags", "+faststart",
        out_9x16,
    ]
    subprocess.run(cmd9, check=True)

    if args.gallery:
        cam_dir = "/sdcard/DCIM/Camera"
        os.makedirs(cam_dir, exist_ok=True)
        dst = os.path.join(cam_dir, os.path.basename(out_9x16))
        shutil.copy2(out_9x16, dst)
        subprocess.run(["termux-media-scan", dst], check=False)
        print(f"GALLERY_INDEXED: {dst}", flush=True)

    # Probe both outputs
    for p in (OUT_16x9, out_9x16):
        sz = os.path.getsize(p) / (1024 * 1024)
        dur = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,duration", "-of", "compact=p=0:nk=1", p],
            text=True
        ).strip().replace("\n", " | ")
        print(f"DONE: {p} ({sz:.2f} MB) -> {dur}", flush=True)
    print(f"TOTAL_TIME: {time.monotonic() - t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
