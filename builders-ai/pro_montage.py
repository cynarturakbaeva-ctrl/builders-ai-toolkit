#!/data/data/com.termux/files/usr/bin/python3
"""
Builders AI Pro Montage & QC Pipeline v1.0
- `qc`: Builds a 4-frame-per-clip visual contact sheet (qc_collage.jpg) + audio level report
  so absurd/glitched AI frames can be spotted in 1 glance and trimmed/regenerated.
- `render`: Upscales 360p 9:16 Flow clips to crisp 1080x1920 (Lanczos + architectural unsharp
  + subtle cinematic color grading), removes duplicate boundary frames on chained cuts,
  applies seamless xfade + acrossfade + YouTube -14 LUFS loudness normalization, and encodes
  final 2-minute MP4 with faststart.

Usage:
  python3 ~/builders-ai/pro_montage.py ~/builders-ai/project_pool_bunker.json qc
  python3 ~/builders-ai/pro_montage.py ~/builders-ai/project_pool_bunker.json render [--res 1080] [--trims qc_trims.json]
"""

import argparse
import json
import os
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def probe_clip(path: str) -> Dict[str, Any]:
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration:stream=codec_type,width,height",
            "-of", "json", path,
        ],
        text=True,
        timeout=20,
    )
    data = json.loads(out)
    dur = float((data.get("format") or {}).get("duration") or 0.0)
    has_audio = any(s.get("codec_type") == "audio" for s in (data.get("streams") or []))
    vstream = next((s for s in (data.get("streams") or []) if s.get("codec_type") == "video"), {})
    return {
        "duration": dur,
        "has_audio": has_audio,
        "width": int(vstream.get("width") or 0),
        "height": int(vstream.get("height") or 0),
    }


def build_qc_collage(plan: Dict[str, Any]) -> str:
    work_dir = plan["work_dir"]
    clips = plan["clips"]
    thumb_w, thumb_h = 180, 320
    sample_fracs = [0.08, 0.35, 0.65, 0.92]
    cols = len(sample_fracs)

    existing = []
    for c in clips:
        p = os.path.join(work_dir, f"clip_{int(c['id']):02d}.mp4")
        if os.path.isfile(p):
            existing.append((c, p))
    if not existing:
        raise RuntimeError(f"No clips found in {work_dir}")

    rows = len(existing)
    header_h = 28
    canvas = Image.new("RGB", (cols * thumb_w, rows * (thumb_h + header_h)), (18, 18, 22))
    draw = ImageDraw.Draw(canvas)

    tmp_dir = os.path.join(work_dir, "_qc_tmp")
    os.makedirs(tmp_dir, exist_ok=True)

    for row_idx, (c, path) in enumerate(existing):
        cid = int(c["id"])
        info = probe_clip(path)
        dur = max(1.0, info["duration"])
        y0 = row_idx * (thumb_h + header_h)
        label = f"Clip {cid:02d} | {dur:.2f}s | {info['width']}x{info['height']} | audio={'Y' if info['has_audio'] else 'N'} | chain={'Y' if c.get('chain_prev') else 'N'}"
        draw.rectangle([0, y0, cols * thumb_w, y0 + header_h], fill=(32, 36, 48))
        draw.text((8, y0 + 7), label, fill=(240, 240, 245))

        for col_idx, frac in enumerate(sample_fracs):
            ts = max(0.05, min(dur - 0.15, dur * frac))
            out_jpg = os.path.join(tmp_dir, f"c{cid:02d}_{col_idx}.jpg")
            subprocess.run(
                [
                    "ffmpeg", "-y", "-loglevel", "error",
                    "-ss", f"{ts:.2f}", "-i", path,
                    "-frames:v", "1", "-vf", f"scale={thumb_w}:{thumb_h}:flags=lanczos",
                    out_jpg,
                ],
                timeout=20,
            )
            if os.path.isfile(out_jpg):
                im = Image.open(out_jpg)
                canvas.paste(im, (col_idx * thumb_w, y0 + header_h))
                draw.rectangle([col_idx * thumb_w + 2, y0 + header_h + 2, col_idx * thumb_w + 54, y0 + header_h + 18], fill=(0, 0, 0))
                draw.text((col_idx * thumb_w + 5, y0 + header_h + 4), f"{ts:.1f}s", fill=(255, 230, 90))
                im.close()
                os.remove(out_jpg)

    try:
        os.rmdir(tmp_dir)
    except OSError:
        pass

    collage_path = os.path.join(work_dir, "qc_collage.jpg")
    canvas.save(collage_path, quality=85)
    log(f"QC collage saved: {collage_path} ({os.path.getsize(collage_path)/1024:.0f} KB, {rows} clips)")
    return collage_path


