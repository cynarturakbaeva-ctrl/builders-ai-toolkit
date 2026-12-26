#!/data/data/com.termux/files/usr/bin/python3
"""
Builders AI — Bulletproof Viral ~50s 2K (1440x2560, YouTube VP9-ready) Shorts Renderer v2.0
Fixes FFmpeg 9 xfade EOF-drop bug by using frame-locked concat with exact video==audio duration
matching and post-render visual timeline verification!

Timeline (~50s exact):
  0:00-0:02.0  Payoff Hook (night glowing pool bunker + "SECRET BUNKER / UNDER A POOL")
  0:02-0:21    ALL 7 Exterior Construction Clips (excavator -> concrete -> beams -> glass -> deck -> water -> dusk!)
  0:21-0:39    ALL 6 Interior Construction Clips (framing -> oak slats -> fireplace -> sofa -> nook -> night rain!)
  0:39-0:50    ALL 3 Cinematic Night Finale Clips (cozy rain -> grass hatch closing -> pullback + "RATE IT 1 - 10")
"""

import json
import os
import subprocess
import time

from PIL import Image, ImageDraw, ImageFont

SRC_DIR = "/sdcard/Movies/BuildersAI_PoolBunker_720p"
WORK_DIR = "/sdcard/Movies/BuildersAI_PoolBunker_720p/_viral_v2"
OUT_DL = "/sdcard/Download/BuildersAI_Pool_Bunker_Viral_2K.mp4"
OUT_DCIM = "/sdcard/DCIM/BuildersAI_Pool_Bunker_Viral_2K.mp4"
FONT_BOLD = "/system/fonts/DroidSans-Bold.ttf"


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def probe_streams(path: str) -> dict:
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "stream=codec_type,duration,width,height,nb_frames:format=duration,size,bit_rate",
            "-of", "json", path,
        ],
        text=True, timeout=20,
    )
    d = json.loads(out)
    v = next((s for s in (d.get("streams") or []) if s.get("codec_type") == "video"), {})
    a = next((s for s in (d.get("streams") or []) if s.get("codec_type") == "audio"), {})
    f = d.get("format") or {}
    return {
        "v_dur": float(v.get("duration") or 0.0),
        "a_dur": float(a.get("duration") or 0.0),
        "dur": float(f.get("duration") or 0.0),
        "w": int(v.get("width") or 0),
        "h": int(v.get("height") or 0),
        "size": int(f.get("size") or 0),
        "kbps": int(int(f.get("bit_rate") or 0) / 1000),
        "has_audio": bool(a),
    }


