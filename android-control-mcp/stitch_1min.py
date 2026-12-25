#!/data/data/com.termux/files/home/android-control-mcp/stitch_1min.py
"""Assemble 8 seamless 360p Omni 1.2 clips into a single zero-seam 60.0s video."""
import os, subprocess, sys

WORK = "/sdcard/Movies/BuildersAI_Work"
OUT = "/sdcard/Download/BuildersAI_Snowy_Cabin_1min_360p.mp4"
XFADE_DUR = 0.12   # 3 frames @ 24fps — invisible micro-blend to erase encoding seam
AFADE_DUR = 0.25   # smooth audio crossfade
TRIM_START = 0.042 # drop 1 duplicate boundary frame on clips 2..8

def get_duration(path: str) -> float:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path],
        text=True,
    ).strip()
    return float(out)

def main():
    clips = [os.path.join(WORK, f"clip_{i:02d}.mp4") for i in range(1, 9)]
    for c in clips:
        if not os.path.exists(c):
            raise FileNotFoundError(c)

    durs = [get_duration(c) for c in clips]
    print("Clip durations:", [round(d, 3) for d in durs])

    # Pre-normalize each clip (trim 1 boundary frame on clips 2..8, uniform 24fps / 48kHz stereo)
    norm_clips = []
    norm_durs = []
    for idx, (c, d) in enumerate(zip(clips, durs)):
        nc = os.path.join(WORK, f"norm_{idx+1:02d}.mp4")
        ss = TRIM_START if idx > 0 else 0.0
        # Also trim 0.04s off very end of clips 1..7 to avoid trailing codec silence/freeze
        t_dur = (d - ss - (0.04 if idx < len(clips) - 1 else 0.0))
        subprocess.run([
            "ffmpeg", "-y", "-ss", f"{ss:.4f}", "-i", c, "-t", f"{t_dur:.4f}",
            "-vf", "fps=24,scale=360:640,setsar=1,format=yuv420p",
            "-af", "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo",
            "-c:v", "libx264", "-crf", "16", "-preset", "veryfast",
            "-c:a", "aac", "-b:a", "192k", nc
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        norm_clips.append(nc)
        norm_durs.append(get_duration(nc))

    print("Normalized durations:", [round(d, 3) for d in norm_durs])

    # Build xfade + acrossfade filtergraph
    inputs = []
    for nc in norm_clips:
        inputs.extend(["-i", nc])

    v_filters = []
    a_filters = []
    cur_v = "[0:v]"
    cur_a = "[0:a]"
    cur_len = norm_durs[0]

    for i in range(1, len(norm_clips)):
        offset = max(0.0, cur_len - XFADE_DUR)
        out_v = f"[v{i}]" if i < len(norm_clips) - 1 else "[vout]"
        out_a = f"[a{i}]" if i < len(norm_clips) - 1 else "[aout]"
        v_filters.append(f"{cur_v}[{i}:v]xfade=transition=fade:duration={XFADE_DUR:.3f}:offset={offset:.4f}{out_v}")
        a_filters.append(f"{cur_a}[{i}:a]acrossfade=d={AFADE_DUR:.3f}:c1=tri:c2=tri{out_a}")
        cur_v = out_v
        cur_a = out_a
        cur_len = offset + norm_durs[i]

    # Add gentle 0.6s audio fade-out at 59.4s and trim to exact 60.0s
    a_filters.append("[aout]afade=t=out:st=59.4:d=0.6[afinal]")
    fc = ";".join(v_filters + a_filters)

    cmd = [
        "ffmpeg", "-y", *inputs,
        "-filter_complex", fc,
        "-map", "[vout]", "-map", "[afinal]",
        "-t", "60.0",
        "-c:v", "libx264", "-crf", "18", "-preset", "fast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
        OUT,
    ]
    subprocess.run(cmd, check=True)
    final_dur = get_duration(OUT)
    print(f"SUCCESS: {OUT} | duration={final_dur:.3f}s | size={os.path.getsize(OUT)} bytes")

if __name__ == "__main__":
    main()