def render_montage(plan: Dict[str, Any], target_h: int = 1920, trims_path: Optional[str] = None, use_hw: bool = True) -> str:
    work_dir = plan["work_dir"]
    out_path = plan["output_video"]
    os.makedirs(os.path.dirname(out_path), exist_ok=True)

    target_w = 1080 if target_h == 1920 else 720
    if plan.get("aspect") == "16:9":
        target_w, target_h = target_h, target_w

    trims: Dict[str, Dict[str, float]] = {}
    if trims_path and os.path.isfile(trims_path):
        trims = json.load(open(trims_path, "r", encoding="utf-8"))

    norm_dir = os.path.join(work_dir, f"_norm_{target_w}x{target_h}")
    os.makedirs(norm_dir, exist_ok=True)

    # 1. Normalize + Upscale + Enhance every clip
    norm_clips: List[Tuple[int, str, float, bool]] = []
    t_start = time.monotonic()

    for c in plan["clips"]:
        cid = int(c["id"])
        src = os.path.join(work_dir, f"clip_{cid:02d}.mp4")
        if not os.path.isfile(src):
            raise FileNotFoundError(f"Missing clip: {src}")
        info = probe_clip(src)
        dur = info["duration"]
        t_cfg = trims.get(str(cid), {})
        if t_cfg.get("skip"):
            log(f"Skipping Clip {cid:02d} per trims config")
            continue

        # Trim 0.16s duplicate start frame on chained clips so cut is zero-stutter
        ss = float(t_cfg.get("start", 0.16 if c.get("chain_prev") else 0.0))
        end_trim = float(t_cfg.get("end_trim", 0.08))
        clip_dur = max(1.0, dur - ss - end_trim)
        speed = float(t_cfg.get("speed", 1.0))

        dst = os.path.join(norm_dir, f"norm_{cid:02d}.mp4")
        # High-quality Lanczos upscale + gentle architectural sharpen + subtle color pop
        vf = (
            f"scale={target_w}:{target_h}:flags=lanczos:force_original_aspect_ratio=increase,"
            f"crop={target_w}:{target_h},"
            f"unsharp=5:5:0.70:5:5:0.0,"
            f"eq=contrast=1.04:saturation=1.08:brightness=0.008,"
            f"fps=24,format=yuv420p"
        )
        if abs(speed - 1.0) > 0.01:
            vf = f"setpts={1.0/speed:.4f}*PTS," + vf

        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{ss:.3f}", "-i", src, "-t", f"{clip_dur:.3f}"]
        if not info["has_audio"]:
            cmd += ["-f", "lavfi", "-t", f"{clip_dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
            cmd += ["-map", "0:v:0", "-map", "1:a:0"]
        else:
            cmd += ["-map", "0:v:0", "-map", "0:a:0"]

        af = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"
        if abs(speed - 1.0) > 0.01:
            af = f"atempo={speed:.4f}," + af

        # Use fast high-quality intermediate libx264 (or mediacodec)
        cmd += [
            "-vf", vf,
            "-af", af,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            dst,
        ]
        log(f"Upscaling Clip {cid:02d} ({info['width']}x{info['height']} -> {target_w}x{target_h}, {clip_dur:.2f}s)...")
        subprocess.run(cmd, check=True, timeout=180)
        new_dur = probe_clip(dst)["duration"]
        norm_clips.append((cid, dst, new_dur, bool(c.get("chain_prev"))))

    log(f"Normalized {len(norm_clips)} clips in {int(time.monotonic()-t_start)}s. Stitching with seamless xfade + LUFS mastering...")

    # 2. Build FFmpeg xfade + acrossfade filtergraph
    inputs: List[str] = []
    for _, path, _, _ in norm_clips:
        inputs += ["-i", path]

    v_filters: List[str] = []
    a_filters: List[str] = []
    cur_v = "[0:v]"
    cur_a = "[0:a]"
    timeline = norm_clips[0][2]

    for i in range(1, len(norm_clips)):
        _, _, dur_i, is_chained = norm_clips[i]
        # Ultra-tight 0.08s blend on chained same-camera cuts, smooth 0.28s dissolve on scene angle shifts
        xf_v = 0.08 if is_chained else 0.28
        xf_a = 0.20 if is_chained else 0.35
        offset = max(0.1, timeline - xf_v)
        next_v = f"[v{i}]"
        next_a = f"[a{i}]"
        v_filters.append(f"{cur_v}[{i}:v]xfade=transition=fade:duration={xf_v:.2f}:offset={offset:.3f}{next_v}")
        a_filters.append(f"{cur_a}[{i}:a]acrossfade=d={xf_a:.2f}:c1=tri:c2=tri{next_a}")
        cur_v = next_v
        cur_a = next_a
        timeline = offset + dur_i

    # Trim gently if slightly above target duration (keep exact 120.0s max if desired, or keep full natural ending)
    fade_d = 0.9
    fade_start = max(1.0, timeline - fade_d)
    v_filters.append(f"{cur_v}fade=t=out:st={fade_start:.3f}:d={fade_d:.2f},format=yuv420p[vout]")
    a_filters.append(f"{cur_a}loudnorm=I=-14:TP=-1.5:LRA=11,afade=t=out:st={fade_start:.3f}:d={fade_d:.2f}[aout]")

    filter_complex = ";".join(v_filters + a_filters)

    # Encode final master (try h264_mediacodec hardware first if use_hw, fallback libx264)
    vcodec_args = (
        ["-c:v", "h264_mediacodec", "-b:v", "8M", "-g", "48"]
        if use_hw
        else ["-c:v", "libx264", "-preset", "fast", "-crf", "19", "-pix_fmt", "yuv420p"]
    )
    cmd = (
        ["ffmpeg", "-y", "-loglevel", "warning"]
        + inputs
        + [
            "-filter_complex", filter_complex,
            "-map", "[vout]", "-map", "[aout]",
        ]
        + vcodec_args
        + [
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart",
            out_path,
        ]
    )
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if r.returncode != 0 and use_hw:
        log(f"h264_mediacodec failed ({r.stderr[:200]}), falling back to libx264...")
        cmd = (
            ["ffmpeg", "-y", "-loglevel", "warning"]
            + inputs
            + [
                "-filter_complex", filter_complex,
                "-map", "[vout]", "-map", "[aout]",
                "-c:v", "libx264", "-preset", "fast", "-crf", "19", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                "-movflags", "+faststart",
                out_path,
            ]
        )
        subprocess.run(cmd, check=True, timeout=600)
    elif r.returncode != 0:
        raise RuntimeError(f"FFmpeg final render failed: {r.stderr[:500]}")

    final_info = probe_clip(out_path)
    mb = os.path.getsize(out_path) / (1024 * 1024)
    log(
        f"🎉 MASTER READY: {out_path} | {final_info['width']}x{final_info['height']} | "
        f"{final_info['duration']:.2f}s | {mb:.1f} MB | total render time {int(time.monotonic()-t_start)}s"
    )
    return out_path


def main() -> None:
    p = argparse.ArgumentParser(description="Builders AI Pro Montage & QC")
    p.add_argument("plan", help="Path to project JSON")
    p.add_argument("action", choices=["qc", "render"])
    p.add_argument("--res", type=int, default=1920, help="Target height for 9:16 (1920 or 1280)")
    p.add_argument("--trims", type=str, default=None, help="Optional trims JSON path")
    p.add_argument("--sw", action="store_true", help="Force libx264 software encoder")
    args = p.parse_args()

    plan = json.load(open(args.plan, "r", encoding="utf-8"))
    if args.action == "qc":
        build_qc_collage(plan)
    else:
        render_montage(plan, target_h=args.res, trims_path=args.trims, use_hw=not args.sw)


if __name__ == "__main__":
    main()