def make_caption_png(out_path: str, line1: str, line2: str, y_center: int, accent_color=(90, 230, 255, 255)) -> None:
    img = Image.new("RGBA", (1440, 2560), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    f1 = ImageFont.truetype(FONT_BOLD, 92)
    f2 = ImageFont.truetype(FONT_BOLD, 102)
    b1 = draw.textbbox((0, 0), line1, font=f1)
    w1, h1 = b1[2] - b1[0], b1[3] - b1[1]
    b2 = draw.textbbox((0, 0), line2, font=f2)
    w2, h2 = b2[2] - b2[0], b2[3] - b2[1]
    pad_x, pad_y, gap = 52, 34, 22
    box_w = max(w1, w2) + pad_x * 2
    box_h = h1 + h2 + gap + pad_y * 2
    x0 = (1440 - box_w) // 2
    y0 = y_center - box_h // 2
    draw.rounded_rectangle([x0, y0, x0 + box_w, y0 + box_h], radius=38, fill=(10, 14, 22, 168), outline=(255, 255, 255, 55), width=3)
    draw.text(((1440 - w1) // 2, y0 + pad_y - b1[1]), line1, font=f1, fill=(255, 255, 255, 255), stroke_width=6, stroke_fill=(0, 0, 0, 230))
    draw.text(((1440 - w2) // 2, y0 + pad_y + h1 + gap - b2[1]), line2, font=f2, fill=accent_color, stroke_width=6, stroke_fill=(0, 0, 0, 230))
    img.save(out_path)


def atempo_chain(speed: float) -> str:
    parts = []
    rem = speed
    while rem > 2.0:
        parts.append("atempo=2.0")
        rem /= 2.0
    while rem < 0.5:
        parts.append("atempo=0.5")
        rem /= 0.5
    parts.append(f"atempo={rem:.5f}")
    return ",".join(parts)


def main() -> None:
    t0 = time.monotonic()
    os.makedirs(WORK_DIR, exist_ok=True)

    hook_png = os.path.join(WORK_DIR, "hook_overlay.png")
    cta_png = os.path.join(WORK_DIR, "cta_overlay.png")
    make_caption_png(hook_png, "SECRET BUNKER", "UNDER A POOL", y_center=460, accent_color=(90, 230, 255, 255))
    make_caption_png(cta_png, "WOULD YOU LIVE HERE?", "RATE IT 1 - 10", y_center=1760, accent_color=(255, 215, 70, 255))

    # (label, clip_id, start_sec, src_dur_sec, speed, overlay_png)
    # Exact target output duration = ~50.5s with EVERY SINGLE construction stage crystal clear!
    plan = [
        # 0:00 - 0:02.0  PAYOFF HOOK (2.0s exact!)
        ("00_hook", 15, 0.80, 2.00, 1.00, hook_png),
        # 0:02 - 0:21    ALL 7 EXTERIOR CONSTRUCTION CLIPS (~2.7s each = ~19.0s)
        ("01_dig",   1, 0.00, 7.90, 2.80, None),
        ("02_conc",  2, 0.18, 7.72, 2.85, None),
        ("03_beam",  3, 0.18, 7.72, 2.85, None),
        ("04_glas",  4, 0.18, 7.72, 2.65, None),
        ("05_deck",  5, 0.18, 7.72, 2.90, None),
        ("06_pool",  6, 0.18, 7.72, 2.70, None),
        ("07_dusk",  7, 0.18, 7.72, 2.75, None),
        # 0:21 - 0:39    ALL 6 INTERIOR CONSTRUCTION CLIPS (~18.0s)
        ("08_fram",  8, 0.00, 7.90, 2.80, None),
        ("09_wood",  9, 0.18, 7.72, 2.80, None),
        ("10_fire", 10, 0.18, 7.72, 2.60, None),
        ("11_sofa", 11, 0.18, 7.72, 2.60, None),
        ("12_nook", 12, 0.18, 7.72, 2.65, None),
        ("13_rain", 13, 0.18, 7.72, 2.15, None),
        # 0:39 - 0:50    ALL 3 CINEMATIC NIGHT FINALE CLIPS (~11.0s)
        ("14_cozy", 14, 0.18, 4.50, 1.40, None),
        ("15_htch", 15, 0.20, 6.40, 1.75, None),
        ("16_out",  16, 0.18, 6.20, 1.50, cta_png),
    ]

    seg_paths = []
    expected_total = 0.0
    for label, cid, ss, src_dur, speed, ov_png in plan:
        src = os.path.join(SRC_DIR, f"clip_{cid:02d}.mp4")
        dst = os.path.join(WORK_DIR, f"seg_{label}.mp4")
        out_dur = src_dur / speed
        expected_total += out_dur

        vf_core = (
            f"trim=start={ss:.3f}:duration={src_dur:.3f},setpts=(PTS-STARTPTS)/{speed:.5f},"
            "scale=1440:2560:flags=lanczos,"
            "unsharp=3:3:0.35:3:3:0.0,"
            "eq=contrast=1.04:saturation=1.08:brightness=0.006,"
            "fps=30,format=yuv420p"
        )
        # Tiny 25ms audio fade-in/out on each cut = zero clicks while staying 100% exact length!
        af_core = (
            f"atrim=start={ss:.3f}:duration={src_dur:.3f},asetpts=PTS-STARTPTS,"
            f"{atempo_chain(speed)},highpass=f=45,aresample=48000,"
            f"aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"afade=t=in:st=0:d=0.025,afade=t=out:st={max(0.1, out_dur-0.025):.3f}:d=0.025"
        )

        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", src]
        if ov_png:
            cmd += ["-loop", "1", "-t", f"{out_dur:.3f}", "-i", ov_png]
            fc = f"[0:v]{vf_core}[bg];[bg][1:v]overlay=0:0:shortest=1,format=yuv420p[vout];[0:a]{af_core}[aout]"
        else:
            fc = f"[0:v]{vf_core}[vout];[0:a]{af_core}[aout]"

        cmd += [
            "-filter_complex", fc,
            "-map", "[vout]", "-map", "[aout]",
            "-t", f"{out_dur:.3f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-maxrate", "22M", "-bufsize", "44M",
            "-pix_fmt", "yuv420p", "-video_track_timescale", "30000",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            dst,
        ]
        subprocess.run(cmd, check=True, timeout=120)
        st = probe_streams(dst)
        assert abs(st["v_dur"] - st["a_dur"]) < 0.15, f"Mismatch on {label}: v={st['v_dur']} a={st['a_dur']}"
        log(f"Seg {label}: v={st['v_dur']:.2f}s a={st['a_dur']:.2f}s ({st['w']}x{st['h']})")
        seg_paths.append(dst)

    # Lossless video concat + single-pass YouTube -14 LUFS audio mastering (~2 seconds!)
    concat_txt = os.path.join(WORK_DIR, "concat.txt")
    with open(concat_txt, "w") as f:
        for p in seg_paths:
            f.write(f"file '{p}'\n")

    log(f"All 17 segments built in {int(time.monotonic()-t0)}s (expected {expected_total:.1f}s). Lossless video concat + LUFS audio...")
    subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "warning",
            "-f", "concat", "-safe", "0", "-i", concat_txt,
            "-c:v", "copy",
            "-af", f"loudnorm=I=-14:TP=-1.5:LRA=11,afade=t=out:st={max(1.0, expected_total-0.35):.3f}:d=0.35",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart",
            OUT_DL,
        ],
        check=True, timeout=120,
    )

    fin = probe_streams(OUT_DL)
    log(
        f"🔥 FINAL 2K VIRAL SHORTS VERIFIED: {OUT_DL} | {fin['w']}x{fin['h']} | "
        f"v={fin['v_dur']:.2f}s a={fin['a_dur']:.2f}s | {fin['kbps']} kbps | {fin['size']/(1024*1024):.1f} MB | total {int(time.monotonic()-t0)}s"
    )
    assert abs(fin["v_dur"] - fin["a_dur"]) < 0.5, f"Final v/a mismatch: v={fin['v_dur']} a={fin['a_dur']}"
    assert fin["v_dur"] > 45.0, f"Video too short: {fin['v_dur']}"

    subprocess.run(["cp", "-f", OUT_DL, OUT_DCIM], check=True)

    # Build 16-frame timeline verification collage across the ENTIRE video (0.8s .. end-0.8s)
    canvas = Image.new("RGB", (8 * 160, 2 * 284))
    draw = ImageDraw.Draw(canvas)
    for idx in range(16):
        ts = 0.8 + idx * ((fin["v_dur"] - 1.6) / 15.0)
        fp = os.path.join(WORK_DIR, f"tl_{idx:02d}.png")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{ts:.2f}", "-i", OUT_DL, "-frames:v", "1", "-vf", "scale=160:284", fp], check=True)
        im = Image.open(fp)
        r, c = divmod(idx, 8)
        canvas.paste(im, (c * 160, r * 284))
        draw.rectangle([c*160+2, r*284+2, c*160+60, r*284+22], fill=(0, 0, 0))
        draw.text((c*160+6, r*284+5), f"{ts:.1f}s", fill=(255, 230, 60))
        im.close()
        os.remove(fp)
    tl_path = os.path.join(WORK_DIR, "verify_timeline.jpg")
    canvas.save(tl_path, quality=88)
    log(f"✅ Timeline proof collage saved: {tl_path}")


if __name__ == "__main__":
    main()
