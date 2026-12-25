#!/data/data/com.termux/files/usr/bin/python3
"""Grab newest downloaded Google Flow MP4 from /sdcard/Download, save as clip_XX.mp4, extract exact last frame."""
import glob, os, shutil, subprocess, sys, tempfile, time

WORK = "/sdcard/Movies/BuildersAI_Work"
FRAMES = "/sdcard/Pictures/FlowFrames"
SEEN = os.path.join(WORK, ".seen_mp4s.txt")

def load_seen():
    if not os.path.exists(SEEN):
        return set()
    with open(SEEN) as f:
        return set(l.strip() for l in f if l.strip())

def add_seen(p):
    with open(SEEN, "a") as f:
        f.write(p + "\n")

def extract_last_frame(mp4_path, out_png):
    with tempfile.TemporaryDirectory() as td:
        pat = os.path.join(td, "f_%04d.png")
        subprocess.run(
            ["ffmpeg", "-y", "-sseof", "-0.6", "-i", mp4_path, pat],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        imgs = sorted(glob.glob(os.path.join(td, "f_*.png")))
        if not imgs:
            raise RuntimeError("No frames extracted from tail of " + mp4_path)
        shutil.copyfile(imgs[-1], out_png)
        return len(imgs)

def main():
    clip_num = int(sys.argv[1])
    use_existing = (len(sys.argv) > 2 and sys.argv[2] == "--existing")
    dst = os.path.join(WORK, f"clip_{clip_num:02d}.mp4")
    frame_dst = os.path.join(FRAMES, f"frame_{clip_num:02d}.png")

    if not use_existing:
        seen = load_seen()
        found = None
        for _ in range(30):
            cands = []
            for p in glob.glob("/sdcard/Download/*.mp4"):
                bn = os.path.basename(p)
                if bn.startswith(".") or p in seen:
                    continue
                try:
                    mt = os.path.getmtime(p)
                    sz = os.path.getsize(p)
                    if time.time() - mt < 240 and sz > 100000:
                        cands.append((mt, p))
                except OSError:
                    pass
            if cands:
                cands.sort(reverse=True)
                found = cands[0][1]
                # Wait briefly to make sure write finished
                sz1 = os.path.getsize(found)
                time.sleep(0.4)
                if os.path.getsize(found) == sz1:
                    break
            time.sleep(0.5)
        if not found:
            print("ERROR: No new MP4 found in /sdcard/Download")
            sys.exit(1)
        shutil.copy2(found, dst)
        add_seen(found)
        print("SOURCE:", found)

    n_tail = extract_last_frame(dst, frame_dst)
    probe = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=width,height,r_frame_rate,codec_name",
         "-of", "default=noprint_wrappers=1", dst],
        text=True
    )
    print(f"CLIP: {dst} ({os.path.getsize(dst)} bytes)")
    print(f"FRAME: {frame_dst} ({os.path.getsize(frame_dst)} bytes, picked last of {n_tail} tail frames)")
    print(probe.strip())

if __name__ == "__main__":
    main()
