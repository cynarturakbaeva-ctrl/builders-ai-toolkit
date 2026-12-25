#!/data/data/com.termux/files/usr/bin/python3
"""
android-control MCP Server v3.0
Ultra-fast Android control over persistent Shizuku (rish) + UiDaemon v3 Reflex Engine:
- UiDaemon v3 (127.0.0.1:18766): ~10-50ms native ACTION_SET_TEXT, ACTION_CLICK, injectInputEvent,
  wait_for, scroll_until, back_until, and Kazakh/Cyrillic fuzzy matching (ZERO termux-clipboard-set
  timeouts, ZERO keyboard lag, ZERO screenshots / ZERO read_file turns!)
- Self-healing 1-turn flows (`batch`) with fail-safe live UI recovery on error
- Reusable parameterized muscle-memory `playbooks.json` (`run_playbook`, `save_playbook`)
- 7.5ms PIL downscale + JPEG fallback when visual inspection IS needed
- 1-step Android Intents (`web_search`, `open_url`) & per-app target memory (`ui_profiles.json`)
"""

import base64
import io
import json
import os
import re
import select
import shlex
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont, ImageStat

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
APPS_JSON = os.path.join(BASE_DIR, "apps.json")
PROFILES_JSON = os.path.join(BASE_DIR, "ui_profiles.json")
PLAYBOOKS_JSON = os.path.join(BASE_DIR, "playbooks.json")
LOCAL_DEX = os.path.join(BASE_DIR, "ui_daemon.dex")
REMOTE_DEX = "/data/local/tmp/ui_daemon.dex"
UI_DAEMON_PORT = int(os.environ.get("UI_DAEMON_PORT", "18766"))
UI_DAEMON_MIN_VERSION = 3

RISH_BIN = os.environ.get("RISH_BIN", os.path.expanduser("~/rish"))
RISH_APP_ID = os.environ.get("RISH_APPLICATION_ID", "com.termux")
RAW_CAP_PATH = "/data/local/tmp/.ac_raw.bin"
UI_XML_PATH = "/data/local/tmp/.ac_ui.xml"

SERVER_NAME = "android-control"
SERVER_VERSION = "3.0.0"

KEYCODES = {
    "home": 3, "back": 4, "call": 5, "endcall": 6,
    "up": 19, "down": 20, "left": 21, "right": 22, "center": 23,
    "vol_up": 24, "vol_down": 25, "power": 26, "camera": 27, "clear": 28,
    "tab": 61, "space": 62, "enter": 66, "delete": 67, "backspace": 67,
    "menu": 82, "search": 84, "media_play_pause": 85,
    "escape": 111, "esc": 111, "forward_del": 112,
    "move_home": 122, "move_end": 123, "recents": 187, "app_switch": 187,
    "cut": 277, "copy": 278, "paste": 279, "wakeup": 224, "sleep": 223,
}

GLOBAL_ACTION_KEYS = {"back", "home", "recents", "notifications", "quick_settings"}


def log(msg: str) -> None:
    sys.stderr.write(f"[android-control v3.0] {msg}\n")
    sys.stderr.flush()


def _b64(s: str) -> str:
    return base64.b64encode(s.encode("utf-8")).decode("ascii")


def _norm_kz(s: str) -> str:
    trans = str.maketrans({
        "ә": "а", "ң": "н", "ғ": "г", "қ": "к",
        "ө": "о", "ү": "у", "ұ": "у", "һ": "х",
        "і": "и", "й": "и", "ё": "е",
    })
    return s.strip().lower().translate(trans)


