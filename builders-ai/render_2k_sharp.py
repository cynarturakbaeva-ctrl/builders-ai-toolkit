#!/data/data/com.termux/files/usr/bin/python3
"""
Razor-Sharp 2K (1440x2560, YouTube VP9-forced) Master Renderer from Flow 720p AI-Upscaled clips.
- Exact 2x integer Lanczos upscale (720x1280 -> 1440x2560) with ZERO hqdn3d blur!
- Gentle micro-sharpen (unsharp=3:3:0.35:3:3:0.0) + subtle cinematic color pop
- Frame-accurate boundary trims + seamless xfade (0.083s chained / 0.292s scene shift)
- Synced audio acrossfade + 45Hz highpass + YouTube -14 LUFS loudness mastering
- High-bitrate H.264 (+faststart) ready for YouTube 2K VP9 streaming
"""

import json
import os
import subprocess
import time
from typing import List, Tuple

SRC_DIR = "/sdcard/Movies/BuildersAI_PoolBunker_720p"
NORM_DIR = "/sdcard/Movies/BuildersAI_PoolBunker_720p/_norm_2k"
OUT_DL = "/sdcard/Download/BuildersAI_Pool_Bunker_2min_2K_Sharp.mp4"
OUT_DCIM = "/sdcard/DCIM/BuildersAI_Pool_Bunker_2min_2K_Sharp.mp4"

# Same-camera chained clips (trim 4 frames = 0.167s head for zero freeze)
CHAINED = {2, 3, 4, 5, 6, 7, 9, 10, 11, 12, 13, 14, 16}


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def probe(path: str) -> dict:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration,size,bit_rate:stream=codec_type,width,height", "-of", "json", path],
        text=True, timeout=20,
    )
    d = json.loads(out)
    f = d.get("format") or {}
    v = next((s for s in (d.get("streams") or []) if s.get("codec_type") == "video"), {})
    has_a = any(s.get("codec_type") == "audio" for s in (d.get("streams") or []))
    return {
        "dur": float(f.get("duration") or 0.0),
        "size": int(f.get("size") or 0),
        "kbps": int(int(f.get("bit_rate") or 0) / 1000),
        "w": int(v.get("width") or 0),
        "h": int(v.get("height") or 0),
        "has_audio": has_a,
    }


def main() -> None:
    t0 = time.monotonic()
    os.makedirs(NORM_DIR, exist_ok=True)
    clips: List[Tuple[int, str, float, bool]] = []

    # 1. Normalize & exact 2x Lanczos upscale each 720p clip (low RAM, 1 clip at a time)
    for cid in range(1, 17):
        src = os.path.join(SRC_DIR, f"clip_{cid:02d}.mp4")
        if not os.path.isfile(src):
            raise FileNotFoundError(src)
        info = probe(src)
        is_ch = cid in CHAINED
        ss = 0.167 if is_ch else 0.0
        dur = max(1.0, info["dur"] - ss - 0.083)
        dst = os.path.join(NORM_DIR, f"norm_{cid:02d}.mp4")

        # Exact 2x integer upscale (720x1280 -> 1440x2560), ZERO hqdn3d blur, ultra-clean micro-sharpen
        vf = (
            "scale=1440:2560:flags=lanczos,"
            "unsharp=3:3:0.35:3:3:0.0,"
            "eq=contrast=1.03:saturation=1.06:brightness=0.005,"
            "fps=24,format=yuv420p"
        )
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{ss:.3f}", "-i", src, "-t", f"{dur:.3f}"]
        if not info["has_audio"]:
            cmd += ["-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo", "-map", "0:v:0", "-map", "1:a:0"]
        else:
            cmd += ["-map", "0:v:0", "-map", "0:a:0"]

        cmd += [
            "-vf", vf,
            "-af", "highpass=f=45,aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "15", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            dst,
        ]
        log(f"Prep 2K Clip {cid:02d} ({info['w']}x{info['h']} {info['kbps']}kbps -> 1440x2560, {dur:.2f}s)...")
        subprocess.run(cmd, check=True, timeout=180)
        nd = probe(dst)["dur"]
        clips.append((cid, dst, nd, is_ch))

    log(f"All 16 clips prepared in {int(time.monotonic()-t0)}s. Rendering seamless 2K master...")

    # 2. Stitch in 2 halves (1..8, 9..16) then final join to stay super RAM-safe on Android!
    def stitch_group(group: List[Tuple[int, str, float, bool]], out_p: str, final_fade: bool) -> float:
        inputs = []
        for _, p, _, _ in group:
            inputs += ["-i", p]
        vf_parts = []
        af_parts = []
        cur_v, cur_a = "[0:v]", "[0:a]"
        tl = group[0][2]
        for i in range(1, len(group)):
            _, _, d_i, is_ch = group[i]
            xf_v = 0.083 if is_ch else 0.292
            xf_a = 0.20 if is_ch else 0.30
            off = max(0.1, tl - xf_v)
            nv, na = f"[v{i}]", f"[a{i}]"
            vf_parts.append(f"{cur_v}[{i}:v]xfade=transition=fade:duration={xf_v:.3f}:offset={off:.3f}{nv}")
            af_parts.append(f"{cur_a}[{i}:a]acrossfade=d={xf_a:.3f}:c1=tri:c2=tri{na}")
            cur_v, cur_a = nv, na
            tl = off + d_i

        if final_fade:
            fd = 0.9
            fs = max(1.0, tl - fd)
            vf_parts.append(f"{cur_v}fade=t=out:st={fs:.3f}:d={fd:.2f},format=yuv420p[vout]")
            af_parts.append(f"{cur_a}loudnorm=I=-14:TP=-1.5:LRA=11,afade=t=out:st={fs:.3f}:d={fd:.2f}[aout]")
            v_enc = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-maxrate", "22M", "-bufsize", "44M", "-pix_fmt", "yuv420p"]
        else:
            vf_parts.append(f"{cur_v}format=yuv420p[vout]")
            af_parts.append(f"{cur_a}anull[aout]")
            v_enc = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "15", "-pix_fmt", "yuv420p"]

        cmd = (
            ["ffmpeg", "-y", "-loglevel", "warning"]
            + inputs
            + ["-filter_complex", ";".join(vf_parts + af_parts), "-map", "[vout]", "-map", "[aout]"]
            + v_enc
            + ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", out_p]
        )
        subprocess.run(cmd, check=True, timeout=600)
        return probe(out_p)["dur"]

    p1 = os.path.join(NORM_DIR, "part1.mp4")
    p2 = os.path.join(NORM_DIR, "part2.mp4")
    d1 = stitch_group(clips[:8], p1, final_fade=False)
    log(f"Part 1 (Clips 01-08) stitched: {d1:.2f}s")
    d2 = stitch_group(clips[8:], p2, final_fade=False)
    log(f"Part 2 (Clips 09-16) stitched: {d2:.2f}s")

    # Join Part 1 + Part 2 (Clip 08 -> Clip 09 is same-camera chained interior!)
    d_final = stitch_group([(1, p1, d1, False), (2, p2, d2, True)], OUT_DL, final_fade=True)
    fin = probe(OUT_DL)
    log(f"🎉 2K MASTER READY: {OUT_DL} | {fin['w']}x{fin['h']} | {fin['dur']:.2f}s | {fin['kbps']} kbps | {fin['size']/(1024*1024):.1f} MB | total {int(time.monotonic()-t0)}s")

    # Copy to DCIM for Gallery visibility
    subprocess.run(["cp", "-f", OUT_DL, OUT_DCIM], check=True)
    log(f"Copied to {OUT_DCIM}")


if __name__ == "__main__":
    main()