class RishSession:
    """Maintains a warm persistent Shizuku shell session for ~40-80ms command latency."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen] = None
        self._counter = 0

    def _start(self) -> None:
        self._close_unlocked()
        if not os.path.exists(RISH_BIN):
            raise RuntimeError(f"rish binary not found at {RISH_BIN}")
        env = os.environ.copy()
        env["RISH_APPLICATION_ID"] = RISH_APP_ID
        self._proc = subprocess.Popen(
            [RISH_BIN, "-c", "sh"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env=env,
            bufsize=0,
        )
        out, _ = self._exec_unlocked(
            f": > {RAW_CAP_PATH} && chmod 666 {RAW_CAP_PATH} && echo __RISH_OK__",
            timeout=8.0,
        )
        if "__RISH_OK__" not in out:
            self._close_unlocked()
            detail = out.strip() or "No output from rish"
            raise RuntimeError(
                f"Shizuku is not running ({detail}). Start Shizuku (or Wireless ADB) first."
            )

    def _close_unlocked(self) -> None:
        if self._proc is not None:
            try:
                if self._proc.stdin:
                    self._proc.stdin.close()
                self._proc.terminate()
                self._proc.wait(timeout=1.0)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None

    def _exec_unlocked(self, cmd: str, timeout: float = 15.0) -> Tuple[str, int]:
        assert self._proc is not None and self._proc.stdin is not None and self._proc.stdout is not None
        self._counter += 1
        marker = f"__AC_{self._counter}__"
        payload = f"{cmd}\necho {marker}:$?\n".encode("utf-8")
        self._proc.stdin.write(payload)
        self._proc.stdin.flush()

        buf = bytearray()
        line_buf = bytearray()
        marker_bytes = (marker + ":").encode("utf-8")
        fd = self._proc.stdout.fileno()
        deadline = time.monotonic() + timeout

        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self._close_unlocked()
                raise TimeoutError(f"Shizuku command timed out after {timeout}s: {cmd[:80]}")

            rlist, _, _ = select.select([fd], [], [], min(remaining, 0.2))
            if not rlist:
                if self._proc.poll() is not None:
                    break
                continue

            chunk = os.read(fd, 65536)
            if not chunk:
                break
            line_buf.extend(chunk)

            while b"\n" in line_buf:
                idx = line_buf.index(b"\n")
                line = bytes(line_buf[: idx + 1])
                del line_buf[: idx + 1]
                if line.startswith(marker_bytes):
                    try:
                        rc = int(line[len(marker_bytes) :].strip() or b"0")
                    except ValueError:
                        rc = 0
                    return buf.decode("utf-8", errors="replace"), rc
                buf.extend(line)

        if line_buf:
            buf.extend(line_buf)
        self._close_unlocked()
        return buf.decode("utf-8", errors="replace"), -1

    def run(self, cmd: str, timeout: float = 15.0) -> Tuple[str, int]:
        with self._lock:
            if self._proc is None or self._proc.poll() is not None:
                self._start()
            try:
                out, rc = self._exec_unlocked(cmd, timeout=timeout)
                if rc == -1 and self._proc is None:
                    self._start()
                    out, rc = self._exec_unlocked(cmd, timeout=timeout)
                return out, rc
            except BrokenPipeError:
                self._start()
                return self._exec_unlocked(cmd, timeout=timeout)

    def close(self) -> None:
        with self._lock:
            self._close_unlocked()


class UiDaemonClient:
    """Talks to persistent UiDaemon v3 on 127.0.0.1:18766 (~10-50ms native UI + reflexes)."""

    def __init__(self, rish: RishSession, port: int = UI_DAEMON_PORT) -> None:
        self.rish = rish
        self.port = port
        self._verified_v3 = False

    def _send(self, cmd: str, timeout: float = 5.0) -> Optional[Dict[str, Any]]:
        try:
            with socket.create_connection(("127.0.0.1", self.port), timeout=min(timeout, 2.0)) as sock:
                sock.settimeout(timeout)
                sock.sendall((cmd + "\n").encode("utf-8"))
                chunks = bytearray()
                while True:
                    b = sock.recv(65536)
                    if not b:
                        break
                    chunks.extend(b)
                    if b"\n" in b:
                        break
                line = chunks.decode("utf-8", errors="replace").strip()
                if not line:
                    return None
                return json.loads(line)
        except Exception:
            return None

    def ensure_running(self, force_restart: bool = False) -> bool:
        if not force_restart:
            resp = self._send("ping", timeout=0.4)
            if resp and resp.get("pong") and int(resp.get("version", 0)) >= UI_DAEMON_MIN_VERSION:
                self._verified_v3 = True
                return True
            if resp and resp.get("pong"):
                # Old daemon version running — ask it to quit cleanly
                self._send("quit", timeout=0.5)
                time.sleep(0.15)

        if not os.path.exists(LOCAL_DEX):
            return False

        local_sz = os.path.getsize(LOCAL_DEX)
        out, _ = self.rish.run(f"stat -c %s {REMOTE_DEX} 2>/dev/null || echo 0")
        if force_restart or out.strip() != str(local_sz):
            stage = "/sdcard/.ac_ui_daemon.dex"
            shutil.copyfile(LOCAL_DEX, stage)
            self.rish.run(f"rm -f {REMOTE_DEX} && cp {stage} {REMOTE_DEX} && chmod 444 {REMOTE_DEX} && rm -f {stage}")

        self.rish.run(
            f"pkill -f 'UiDaemon {self.port}' 2>/dev/null; "
            f"nohup sh -c 'ANDROID_DATA=/data/local/tmp CLASSPATH={REMOTE_DEX} "
            f"/system/bin/app_process /system/bin UiDaemon {self.port}' "
            f"</dev/null >/data/local/tmp/ui_daemon.log 2>&1 &"
        )

        deadline = time.monotonic() + 4.5
        while time.monotonic() < deadline:
            time.sleep(0.15)
            resp = self._send("ping", timeout=0.4)
            if resp and resp.get("pong") and int(resp.get("version", 0)) >= UI_DAEMON_MIN_VERSION:
                self._verified_v3 = True
                return True
        return False

    def _call(self, cmd: str, timeout: float = 5.0) -> Optional[Dict[str, Any]]:
        if not self._verified_v3:
            if not self.ensure_running():
                return None
        resp = self._send(cmd, timeout=timeout)
        if resp is not None:
            return resp
        self._verified_v3 = False
        if not self.ensure_running():
            return None
        return self._send(cmd, timeout=timeout)

    def dump(self) -> Optional[Dict[str, Any]]:
        resp = self._call("dump", timeout=3.5)
        return resp if (resp and resp.get("ok")) else None

    def tap(self, x: int, y: int) -> Optional[Dict[str, Any]]:
        return self._call(f"tap {int(x)} {int(y)}", timeout=2.0)

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 240) -> Optional[Dict[str, Any]]:
        return self._call(
            f"swipe {int(x1)} {int(y1)} {int(x2)} {int(y2)} {int(duration_ms)}",
            timeout=max(2.5, duration_ms / 1000.0 + 1.5),
        )

    def global_action(self, action: str) -> Optional[Dict[str, Any]]:
        return self._call(f"global {action.lower().strip()}", timeout=2.0)

    def wait_for(self, query: str, timeout_ms: int = 2500) -> Optional[Dict[str, Any]]:
        return self._call(
            f"wait {_b64(query)} {int(timeout_ms)}",
            timeout=max(3.0, timeout_ms / 1000.0 + 2.0),
        )

    def click(self, query: str, index: int = 0, timeout_ms: int = 2000) -> Optional[Dict[str, Any]]:
        return self._call(
            f"click {_b64(query)} {int(index)} {int(timeout_ms)}",
            timeout=max(3.0, timeout_ms / 1000.0 + 2.0),
        )

    def set_text(self, text: str, query: str = "", timeout_ms: int = 2000) -> Optional[Dict[str, Any]]:
        q_part = _b64(query) if query else "-"
        return self._call(
            f"set_text {q_part} {_b64(text)} {int(timeout_ms)}",
            timeout=max(3.0, timeout_ms / 1000.0 + 2.0),
        )

    def scroll_until(
        self, query: str, direction: str = "up", max_swipes: int = 4, w: int = 720, h: int = 1604, do_click: bool = False
    ) -> Optional[Dict[str, Any]]:
        return self._call(
            f"scroll_until {_b64(query)} {direction.lower().strip()} {int(max_swipes)} {int(w)} {int(h)} {1 if do_click else 0}",
            timeout=max(4.0, max_swipes * 1.2 + 2.5),
        )

    def back_until(self, query: str, max_backs: int = 3) -> Optional[Dict[str, Any]]:
        return self._call(
            f"back_until {_b64(query)} {int(max_backs)}",
            timeout=max(3.0, max_backs * 1.0 + 2.0),
        )


class AndroidController:
    def __init__(self) -> None:
        self.rish = RishSession()
        self.ui_daemon = UiDaemonClient(self.rish)
        self.screen_size: Optional[Tuple[int, int]] = None
        self.packages_cache: Optional[List[str]] = None
        self.packages_cache_ts: float = 0.0
        self.launcher_component_cache: Dict[str, str] = {}
        self.last_elements: List[Dict[str, Any]] = []
        self.aliases = self._load_json(APPS_JSON, lower_keys=True)
        self.profiles: Dict[str, Dict[str, List[int]]] = self._load_json(PROFILES_JSON, lower_keys=False)
        self.playbooks: Dict[str, Dict[str, Any]] = self._load_json(PLAYBOOKS_JSON, lower_keys=False)

    def _load_json(self, path: str, lower_keys: bool = False) -> Dict[str, Any]:
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
                return {k.lower(): v for k, v in data.items()} if lower_keys else data
        except Exception as e:
            log(f"Could not load {path}: {e}")
            return {}

    def save_target(self, package: str, name: str, x: int, y: int) -> None:
        self.profiles.setdefault(package, {})[name] = [int(x), int(y)]
        try:
            with open(PROFILES_JSON, "w", encoding="utf-8") as f:
                json.dump(self.profiles, f, indent=2, ensure_ascii=False)
        except Exception as e:
            log(f"Could not save profile: {e}")

    def save_playbook(self, name: str, description: str, params: List[str], steps: List[Dict[str, Any]]) -> None:
        self.playbooks[name] = {
            "description": description,
            "params": params,
            "steps": steps,
        }
        with open(PLAYBOOKS_JSON, "w", encoding="utf-8") as f:
            json.dump(self.playbooks, f, indent=2, ensure_ascii=False)

    def get_screen_size(self, force: bool = False) -> Tuple[int, int]:
        if self.screen_size and not force:
            return self.screen_size
        out, _ = self.rish.run("wm size")
        matches = re.findall(r"(\d+)x(\d+)", out)
        if matches:
            self.screen_size = (int(matches[-1][0]), int(matches[-1][1]))
            return self.screen_size
        return (720, 1604)

    def get_foreground_pkg(self) -> Tuple[str, str]:
        out, _ = self.rish.run("dumpsys window displays | grep -E 'mCurrentFocus|mFocusedApp' | head -n 2")
        raw = " | ".join(l.strip() for l in out.splitlines() if l.strip())
        m = re.search(r"u0\s+([a-zA-Z0-9._]+)/", raw)
        return (m.group(1) if m else ""), (raw or "unknown")

    def get_packages(self, force: bool = False) -> List[str]:
        now = time.time()
        if self.packages_cache is not None and not force and (now - self.packages_cache_ts) < 300:
            return self.packages_cache
        out, _ = self.rish.run("cmd package list packages")
        pkgs = sorted(
            line.split("package:", 1)[1].strip()
            for line in out.splitlines()
            if line.startswith("package:")
        )
        self.packages_cache = pkgs
        self.packages_cache_ts = now
        return pkgs

    def resolve_package(self, name_or_pkg: str) -> Tuple[Optional[str], List[str]]:
        q = name_or_pkg.strip()
        ql = q.lower()
        pkgs = self.get_packages()
        if q in pkgs:
            return q, [q]
        if ql in self.aliases and self.aliases[ql] in pkgs:
            return self.aliases[ql], [self.aliases[ql]]
        for alias, target in self.aliases.items():
            if (ql in alias or alias in ql) and target in pkgs:
                return target, [target]
        tokens = [t for t in re.split(r"[\s._-]+", ql) if t]
        matches = [p for p in pkgs if all(t in p.lower() for t in tokens)]
        if matches:
            matches.sort(key=lambda s: (len(s), s))
            return matches[0], matches[:10]
        return None, []

    # --- Fast UI Tree (UiDaemon ~40ms with uiautomator XML fallback) ---

    def dump_ui_elements(self) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        t0 = time.monotonic()
        daemon_res = self.ui_daemon.dump()
        if daemon_res and daemon_res.get("ok") and daemon_res.get("elements") is not None:
            elements: List[Dict[str, Any]] = []
            for raw in daemon_res["elements"]:
                elements.append(
                    {
                        "id": raw["id"],
                        "text": raw.get("t", ""),
                        "desc": raw.get("d", ""),
                        "resource_id": raw.get("r", ""),
                        "class": raw.get("c", ""),
                        "clickable": bool(raw.get("cl", False)),
                        "editable": bool(raw.get("ed", False)),
                        "scrollable": bool(raw.get("sc", False)),
                        "focused": bool(raw.get("fo", False)),
                        "bounds": raw["b"],
                        "center": raw["xy"],
                    }
                )
            self.last_elements = elements
            meta = {
                "source": "ui_daemon_v3",
                "pkg": daemon_res.get("pkg", ""),
                "ui_ms": int((time.monotonic() - t0) * 1000),
                "daemon_ms": daemon_res.get("ms", 0),
                "count": len(elements),
            }
            return elements, meta

        # Fallback: uiautomator dump --compressed (~3-4s)
        self.rish.run(
            f"uiautomator dump --compressed {UI_XML_PATH} >/dev/null 2>&1 && chmod 644 {UI_XML_PATH}",
            timeout=12.0,
        )
        elements = []
        if os.path.exists(UI_XML_PATH):
            try:
                root = ET.parse(UI_XML_PATH).getroot()
                bounds_re = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")
                seen = set()
                w, h = self.get_screen_size()
                for node in root.iter("node"):
                    text = (node.attrib.get("text") or "").strip()
                    desc = (node.attrib.get("content-desc") or "").strip()
                    res_id = (node.attrib.get("resource-id") or "").strip()
                    clickable = node.attrib.get("clickable") == "true"
                    editable = "EditText" in (node.attrib.get("class") or "")
                    scrollable = node.attrib.get("scrollable") == "true"
                    focused = node.attrib.get("focused") == "true"
                    cls = (node.attrib.get("class") or "").split(".")[-1]
                    m = bounds_re.match(node.attrib.get("bounds") or "")
                    if not m:
                        continue
                    x1, y1, x2, y2 = map(int, m.groups())
                    if x2 <= x1 or y2 <= y1 or not (clickable or editable or text or desc):
                        continue
                    if (x2 - x1) >= w - 10 and (y2 - y1) >= h - 100 and not text and not desc:
                        continue
                    cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
                    key = (cx // 10, cy // 10, text, desc)
                    if key in seen:
                        continue
                    seen.add(key)
                    short_id = res_id.split("/")[-1] if "/" in res_id else res_id
                    elements.append(
                        {
                            "id": len(elements) + 1,
                            "text": text[:100],
                            "desc": desc[:80],
                            "resource_id": short_id,
                            "class": cls,
                            "clickable": clickable,
                            "editable": editable,
                            "scrollable": scrollable,
                            "focused": focused,
                            "bounds": [x1, y1, x2, y2],
                            "center": [cx, cy],
                        }
                    )
            except Exception as e:
                log(f"XML parse error: {e}")

        self.last_elements = elements
        pkg, _ = self.get_foreground_pkg()
        return elements, {
            "source": "uiautomator_xml",
            "pkg": pkg,
            "ui_ms": int((time.monotonic() - t0) * 1000),
            "count": len(elements),
        }

    def format_ui_text(self, elements: List[Dict[str, Any]], meta: Dict[str, Any]) -> str:
        lines = [f"UI [{meta.get('pkg') or 'unknown'}] ({meta.get('source')}, {meta.get('ui_ms')}ms, {len(elements)} items):"]
        for el in elements[:90]:
            label = el["text"]
            if el["desc"] and el["desc"] != label:
                label = f"{label} / {el['desc']}" if label else el["desc"]
            if not label:
                label = el["resource_id"] or el["class"]
            tags = []
            if el.get("editable"):
                tags.append("edit")
            if el.get("focused"):
                tags.append("focus")
            if el.get("clickable"):
                tags.append("click")
            if el.get("scrollable"):
                tags.append("scroll")
            tag_str = (" " + ",".join(tags)) if tags else ""
            cx, cy = el["center"]
            lines.append(f"[{el['id']}] \"{label}\" ({cx},{cy}){tag_str}")
        return "\n".join(lines)

    # --- Fast Visual Capture (~0.3s raw screencap + 7.5ms PIL) ---

    def _read_raw_frame(self) -> Tuple[Image.Image, int, int]:
        _, rc = self.rish.run(f"screencap {RAW_CAP_PATH}", timeout=8.0)
        if rc != 0 or not os.path.exists(RAW_CAP_PATH):
            self.rish.run(f"screencap {RAW_CAP_PATH} && chmod 666 {RAW_CAP_PATH}", timeout=8.0)
        with open(RAW_CAP_PATH, "rb") as f:
            data = f.read()
        if len(data) < 16:
            raise RuntimeError("Invalid raw screencap data")
        w, h, _ = struct.unpack_from("<III", data, 0)
        expected = w * h * 4
        header_len = 16 if len(data) == expected + 16 else (12 if len(data) == expected + 12 else len(data) - expected)
        if header_len < 12 or header_len > 64:
            raise RuntimeError(f"Unexpected screencap size {len(data)} for {w}x{h}")
        self.screen_size = (w, h)
        return Image.frombuffer("RGBA", (w, h), memoryview(data)[header_len:], "raw", "RGBA", 0, 1), w, h

    def _thumb_stats(self, img_rgba: Image.Image) -> Tuple[Image.Image, bool]:
        thumb = img_rgba.resize((48, 96), Image.Resampling.NEAREST).convert("RGB")
        mid = thumb.crop((0, 7, 48, 89))
        avg_std = sum(ImageStat.Stat(mid).stddev) / 3.0
        return mid, (avg_std < 11.0)

    def wait_and_capture_raw(
        self, min_wait_ms: int = 250, max_wait_ms: int = 2800, settle: bool = True
    ) -> Tuple[Image.Image, int, int, int, bool]:
        t_start = time.monotonic()
        if min_wait_ms > 0:
            time.sleep(min_wait_ms / 1000.0)
        img_rgba, w, h = self._read_raw_frame()
        if not settle or max_wait_ms <= min_wait_ms:
            return img_rgba, w, h, int((time.monotonic() - t_start) * 1000), True

        prev_thumb, is_blank = self._thumb_stats(img_rgba)
        deadline = t_start + (max_wait_ms / 1000.0)
        settled = False
        while time.monotonic() < deadline:
            time.sleep(0.18)
            img_rgba, w, h = self._read_raw_frame()
            cur_thumb, is_blank = self._thumb_stats(img_rgba)
            if not is_blank:
                b1, b2 = prev_thumb.tobytes(), cur_thumb.tobytes()
                diff = sum(abs(b1[i] - b2[i]) for i in range(0, len(b1), 9)) / (len(b1) // 9)
                if diff < 4.5:
                    settled = True
                    break
            prev_thumb = cur_thumb
        return img_rgba, w, h, int((time.monotonic() - t_start) * 1000), settled

    def encode_frame(
        self, img_rgba: Image.Image, w: int, h: int, width: int = 360, quality: int = 62, overlay: str = "grid"
    ) -> Tuple[str, Dict[str, Any]]:
        t0 = time.monotonic()
        width = max(240, min(w, int(width)))
        scale = width / float(w)
        out_h = max(1, int(round(h * scale)))
        img_small = img_rgba.resize((width, out_h), Image.Resampling.NEAREST).convert("RGB")
        meta: Dict[str, Any] = {"device_size": [w, h], "image_size": [width, out_h], "overlay": overlay}

        if overlay == "grid":
            self._draw_grid(img_small, w, h, scale)
        elif overlay == "ui":
            elements, ui_meta = self.dump_ui_elements()
            self._draw_ui_boxes(img_small, elements, scale)
            meta["ui_source"] = ui_meta["source"]
            meta["elements"] = [
                {"id": el["id"], "label": el["text"] or el["desc"] or el["resource_id"] or el["class"], "center": el["center"], "clickable": el["clickable"]}
                for el in elements[:80]
            ]

        buf = io.BytesIO()
        img_small.save(buf, format="JPEG", quality=max(30, min(90, int(quality))))
        jpeg_bytes = buf.getvalue()
        meta["encode_ms"] = int((time.monotonic() - t0) * 1000)
        meta["jpeg_kb"] = round(len(jpeg_bytes) / 1024.0, 1)
        return base64.b64encode(jpeg_bytes).decode("ascii"), meta

    def _draw_grid(self, img: Image.Image, dev_w: int, dev_h: int, scale: float) -> None:
        draw = ImageDraw.Draw(img, "RGBA")
        font = ImageFont.load_default()
        for x in range(100, dev_w, 100):
            sx = int(round(x * scale))
            draw.line([(sx, 0), (sx, img.height)], fill=(0, 255, 255, 75), width=1)
            draw.rectangle([(sx - 12, 2), (sx + 16, 14)], fill=(0, 0, 0, 175))
            draw.text((sx - 10, 3), str(x), fill=(0, 255, 255, 255), font=font)
        for y in range(100, dev_h, 100):
            sy = int(round(y * scale))
            draw.line([(0, sy), (img.width, sy)], fill=(0, 255, 255, 75), width=1)
            draw.rectangle([(2, sy - 6), (34, sy + 6)], fill=(0, 0, 0, 175))
            draw.text((4, sy - 5), str(y), fill=(0, 255, 255, 255), font=font)

    def _draw_ui_boxes(self, img: Image.Image, elements: List[Dict[str, Any]], scale: float) -> None:
        draw = ImageDraw.Draw(img, "RGBA")
        font = ImageFont.load_default()
        for el in elements[:80]:
            x1, y1, x2, y2 = el["bounds"]
            sx1, sy1, sx2, sy2 = int(round(x1 * scale)), int(round(y1 * scale)), int(round(x2 * scale)), int(round(y2 * scale))
            color = (255, 60, 60, 220) if el["clickable"] else (255, 200, 0, 160)
            draw.rectangle([(sx1, sy1), (sx2, sy2)], outline=color, width=1)
            tag = str(el["id"])
            draw.rectangle([(sx1, sy1), (sx1 + 8 + 6 * len(tag), sy1 + 12)], fill=(200, 0, 0, 210))
            draw.text((sx1 + 3, sy1 + 1), tag, fill=(255, 255, 255, 255), font=font)

    # --- Ultra-Fast Native Actions (UiDaemon v3 ~10-20ms, cmd fallback) ---

    def resolve_target_coords(self, target: str) -> Tuple[int, int]:
        pkg, _ = self.get_foreground_pkg()
        if pkg in self.profiles and target in self.profiles[pkg]:
            c = self.profiles[pkg][target]
            return int(c[0]), int(c[1])
        for p_targets in self.profiles.values():
            if target in p_targets:
                c = p_targets[target]
                return int(c[0]), int(c[1])
        raise ValueError(f"Unknown saved target '{target}' for foreground '{pkg}'")

    def tap(self, x: int, y: int) -> str:
        resp = self.ui_daemon.tap(int(x), int(y))
        if resp and resp.get("ok"):
            return "daemon_inject_tap"
        self.rish.run(f"cmd input tap {int(x)} {int(y)}")
        return "cmd_input_tap"

    def long_press(self, x: int, y: int, duration_ms: int = 800) -> None:
        ix, iy = int(x), int(y)
        resp = self.ui_daemon.swipe(ix, iy, ix, iy, int(duration_ms))
        if not (resp and resp.get("ok")):
            self.rish.run(f"cmd input swipe {ix} {iy} {ix} {iy} {int(duration_ms)}")

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 240) -> str:
        resp = self.ui_daemon.swipe(int(x1), int(y1), int(x2), int(y2), int(duration_ms))
        if resp and resp.get("ok"):
            return "daemon_inject_swipe"
        self.rish.run(f"cmd input swipe {int(x1)} {int(y1)} {int(x2)} {int(y2)} {int(duration_ms)}")
        return "cmd_input_swipe"

    def swipe_direction(self, direction: str, duration_ms: int = 240) -> str:
        w, h = self.get_screen_size()
        cx, cy = w // 2, h // 2
        d = direction.lower().strip()
        if d == "up":
            return self.swipe(cx, int(h * 0.78), cx, int(h * 0.22), duration_ms)
        elif d == "down":
            return self.swipe(cx, int(h * 0.25), cx, int(h * 0.78), duration_ms)
        elif d == "left":
            return self.swipe(int(w * 0.85), cy, int(w * 0.15), cy, duration_ms)
        elif d == "right":
            return self.swipe(int(w * 0.15), cy, int(w * 0.85), cy, duration_ms)
        else:
            raise ValueError(f"Unknown swipe direction: {direction}")

    def press_key(self, key: Any) -> str:
        if isinstance(key, str) and key.lower().strip() in GLOBAL_ACTION_KEYS:
            k = key.lower().strip()
            resp = self.ui_daemon.global_action(k)
            if resp and resp.get("ok"):
                return f"daemon_global_{k}"
        if isinstance(key, int) or (isinstance(key, str) and key.isdigit()):
            code = int(key)
        else:
            k = str(key).lower().strip()
            if k not in KEYCODES:
                raise ValueError(f"Unknown key '{key}'. Supported: {', '.join(sorted(KEYCODES.keys()))}")
            code = KEYCODES[k]
        self.rish.run(f"cmd input keyevent {code}")
        return f"cmd_keyevent_{code}"

    def click_text(self, query: str, index: int = 0, timeout_ms: int = 2000) -> Dict[str, Any]:
        resp = self.ui_daemon.click(query, index=index, timeout_ms=timeout_ms)
        if resp and resp.get("ok"):
            return resp
        # Fallback to Python dump + normalized match if daemon unavailable
        if resp is None:
            nq = _norm_kz(query)
            elements, _ = self.dump_ui_elements()
            matches = [
                e for e in elements
                if nq in _norm_kz(e["text"]) or nq in _norm_kz(e["desc"]) or nq in _norm_kz(e["resource_id"])
            ]
            if matches and index < len(matches):
                t = matches[index]
                self.tap(t["center"][0], t["center"][1])
                return {"ok": True, "method": "fallback_tap", "matched": t["text"] or t["desc"], "xy": t["center"]}
        err = (resp or {}).get("error", "not_found")
        raise ValueError(f"Element '{query}' not found ({err}, waited {timeout_ms}ms)")

    def _is_fast_ascii(self, text: str) -> bool:
        return ("\n" not in text and "\r" not in text) and all(32 <= ord(c) <= 126 for c in text)

    def _escape_input_text(self, text: str) -> str:
        escaped = text.replace("%", "%%").replace(" ", "%s")
        for ch in ['"', "'", "`", "$", "\\", "&", "|", ";", "(", ")", "<", ">", "*", "?", "~", "#", "[", "]", "{", "}"]:
            escaped = escaped.replace(ch, "\\" + ch)
        return escaped

    def type_text(
        self,
        text: str,
        query: str = "",
        mode: str = "auto",
        clear_first: bool = False,
        press_enter: bool = False,
        timeout_ms: int = 2000,
    ) -> str:
        # 1. Fast path: UiDaemon v3 native ACTION_SET_TEXT (~10ms, keyboard-less, 100% Unicode/Kazakh/Emoji!)
        if mode in ("auto", "set_text"):
            resp = self.ui_daemon.set_text(text, query=query, timeout_ms=timeout_ms)
            if resp and resp.get("ok"):
                if press_enter:
                    self.rish.run("cmd input keyevent 66")
                return "daemon_action_set_text" + ("_verified" if resp.get("verified") else "")
            # If a target input query was specified and we got its coordinates (e.g., WebView where ACTION_SET_TEXT returned false), tap it first before fallback!
            if resp and resp.get("xy"):
                self.tap(resp["xy"][0], resp["xy"][1])
                time.sleep(0.18)
            elif query:
                # Could not find target input at all
                if mode == "set_text":
                    raise ValueError(f"Input '{query}' not found for set_text (waited {timeout_ms}ms)")
                # Try clicking query as fallback before typing
                try:
                    self.click_text(query, timeout_ms=min(timeout_ms, 800))
                    time.sleep(0.18)
                except Exception:
                    raise ValueError(f"Input '{query}' not found (waited {timeout_ms}ms)")

        # 2. Fallback path: cmd input text (ASCII) or clipboard paste (Unicode)
        cmds: List[str] = []
        if clear_first:
            cmds.append("cmd input keycombination 113 29 2>/dev/null; cmd input keyevent 67")

        tricky = any(c in text for c in ['"', "'", "`", "$", "\\", "&", "|", ";", "(", ")", "<", ">", "%"])
        use_paste = (mode == "paste") or (mode == "auto" and ((not self._is_fast_ascii(text)) or tricky or len(text) > 140))

        method_used = "cmd_input_text"
        if use_paste:
            method_used = "clipboard_paste"
            if cmds:
                self.rish.run("; ".join(cmds))
                cmds.clear()
            last_err: Optional[Exception] = None
            for attempt in range(2):
                try:
                    subprocess.run(["termux-clipboard-set"], input=text.encode("utf-8"), timeout=2.5, check=True)
                    cmds.append("cmd input keyevent 279")
                    last_err = None
                    break
                except Exception as e:
                    last_err = e
                    time.sleep(0.15)
            if last_err is not None:
                if self._is_fast_ascii(text):
                    method_used = f"cmd_input_fallback ({last_err})"
                    for i in range(0, len(text), 100):
                        cmds.append(f"cmd input text {self._escape_input_text(text[i:i+100])}")
                else:
                    raise RuntimeError(f"Text input failed (ACTION_SET_TEXT + clipboard): {last_err}")
        else:
            for i in range(0, len(text), 100):
                cmds.append(f"cmd input text {self._escape_input_text(text[i:i+100])}")

        if press_enter:
            cmds.append("cmd input keyevent 66")
        if cmds:
            self.rish.run("; ".join(cmds))
        return method_used

    def open_app(self, app: str) -> Tuple[str, str]:
        pkg, _ = self.resolve_package(app)
        if not pkg:
            raise ValueError(f"App '{app}' not found. Call list_apps to search installed packages.")
        comp = self.launcher_component_cache.get(pkg)
        if not comp:
            out, rc = self.rish.run(
                f"cmd package resolve-activity --brief -c android.intent.category.LAUNCHER {shlex.quote(pkg)} | tail -n 1"
            )
            candidate = out.strip()
            if rc == 0 and "/" in candidate and not candidate.startswith("No "):
                comp = candidate
                self.launcher_component_cache[pkg] = comp
        if comp:
            out, _ = self.rish.run(
                f"cmd activity start -W -a android.intent.action.MAIN -c android.intent.category.LAUNCHER -n {shlex.quote(comp)} 2>&1"
            )
            return pkg, out.strip()
        out, _ = self.rish.run(f"monkey -p {shlex.quote(pkg)} -c android.intent.category.LAUNCHER 1 2>&1")
        return pkg, out.strip()

    def open_url(self, url: str, package: Optional[str] = None) -> str:
        pkg_arg = f" -p {shlex.quote(package)}" if package else ""
        out, _ = self.rish.run(
            f"cmd activity start -W -a android.intent.action.VIEW -d {shlex.quote(url)}{pkg_arg} 2>&1"
        )
        return out.strip()

    def web_search(self, query: str, engine: str = "google") -> Tuple[str, str]:
        enc = urllib.parse.quote_plus(query.strip())
        eng = engine.lower().strip()
        url = f"https://www.youtube.com/results?search_query={enc}" if eng == "youtube" else f"https://www.google.com/search?q={enc}"
        pkg = None if eng == "youtube" else "com.android.chrome"
        return url, self.open_url(url, pkg)

    def _substitute_params(self, obj: Any, params: Dict[str, Any]) -> Any:
        if isinstance(obj, str):
            out = obj
            for k, v in params.items():
                out = out.replace("{" + str(k) + "}", str(v))
            return out
        if isinstance(obj, list):
            return [self._substitute_params(x, params) for x in obj]
        if isinstance(obj, dict):
            return {k: self._substitute_params(v, params) for k, v in obj.items()}
        return obj

    def run_steps(self, steps: List[Dict[str, Any]], depth: int = 0) -> List[Dict[str, Any]]:
        if depth > 3:
            raise ValueError("Playbook recursion depth exceeded")
        executed: List[Dict[str, Any]] = []
        w, h = self.get_screen_size()

        for i, st in enumerate(steps):
            act = str(st.get("action", "")).lower().strip()
            optional = bool(st.get("optional", False))
            t0 = time.monotonic()
            detail: Dict[str, Any] = {"step": i, "action": act}

            try:
                if act == "playbook":
                    pb_name = str(st["name"])
                    if pb_name not in self.playbooks:
                        raise ValueError(f"Unknown playbook '{pb_name}'")
                    pb_steps = self._substitute_params(self.playbooks[pb_name]["steps"], st.get("params") or {})
                    sub = self.run_steps(pb_steps, depth=depth + 1)
                    detail["playbook"] = pb_name
                    detail["sub_steps"] = len(sub)
                elif act == "ensure_app":
                    target_pkg, _ = self.resolve_package(str(st["app"]))
                    fg_pkg, _ = self.get_foreground_pkg()
                    if target_pkg and fg_pkg == target_pkg:
                        detail["pkg"] = target_pkg
                        detail["already_open"] = True
                    else:
                        pkg, _ = self.open_app(str(st["app"]))
                        detail["pkg"] = pkg
                        detail["already_open"] = False
                        wait_ms = int(st.get("wait_ms", 350))
                        if wait_ms > 0:
                            time.sleep(wait_ms / 1000.0)
                elif act == "open_app":
                    pkg, _ = self.open_app(str(st["app"]))
                    detail["pkg"] = pkg
                    wait_ms = int(st.get("wait_ms", 250))
                    if wait_ms > 0:
                        time.sleep(wait_ms / 1000.0)
                elif act == "open_url":
                    self.open_url(str(st["url"]), st.get("package"))
                    wait_ms = int(st.get("wait_ms", 450))
                    if wait_ms > 0:
                        time.sleep(wait_ms / 1000.0)
                elif act == "web_search":
                    url, _ = self.web_search(str(st["query"]), str(st.get("engine", "google")))
                    detail["url"] = url
                    wait_ms = int(st.get("wait_ms", 650))
                    if wait_ms > 0:
                        time.sleep(wait_ms / 1000.0)
                elif act in ("click", "tap_text"):
                    res = self.click_text(
                        str(st["query"]),
                        index=int(st.get("index", 0)),
                        timeout_ms=int(st.get("timeout_ms", 2000)),
                    )
                    detail["method"] = res.get("method")
                    detail["matched"] = res.get("matched")
                elif act == "if_exists_click":
                    resp = self.ui_daemon.click(
                        str(st["query"]),
                        index=int(st.get("index", 0)),
                        timeout_ms=int(st.get("timeout_ms", 350)),
                    )
                    detail["clicked"] = bool(resp and resp.get("ok"))
                elif act == "set_text":
                    method = self.type_text(
                        text=str(st["text"]),
                        query=str(st.get("query", "")),
                        mode=str(st.get("mode", "auto")),
                        clear_first=bool(st.get("clear_first", False)),
                        press_enter=bool(st.get("press_enter", False)),
                        timeout_ms=int(st.get("timeout_ms", 2500)),
                    )
                    detail["method"] = method
                elif act == "type_text":
                    method = self.type_text(
                        text=str(st["text"]),
                        query=str(st.get("query", "")),
                        mode=str(st.get("mode", "auto")),
                        clear_first=bool(st.get("clear_first", False)),
                        press_enter=bool(st.get("press_enter", False)),
                        timeout_ms=int(st.get("timeout_ms", 2000)),
                    )
                    detail["method"] = method
                elif act == "wait_for":
                    resp = self.ui_daemon.wait_for(str(st["query"]), timeout_ms=int(st.get("timeout_ms", 2500)))
                    if not (resp and resp.get("ok")):
                        raise ValueError(f"wait_for '{st['query']}' timed out")
                    detail["matched"] = resp.get("matched")
                elif act == "scroll_until":
                    resp = self.ui_daemon.scroll_until(
                        str(st["query"]),
                        direction=str(st.get("direction", "up")),
                        max_swipes=int(st.get("max_swipes", 4)),
                        w=w, h=h,
                        do_click=bool(st.get("click", False)),
                    )
                    if not (resp and resp.get("ok")):
                        raise ValueError(f"scroll_until '{st['query']}' not found after {st.get('max_swipes', 4)} swipes")
                    detail["swipes"] = resp.get("swipes", 0)
                    detail["method"] = resp.get("method")
                    detail["matched"] = resp.get("matched")
                elif act == "back_until":
                    resp = self.ui_daemon.back_until(str(st["query"]), max_backs=int(st.get("max_backs", 3)))
                    if not (resp and resp.get("ok")):
                        raise ValueError(f"back_until '{st['query']}' not found after {st.get('max_backs', 3)} backs")
                    detail["backs"] = resp.get("backs", 0)
                elif act == "tap":
                    tx, ty = self.resolve_target_coords(str(st["target"])) if st.get("target") else (int(st["x"]), int(st["y"]))
                    detail["method"] = self.tap(tx, ty)
                elif act == "long_press":
                    self.long_press(int(st["x"]), int(st["y"]), int(st.get("duration_ms", 800)))
                elif act == "swipe":
                    dur = int(st.get("duration_ms", 240))
                    if st.get("direction"):
                        detail["method"] = self.swipe_direction(str(st["direction"]), dur)
                    else:
                        detail["method"] = self.swipe(int(st["x1"]), int(st["y1"]), int(st["x2"]), int(st["y2"]), dur)
                elif act == "key":
                    detail["method"] = self.press_key(st["key"])
                elif act == "wait":
                    time.sleep(int(st.get("ms", 300)) / 1000.0)
                else:
                    raise ValueError(f"Unknown action '{act}'")

                detail["ms"] = int((time.monotonic() - t0) * 1000)
                executed.append(detail)
                if act not in ("open_app", "ensure_app", "open_url", "web_search", "wait"):
                    step_wait = int(st.get("wait_ms", 0))
                    if step_wait > 0:
                        time.sleep(step_wait / 1000.0)

            except Exception as step_err:
                if optional:
                    detail["skipped"] = str(step_err)
                    detail["ms"] = int((time.monotonic() - t0) * 1000)
                    executed.append(detail)
                    continue
                step_err_wrapped = RuntimeError(f"Step {i} ({act}) failed: {step_err}")
                setattr(step_err_wrapped, "executed", executed)
                setattr(step_err_wrapped, "failed_step", i)
                raise step_err_wrapped

        return executed


# ---------------------------------------------------------------------------
# MCP Tool Definitions
# ---------------------------------------------------------------------------

VIEW_PROP = {
    "type": "string",
    "enum": ["ui_text", "grid", "none", "both", "off"],
    "default": "ui_text",
    "description": "ui_text (FASTEST ~40ms, zero image / zero read_file turn!), grid (JPEG + 100px grid), none (clean JPEG), both (ui_text + grid JPEG), off (no screen feedback — fastest for final actions).",
}

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "device_info",
        "description": "Check Shizuku + UiDaemon v3 health, screen resolution, foreground app, saved targets, and available playbooks.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_ui",
        "description": "ULTRA-FAST (~40ms) text-only UI tree reader (ZERO screenshot / ZERO read_file turn!). Returns every visible text, button, input box, and (x, y) center.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "screenshot",
        "description": "Fast (~0.3s) Android JPEG screenshot. Use only when visual inspection (images/video/layout) is needed; otherwise prefer get_ui or view='ui_text'.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "overlay": {"type": "string", "enum": ["grid", "none", "ui"], "default": "grid"},
                "width": {"type": "integer", "default": 360},
                "quality": {"type": "integer", "default": 62},
            },
        },
    },
    {
        "name": "run_playbook",
        "description": "1-CALL reusable muscle-memory workflow from playbooks.json (e.g. 'whatsapp_send' with {contact, text}, 'telegram_send', 'youtube_search'). Executes in ~0.5-1s on-device via UiDaemon v3; on unexpected screen, auto-returns live ui_text for 1-step recovery.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Playbook name (omit to list all available playbooks)."},
                "params": {"type": "object", "description": "Parameters dict matching playbook placeholders."},
                "view": {
                    "type": "string",
                    "enum": ["off", "ui_text", "grid", "none"],
                    "default": "off",
                    "description": "Defaults to 'off' for maximum speed; set 'ui_text' to inspect final screen.",
                },
            },
        },
    },
    {
        "name": "save_playbook",
        "description": "Save a reusable parameterized UI workflow into playbooks.json so future requests run in 1 single turn.",
        "inputSchema": {
            "type": "object",
            "required": ["name", "description", "steps"],
            "properties": {
                "name": {"type": "string"},
                "description": {"type": "string"},
                "params": {"type": "array", "items": {"type": "string"}, "default": []},
                "steps": {"type": "array", "items": {"type": "object"}},
            },
        },
    },
    {
        "name": "open_url",
        "description": "1-STEP URL / deep-link open via Android VIEW Intent (0 taps!).",
        "inputSchema": {
            "type": "object",
            "required": ["url"],
            "properties": {
                "url": {"type": "string"},
                "package": {"type": "string"},
                "view": VIEW_PROP,
                "max_wait_ms": {"type": "integer", "default": 2400},
            },
        },
    },
    {
        "name": "web_search",
        "description": "1-STEP Google or YouTube search via Android Intent (0 taps!).",
        "inputSchema": {
            "type": "object",
            "required": ["query"],
            "properties": {
                "query": {"type": "string"},
                "engine": {"type": "string", "enum": ["google", "youtube"], "default": "google"},
                "view": VIEW_PROP,
                "max_wait_ms": {"type": "integer", "default": 2600},
            },
        },
    },
    {
        "name": "open_app",
        "description": "Fast (~50ms) app launch by name/alias ('WhatsApp', 'Google Flow', 'YouTube Studio', 'Chrome') returning live text UI (default).",
        "inputSchema": {
            "type": "object",
            "required": ["app"],
            "properties": {
                "app": {"type": "string"},
                "view": VIEW_PROP,
                "max_wait_ms": {"type": "integer", "default": 2200},
            },
        },
    },
    {
        "name": "tap",
        "description": "Direct ~15ms tap at (x, y) OR saved `target` name via UiDaemon v3.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "x": {"type": "integer"},
                "y": {"type": "integer"},
                "target": {"type": "string"},
                "save_as": {"type": "string"},
                "long_press_ms": {"type": "integer", "default": 0},
                "wait_ms": {"type": "integer", "default": 250},
                "view": VIEW_PROP,
                "settle": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "tap_element",
        "description": "Tap a numbered UI element ID from the last get_ui / view='ui_text' response.",
        "inputSchema": {
            "type": "object",
            "required": ["id"],
            "properties": {
                "id": {"type": "integer"},
                "wait_ms": {"type": "integer", "default": 250},
                "view": VIEW_PROP,
            },
        },
    },
    {
        "name": "tap_text",
        "description": "ULTRA-FAST (~15ms via UiDaemon v3!) Auto-retrying Kazakh/Cyrillic-tolerant text/desc/resId click using native ACTION_CLICK + parent container lookup.",
        "inputSchema": {
            "type": "object",
            "required": ["query"],
            "properties": {
                "query": {"type": "string"},
                "index": {"type": "integer", "default": 0},
                "timeout_ms": {"type": "integer", "default": 2000},
                "wait_ms": {"type": "integer", "default": 250},
                "view": VIEW_PROP,
            },
        },
    },
    {
        "name": "swipe",
        "description": "Direct ~15ms swipe by direction ('up', 'down', 'left', 'right') or coordinates via UiDaemon v3.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
                "x1": {"type": "integer"}, "y1": {"type": "integer"},
                "x2": {"type": "integer"}, "y2": {"type": "integer"},
                "duration_ms": {"type": "integer", "default": 240},
                "wait_ms": {"type": "integer", "default": 250},
                "view": VIEW_PROP,
            },
        },
    },
    {
        "name": "type_text",
        "description": "ULTRA-FAST (~15ms via UiDaemon v3 ACTION_SET_TEXT!) Sets text directly into focused or queried input field (100% Kazakh/Russian/Emoji, zero keyboard lag, auto-fallback for WebViews).",
        "inputSchema": {
            "type": "object",
            "required": ["text"],
            "properties": {
                "text": {"type": "string"},
                "query": {"type": "string", "default": "", "description": "Optional input hint/label/resId to target directly (e.g. 'Сообщение')."},
                "mode": {"type": "string", "enum": ["auto", "set_text", "input", "paste"], "default": "auto"},
                "clear_first": {"type": "boolean", "default": False},
                "press_enter": {"type": "boolean", "default": False},
                "timeout_ms": {"type": "integer", "default": 2000},
                "wait_ms": {"type": "integer", "default": 200},
                "view": VIEW_PROP,
            },
        },
    },
    {
        "name": "key",
        "description": "Press Android key ('home', 'back', 'recents', 'notifications', 'enter', 'delete', etc.) — uses ~5ms UiDaemon global action when supported.",
        "inputSchema": {
            "type": "object",
            "required": ["key"],
            "properties": {
                "key": {"description": "Key name or integer keycode."},
                "wait_ms": {"type": "integer", "default": 250},
                "view": VIEW_PROP,
            },
        },
    },
    {
        "name": "batch",
        "description": "Autonomous 1-turn reflex flow! Supports: open_app, open_url, web_search, click/tap_text (auto-retry + Kazakh fuzzy), set_text (keyboard-less ACTION_SET_TEXT), if_exists_click, wait_for, scroll_until, back_until, tap, long_press, swipe, type_text, key, wait, playbook. On failure, auto-returns live ui_text of current screen.",
        "inputSchema": {
            "type": "object",
            "required": ["steps"],
            "properties": {
                "steps": {"type": "array", "items": {"type": "object"}},
                "wait_ms": {"type": "integer", "default": 200},
                "max_wait_ms": {"type": "integer", "default": 2000},
                "view": VIEW_PROP,
                "settle": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "list_apps",
        "description": "List installed Android packages (filtered by query) and aliases.",
        "inputSchema": {"type": "object", "properties": {"query": {"type": "string", "default": ""}}},
    },
    {
        "name": "shell",
        "description": "Run a shell command in the warm persistent Shizuku session (~50ms latency).",
        "inputSchema": {
            "type": "object",
            "required": ["command"],
            "properties": {"command": {"type": "string"}, "timeout_sec": {"type": "number", "default": 15}},
        },
    },
]


def make_content(text_obj: Any, b64_jpeg: Optional[str] = None, extra_text: str = "") -> List[Dict[str, Any]]:
    text_str = text_obj if isinstance(text_obj, str) else json.dumps(text_obj, ensure_ascii=False)
    if extra_text:
        text_str = text_str + "\n\n" + extra_text
    items: List[Dict[str, Any]] = [{"type": "text", "text": text_str}]
    if b64_jpeg:
        items.append({"type": "image", "data": b64_jpeg, "mimeType": "image/jpeg"})
    return items


def resolve_view_mode(args: Dict[str, Any], default_view: str = "ui_text") -> str:
    if "view" in args and args["view"]:
        return str(args["view"])
    if args.get("with_screenshot") is False:
        return "off"
    if args.get("with_screenshot") is True or "overlay" in args:
        ov = str(args.get("overlay", "grid"))
        return "none" if ov == "none" else "grid"
    return default_view


def handle_tool_call(ctrl: AndroidController, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    def finish(info: Dict[str, Any], min_wait: int = 200, max_wait: int = 1800, settle: bool = True, default_view: str = "ui_text") -> Dict[str, Any]:
        view = resolve_view_mode(args, default_view=default_view)
        if view == "off":
            return {"content": make_content(info), "isError": False}

        if view == "ui_text":
            if min_wait > 0:
                time.sleep(min_wait / 1000.0)
            elements, ui_meta = ctrl.dump_ui_elements()
            if len(elements) <= 2 and max_wait > min_wait:
                time.sleep(min(0.8, (max_wait - min_wait) / 1000.0))
                elements, ui_meta = ctrl.dump_ui_elements()
            pkg = ui_meta.get("pkg") or ""
            if pkg:
                info["foreground_pkg"] = pkg
                if pkg in ctrl.profiles:
                    info["known_targets"] = ctrl.profiles[pkg]
            info["ui_meta"] = ui_meta
            return {"content": make_content(info, extra_text=ctrl.format_ui_text(elements, ui_meta)), "isError": False}

        pkg, _ = ctrl.get_foreground_pkg()
        if pkg:
            info["foreground_pkg"] = pkg
            if pkg in ctrl.profiles:
                info["known_targets"] = ctrl.profiles[pkg]

        t0 = time.monotonic()
        img_rgba, w, h, waited_ms, settled = ctrl.wait_and_capture_raw(
            min_wait_ms=min_wait, max_wait_ms=max_wait, settle=settle
        )
        ov = "none" if view == "none" else str(args.get("overlay", "grid"))
        b64, meta = ctrl.encode_frame(
            img_rgba, w, h, width=int(args.get("width", 360)), quality=int(args.get("quality", 62)), overlay=ov
        )
        meta["waited_ms"] = waited_ms
        meta["settled"] = settled
        meta["total_ms"] = int((time.monotonic() - t0) * 1000)
        info["screen"] = meta

        extra_text = ""
        if view == "both":
            elements, ui_meta = ctrl.dump_ui_elements()
            info["ui_meta"] = ui_meta
            extra_text = ctrl.format_ui_text(elements, ui_meta)
        return {"content": make_content(info, b64, extra_text=extra_text), "isError": False}

    def fail_with_ui(err: Exception, extra_info: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"ok": False, "error": str(err)}
        if extra_info:
            payload.update(extra_info)
        try:
            elements, ui_meta = ctrl.dump_ui_elements()
            payload["ui_meta"] = ui_meta
            return {"content": make_content(payload, extra_text=ctrl.format_ui_text(elements, ui_meta)), "isError": True}
        except Exception:
            return {"content": make_content(payload), "isError": True}

    try:
        if name == "device_info":
            w, h = ctrl.get_screen_size(force=True)
            pkg, fg = ctrl.get_foreground_pkg()
            out, rc = ctrl.rish.run("id")
            daemon_ok = ctrl.ui_daemon.ensure_running()
            return {
                "content": make_content(
                    {
                        "connected": rc == 0,
                        "server_version": SERVER_VERSION,
                        "ui_daemon_v3_ready": daemon_ok,
                        "screen_size": [w, h],
                        "foreground_pkg": pkg,
                        "foreground": fg,
                        "known_targets": ctrl.profiles.get(pkg, {}),
                        "playbooks": {k: v.get("params", []) for k, v in ctrl.playbooks.items()},
                        "identity": out.strip(),
                    }
                ),
                "isError": False,
            }

        elif name == "get_ui":
            elements, ui_meta = ctrl.dump_ui_elements()
            pkg = ui_meta.get("pkg") or ctrl.get_foreground_pkg()[0]
            info: Dict[str, Any] = {"ok": True, "ui_meta": ui_meta}
            if pkg in ctrl.profiles:
                info["known_targets"] = ctrl.profiles[pkg]
            return {"content": make_content(info, extra_text=ctrl.format_ui_text(elements, ui_meta)), "isError": False}

        elif name == "screenshot":
            t0 = time.monotonic()
            img_rgba, w, h = ctrl._read_raw_frame()
            b64, meta = ctrl.encode_frame(
                img_rgba, w, h,
                width=int(args.get("width", 360)),
                quality=int(args.get("quality", 62)),
                overlay=str(args.get("overlay", "grid")),
            )
            pkg, _ = ctrl.get_foreground_pkg()
            meta["foreground_pkg"] = pkg
            if pkg in ctrl.profiles:
                meta["known_targets"] = ctrl.profiles[pkg]
            meta["total_ms"] = int((time.monotonic() - t0) * 1000)
            return {"content": make_content(meta, b64), "isError": False}

        elif name == "run_playbook":
            pb_name = str(args.get("name", "")).strip()
            if not pb_name or pb_name not in ctrl.playbooks:
                return {
                    "content": make_content(
                        {
                            "ok": not bool(pb_name),
                            "error": f"Unknown playbook '{pb_name}'" if pb_name else None,
                            "available_playbooks": {
                                k: {"description": v.get("description", ""), "params": v.get("params", [])}
                                for k, v in ctrl.playbooks.items()
                            },
                        }
                    ),
                    "isError": bool(pb_name),
                }
            t0 = time.monotonic()
            pb_steps = ctrl._substitute_params(ctrl.playbooks[pb_name]["steps"], args.get("params") or {})
            try:
                executed = ctrl.run_steps(pb_steps)
            except Exception as e:
                return fail_with_ui(
                    e,
                    {
                        "playbook": pb_name,
                        "failed_step": getattr(e, "failed_step", None),
                        "executed": getattr(e, "executed", []),
                        "total_ms": int((time.monotonic() - t0) * 1000),
                    },
                )
            return finish(
                {
                    "ok": True,
                    "action": "run_playbook",
                    "playbook": pb_name,
                    "executed": executed,
                    "total_ms": int((time.monotonic() - t0) * 1000),
                },
                min_wait=150,
                default_view="off",
            )

        elif name == "save_playbook":
            ctrl.save_playbook(
                name=str(args["name"]).strip(),
                description=str(args["description"]).strip(),
                params=list(args.get("params") or []),
                steps=list(args["steps"]),
            )
            return {
                "content": make_content({"ok": True, "saved_playbook": args["name"], "total_playbooks": len(ctrl.playbooks)}),
                "isError": False,
            }

        elif name == "open_url":
            url = str(args["url"]).strip()
            out = ctrl.open_url(url, args.get("package"))
            return finish(
                {"ok": True, "action": "open_url", "url": url, "detail": out[:160]},
                min_wait=550, max_wait=int(args.get("max_wait_ms", 2400)), default_view="ui_text",
            )

        elif name == "web_search":
            q = str(args["query"]).strip()
            url, out = ctrl.web_search(q, str(args.get("engine", "google")))
            return finish(
                {"ok": True, "action": "web_search", "query": q, "url": url, "detail": out[:160]},
                min_wait=700, max_wait=int(args.get("max_wait_ms", 2600)), default_view="ui_text",
            )

        elif name == "open_app":
            pkg, launch_out = ctrl.open_app(str(args["app"]))
            return finish(
                {"ok": True, "action": "open_app", "package": pkg, "detail": launch_out[:160]},
                min_wait=350, max_wait=int(args.get("max_wait_ms", 2200)), default_view="ui_text",
            )

        elif name == "tap":
            if args.get("target"):
                x, y = ctrl.resolve_target_coords(str(args["target"]))
            else:
                x, y = int(args["x"]), int(args["y"])
            if args.get("save_as"):
                fg_pkg, _ = ctrl.get_foreground_pkg()
                if fg_pkg:
                    ctrl.save_target(fg_pkg, str(args["save_as"]), x, y)
            lp = int(args.get("long_press_ms", 0))
            if lp > 0:
                ctrl.long_press(x, y, lp)
                method = "long_press"
            else:
                method = ctrl.tap(x, y)
            w_ms = int(args.get("wait_ms", 250))
            return finish({"ok": True, "action": "tap", "method": method, "x": x, "y": y}, min_wait=w_ms, max_wait=max(w_ms, 1400), settle=bool(args.get("settle", True)))

        elif name == "tap_element":
            eid = int(args["id"])
            if not ctrl.last_elements:
                ctrl.dump_ui_elements()
            el = next((e for e in ctrl.last_elements if e["id"] == eid), None)
            if not el:
                return {"content": make_content({"error": f"Element id={eid} not found."}), "isError": True}
            method = ctrl.tap(el["center"][0], el["center"][1])
            return finish({"ok": True, "action": "tap_element", "method": method, "element": el}, min_wait=int(args.get("wait_ms", 250)))

        elif name == "tap_text":
            try:
                res = ctrl.click_text(
                    str(args["query"]),
                    index=int(args.get("index", 0)),
                    timeout_ms=int(args.get("timeout_ms", 2000)),
                )
            except Exception as e:
                return fail_with_ui(e)
            return finish({"ok": True, "action": "tap_text", "result": res}, min_wait=int(args.get("wait_ms", 250)))

        elif name == "swipe":
            dur = int(args.get("duration_ms", 240))
            if args.get("direction"):
                method = ctrl.swipe_direction(str(args["direction"]), dur)
                info = {"ok": True, "action": "swipe", "method": method, "direction": args["direction"]}
            else:
                x1, y1, x2, y2 = int(args["x1"]), int(args["y1"]), int(args["x2"]), int(args["y2"])
                method = ctrl.swipe(x1, y1, x2, y2, dur)
                info = {"ok": True, "action": "swipe", "method": method, "from": [x1, y1], "to": [x2, y2]}
            return finish(info, min_wait=int(args.get("wait_ms", 250)), max_wait=1200)

        elif name == "type_text":
            method = ctrl.type_text(
                text=str(args["text"]),
                query=str(args.get("query", "")),
                mode=str(args.get("mode", "auto")),
                clear_first=bool(args.get("clear_first", False)),
                press_enter=bool(args.get("press_enter", False)),
                timeout_ms=int(args.get("timeout_ms", 2000)),
            )
            return finish(
                {"ok": True, "action": "type_text", "method": method, "length": len(str(args["text"]))},
                min_wait=int(args.get("wait_ms", 200)), max_wait=1500 if args.get("press_enter") else 800,
            )

        elif name == "key":
            method = ctrl.press_key(args["key"])
            return finish({"ok": True, "action": "key", "method": method, "key": args["key"]}, min_wait=int(args.get("wait_ms", 250)), max_wait=900)

        elif name == "batch":
            t0 = time.monotonic()
            steps = args.get("steps") or []
            try:
                executed = ctrl.run_steps(steps)
            except Exception as e:
                return fail_with_ui(
                    e,
                    {
                        "failed_step": getattr(e, "failed_step", None),
                        "executed": getattr(e, "executed", []),
                        "total_ms": int((time.monotonic() - t0) * 1000),
                    },
                )
            return finish(
                {"ok": True, "action": "batch", "executed": executed, "total_ms": int((time.monotonic() - t0) * 1000)},
                min_wait=int(args.get("wait_ms", 200)),
                max_wait=int(args.get("max_wait_ms", 2000)),
                settle=bool(args.get("settle", True)),
            )

        elif name == "list_apps":
            q = str(args.get("query", "")).strip().lower()
            all_pkgs = ctrl.get_packages()
            if q:
                aliases = {k: v for k, v in ctrl.aliases.items() if q in k or q in v.lower()}
                alias_targets = set(aliases.values())
                pkgs = [p for p in all_pkgs if q in p.lower() or p in alias_targets]
            else:
                aliases = ctrl.aliases
                pkgs = all_pkgs
            return {
                "content": make_content({"aliases": aliases, "packages": pkgs[:120], "matched_count": len(pkgs), "total_installed": len(all_pkgs)}),
                "isError": False,
            }

        elif name == "shell":
            out, rc = ctrl.rish.run(str(args["command"]), timeout=float(args.get("timeout_sec", 15)))
            return {"content": make_content({"exit_code": rc, "output": out[:12000]}), "isError": rc != 0}

        else:
            return {"content": make_content({"error": f"Unknown tool: {name}"}), "isError": True}

    except Exception as e:
        log(f"Tool '{name}' error: {e}")
        return {"content": make_content({"error": str(e)}), "isError": True}


def write_rpc(msg: Dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> None:
    ctrl = AndroidController()
    log("Started android-control MCP server v3.0 (stdio)")
    try:
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError as e:
                log(f"Invalid JSON: {e}")
                continue

            req_id = req.get("id")
            method = req.get("method", "")
            params = req.get("params") or {}
            if req_id is None:
                continue

            if method == "initialize":
                write_rpc(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "protocolVersion": params.get("protocolVersion") or "2024-11-05",
                            "capabilities": {"tools": {}},
                            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                        },
                    }
                )
            elif method == "ping":
                write_rpc({"jsonrpc": "2.0", "id": req_id, "result": {}})
            elif method == "tools/list":
                write_rpc({"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}})
            elif method == "tools/call":
                write_rpc({"jsonrpc": "2.0", "id": req_id, "result": handle_tool_call(ctrl, params.get("name", ""), params.get("arguments") or {})})
            elif method in ("resources/list", "prompts/list"):
                key = "resources" if method.startswith("resources") else "prompts"
                write_rpc({"jsonrpc": "2.0", "id": req_id, "result": {key: []}})
            else:
                write_rpc({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}})
    finally:
        ctrl.rish.close()


if __name__ == "__main__":
    main()
