import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.io.OutputStreamWriter;
import java.io.PrintWriter;
import java.lang.reflect.Constructor;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

/**
 * UiDaemon v3 — Autonomous Android UI Reflex Engine over persistent UiAutomation.
 * Listens on 127.0.0.1:18766 (or custom port arg).
 *
 * Commands (1 line per TCP request, UTF-8, text/query encoded as Base64 where noted):
 *   ping
 *   quit
 *   dump
 *   tap <x> <y>
 *   swipe <x1> <y1> <x2> <y2> <duration_ms>
 *   global <back|home|recents|notifications|quick_settings>
 *   wait <query_b64> <timeout_ms>
 *   click <query_b64> <index> <timeout_ms>
 *   set_text <query_b64_or_dash> <text_b64> <timeout_ms>
 *   scroll_until <query_b64> <up|down|left|right> <max_swipes> <w> <h> <do_click:0|1>
 *   back_until <query_b64> <max_backs>
 */
public class UiDaemon {
    private static final int ACTION_FOCUS = 1;
    private static final int ACTION_CLICK = 16;
    private static final int ACTION_SET_TEXT = 0x200000;
    private static final int SOURCE_TOUCHSCREEN = 0x1002;
    private static final int MOTION_DOWN = 0;
    private static final int MOTION_UP = 1;
    private static final int MOTION_MOVE = 2;

    private static Object uiAutomation;
    private static Method mGetRoot;
    private static Method mGetWindows;
    private static Method mWinGetRoot;
    private static Method mWinIsActive;
    private static Method mWinGetType;
    private static Method mInjectInput;
    private static Method mPerformGlobal;

    private static Class<?> rectCls;
    private static Constructor<?> rectCtor;
    private static Field fLeft, fTop, fRight, fBottom;

    private static Class<?> bundleCls;
    private static Method mBundlePutCharSeq;
    private static String argSetTextKey = "ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE";

    private static Class<?> sysClockCls;
    private static Method mUptimeMillis;
    private static Class<?> motionEventCls;
    private static Method mMotionObtain;
    private static Method mMotionSetSource;
    private static Method mMotionRecycle;

    private static Method mGetText, mGetDesc, mGetResId, mGetClassName, mGetPkgName;
    private static Method mIsClickable, mIsEditable, mIsScrollable, mIsFocused, mIsVisible;
    private static Method mGetChildCount, mGetChild, mGetBounds, mGetParent;
    private static Method mPerformAction, mPerformActionBundle, mRefresh;

    private static final class MatchCandidate {
        Object node;
        String label;
        int cx, cy;
        int score;
        boolean editable;
    }

    public static void main(String[] args) {
        final int port = (args != null && args.length > 0) ? Integer.parseInt(args[0]) : 18766;
        try {
            final Class<?> looperCls = Class.forName("android.os.Looper");
            try {
                looperCls.getMethod("prepareMainLooper").invoke(null);
            } catch (Throwable ignored) {}

            Thread worker = new Thread(new Runnable() {
                public void run() {
                    ServerSocket server = null;
                    try {
                        init();
                        try { Thread.sleep(150); } catch (InterruptedException ignored) {}

                        server = new ServerSocket(port, 16, InetAddress.getByName("127.0.0.1"));
                        System.out.println("{\"ok\":true,\"ready\":true,\"version\":3,\"port\":" + port + "}");
                        System.out.flush();

                        while (true) {
                            Socket sock = server.accept();
                            try {
                                sock.setSoTimeout(15000);
                                BufferedReader br = new BufferedReader(new InputStreamReader(sock.getInputStream(), "UTF-8"));
                                PrintWriter pw = new PrintWriter(new OutputStreamWriter(sock.getOutputStream(), "UTF-8"), true);
                                String line = br.readLine();
                                if (line != null) {
                                    line = line.trim();
                                    if ("quit".equals(line)) {
                                        pw.println("{\"ok\":true,\"bye\":true}");
                                        sock.close();
                                        break;
                                    }
                                    pw.println(handleCommand(line));
                                }
                            } catch (Throwable clientErr) {
                                clientErr.printStackTrace(System.err);
                            } finally {
                                try { sock.close(); } catch (Throwable ignored) {}
                            }
                        }
                    } catch (Throwable t) {
                        System.out.println("{\"ok\":false,\"error\":\"" + esc(t.toString()) + "\"}");
                        System.out.flush();
                        t.printStackTrace(System.err);
                    } finally {
                        try { if (server != null) server.close(); } catch (Throwable ignored) {}
                        try {
                            if (uiAutomation != null) {
                                Method disc = uiAutomation.getClass().getDeclaredMethod("disconnect");
                                disc.setAccessible(true);
                                disc.invoke(uiAutomation);
                            }
                        } catch (Throwable ignored) {}
                        System.exit(0);
                    }
                }
            }, "UiDaemonServer");
            worker.start();

            looperCls.getMethod("loop").invoke(null);
        } catch (Throwable t) {
            System.out.println("{\"ok\":false,\"error\":\"" + esc(t.toString()) + "\"}");
            System.out.flush();
            System.exit(1);
        }
    }

    private static void init() throws Exception {
        Class<?> htCls = Class.forName("android.os.HandlerThread");
        Object ht = htCls.getConstructor(String.class).newInstance("UiDaemonThread");
        htCls.getMethod("start").invoke(ht);
        Object looper = htCls.getMethod("getLooper").invoke(ht);

        Class<?> connCls = Class.forName("android.app.UiAutomationConnection");
        Constructor<?> connCtor = connCls.getDeclaredConstructor();
        connCtor.setAccessible(true);
        Object conn = connCtor.newInstance();

        Class<?> uiaCls = Class.forName("android.app.UiAutomation");
        Constructor<?> targetCtor = null;
        for (Constructor<?> c : uiaCls.getDeclaredConstructors()) {
            Class<?>[] pt = c.getParameterTypes();
            if (pt.length == 2
                    && pt[0].getName().equals("android.os.Looper")
                    && pt[1].getName().contains("UiAutomationConnection")) {
                targetCtor = c;
                break;
            }
        }
        if (targetCtor == null) {
            throw new RuntimeException("UiAutomation ctor not found");
        }
        targetCtor.setAccessible(true);
        uiAutomation = targetCtor.newInstance(looper, conn);

        boolean connected = false;
        try {
            Method mConnInt = uiaCls.getDeclaredMethod("connect", int.class);
            mConnInt.setAccessible(true);
            mConnInt.invoke(uiAutomation, 1); // FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES
            connected = true;
        } catch (Throwable ignored) {}
        if (!connected) {
            Method mConn0 = uiaCls.getDeclaredMethod("connect");
            mConn0.setAccessible(true);
            mConn0.invoke(uiAutomation);
        }

        try {
            Method mGetInfo = uiaCls.getMethod("getServiceInfo");
            Method mSetInfo = uiaCls.getMethod("setServiceInfo", Class.forName("android.accessibilityservice.AccessibilityServiceInfo"));
            Object info = mGetInfo.invoke(uiAutomation);
            if (info != null) {
                Field fFlags = info.getClass().getField("flags");
                int flags = fFlags.getInt(info);
                flags |= 2 | 16 | 64; // NOT_IMPORTANT | REPORT_VIEW_IDS | RETRIEVE_INTERACTIVE_WINDOWS
                fFlags.setInt(info, flags);
                mSetInfo.invoke(uiAutomation, info);
            }
        } catch (Throwable ignored) {}

        mGetRoot = uiaCls.getMethod("getRootInActiveWindow");
        try {
            mGetWindows = uiaCls.getMethod("getWindows");
            Class<?> winCls = Class.forName("android.view.accessibility.AccessibilityWindowInfo");
            mWinGetRoot = winCls.getMethod("getRoot");
            mWinIsActive = winCls.getMethod("isActive");
            mWinGetType = winCls.getMethod("getType");
        } catch (Throwable ignored) {}

        try {
            Class<?> inputEventCls = Class.forName("android.view.InputEvent");
            mInjectInput = uiaCls.getMethod("injectInputEvent", inputEventCls, boolean.class);
        } catch (Throwable ignored) {}
        try {
            mPerformGlobal = uiaCls.getMethod("performGlobalAction", int.class);
        } catch (Throwable ignored) {}

        rectCls = Class.forName("android.graphics.Rect");
        rectCtor = rectCls.getConstructor();
        fLeft = rectCls.getField("left");
        fTop = rectCls.getField("top");
        fRight = rectCls.getField("right");
        fBottom = rectCls.getField("bottom");

        bundleCls = Class.forName("android.os.Bundle");
        mBundlePutCharSeq = bundleCls.getMethod("putCharSequence", String.class, CharSequence.class);

        sysClockCls = Class.forName("android.os.SystemClock");
        mUptimeMillis = sysClockCls.getMethod("uptimeMillis");
        motionEventCls = Class.forName("android.view.MotionEvent");
        mMotionObtain = motionEventCls.getMethod("obtain", long.class, long.class, int.class, float.class, float.class, int.class);
        mMotionSetSource = motionEventCls.getMethod("setSource", int.class);
        mMotionRecycle = motionEventCls.getMethod("recycle");

        Class<?> nodeCls = Class.forName("android.view.accessibility.AccessibilityNodeInfo");
        try {
            Object k = nodeCls.getField("ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE").get(null);
            if (k != null) argSetTextKey = k.toString();
        } catch (Throwable ignored) {}

        mGetText = nodeCls.getMethod("getText");
        mGetDesc = nodeCls.getMethod("getContentDescription");
        mGetResId = nodeCls.getMethod("getViewIdResourceName");
        mGetClassName = nodeCls.getMethod("getClassName");
        mGetPkgName = nodeCls.getMethod("getPackageName");
        mIsClickable = nodeCls.getMethod("isClickable");
        mIsEditable = nodeCls.getMethod("isEditable");
        mIsScrollable = nodeCls.getMethod("isScrollable");
        mIsFocused = nodeCls.getMethod("isFocused");
        mIsVisible = nodeCls.getMethod("isVisibleToUser");
        mGetChildCount = nodeCls.getMethod("getChildCount");
        mGetChild = nodeCls.getMethod("getChild", int.class);
        mGetBounds = nodeCls.getMethod("getBoundsInScreen", rectCls);
        mGetParent = nodeCls.getMethod("getParent");
        mPerformAction = nodeCls.getMethod("performAction", int.class);
        mPerformActionBundle = nodeCls.getMethod("performAction", int.class, bundleCls);
        try {
            mRefresh = nodeCls.getMethod("refresh");
        } catch (Throwable ignored) {}
    }

    private static String handleCommand(String line) {
        long t0 = System.currentTimeMillis();
        try {
            String[] parts = line.split(" ");
            String cmd = parts[0];

            if ("ping".equals(cmd)) {
                return "{\"ok\":true,\"pong\":true,\"version\":3,\"patch\":1}";
            }
            if ("dump".equals(cmd)) {
                return buildDumpJson();
            }
            if ("tap".equals(cmd) && parts.length >= 3) {
                int x = Integer.parseInt(parts[1]);
                int y = Integer.parseInt(parts[2]);
                boolean ok = injectTap(x, y);
                return "{\"ok\":" + ok + ",\"method\":\"inject_tap\",\"xy\":[" + x + "," + y + "],\"ms\":" + (System.currentTimeMillis() - t0) + "}";
            }
            if ("swipe".equals(cmd) && parts.length >= 6) {
                int x1 = Integer.parseInt(parts[1]);
                int y1 = Integer.parseInt(parts[2]);
                int x2 = Integer.parseInt(parts[3]);
                int y2 = Integer.parseInt(parts[4]);
                int dur = Integer.parseInt(parts[5]);
                boolean ok = injectSwipe(x1, y1, x2, y2, dur);
                return "{\"ok\":" + ok + ",\"method\":\"inject_swipe\",\"ms\":" + (System.currentTimeMillis() - t0) + "}";
            }
            if ("global".equals(cmd) && parts.length >= 2) {
                int code = globalCode(parts[1]);
                if (code <= 0 || mPerformGlobal == null) {
                    return "{\"ok\":false,\"error\":\"unsupported_global_action\"}";
                }
                boolean ok = ((Boolean) mPerformGlobal.invoke(uiAutomation, code)).booleanValue();
                return "{\"ok\":" + ok + ",\"action\":\"" + esc(parts[1]) + "\",\"ms\":" + (System.currentTimeMillis() - t0) + "}";
            }
            if ("wait".equals(cmd) && parts.length >= 3) {
                String q = b64Decode(parts[1]);
                int timeoutMs = Integer.parseInt(parts[2]);
                MatchCandidate mc = pollForMatch(q, 0, timeoutMs, false);
                if (mc == null) {
                    return "{\"ok\":false,\"error\":\"timeout\",\"query\":\"" + esc(q) + "\",\"ms\":" + (System.currentTimeMillis() - t0) + "}";
                }
                return "{\"ok\":true,\"matched\":\"" + esc(mc.label) + "\",\"xy\":[" + mc.cx + "," + mc.cy + "],\"ms\":" + (System.currentTimeMillis() - t0) + "}";
            }
            if ("click".equals(cmd) && parts.length >= 4) {
                String q = b64Decode(parts[1]);
                int idx = Integer.parseInt(parts[2]);
                int timeoutMs = Integer.parseInt(parts[3]);
                MatchCandidate mc = pollForMatch(q, idx, timeoutMs, false);
                if (mc == null) {
                    return "{\"ok\":false,\"error\":\"not_found\",\"query\":\"" + esc(q) + "\",\"ms\":" + (System.currentTimeMillis() - t0) + "}";
                }
                String method = performNodeClick(mc);
                return "{\"ok\":" + (!"failed".equals(method)) + ",\"method\":\"" + method + "\",\"matched\":\"" + esc(mc.label) + "\",\"xy\":[" + mc.cx + "," + mc.cy + "],\"score\":" + mc.score + ",\"ms\":" + (System.currentTimeMillis() - t0) + "}";
            }
            if ("set_text".equals(cmd) && parts.length >= 4) {
                String q = "-".equals(parts[1]) ? "" : b64Decode(parts[1]);
                String text = b64Decode(parts[2]);
                int timeoutMs = Integer.parseInt(parts[3]);
                return doSetText(q, text, timeoutMs, t0);
            }
            if ("scroll_until".equals(cmd) && parts.length >= 7) {
                String q = b64Decode(parts[1]);
                String dir = parts[2];
                int maxSwipes = Integer.parseInt(parts[3]);
                int w = Integer.parseInt(parts[4]);
                int h = Integer.parseInt(parts[5]);
                boolean doClick = "1".equals(parts[6]);
                return doScrollUntil(q, dir, maxSwipes, w, h, doClick, t0);
            }
            if ("back_until".equals(cmd) && parts.length >= 3) {
                String q = b64Decode(parts[1]);
                int maxBacks = Integer.parseInt(parts[2]);
                return doBackUntil(q, maxBacks, t0);
            }
            return "{\"ok\":false,\"error\":\"unknown_command\"}";
        } catch (Throwable t) {
            return "{\"ok\":false,\"error\":\"" + esc(t.toString()) + "\",\"ms\":" + (System.currentTimeMillis() - t0) + "}";
        }
    }

    private static int globalCode(String name) {
        String n = name.toLowerCase();
        if ("back".equals(n)) return 1;
        if ("home".equals(n)) return 2;
        if ("recents".equals(n)) return 3;
        if ("notifications".equals(n)) return 4;
        if ("quick_settings".equals(n)) return 5;
        return -1;
    }

    private static List<Object> getRoots() throws Exception {
        List<Object> roots = new ArrayList<Object>();
        if (mGetWindows != null) {
            try {
                @SuppressWarnings("unchecked")
                List<Object> wins = (List<Object>) mGetWindows.invoke(uiAutomation);
                if (wins != null) {
                    // Active application/overlay windows first, then other visible app/overlay windows (skips IME type=2 & system bars type=3)
                    List<Object> activeFirst = new ArrayList<Object>();
                    List<Object> others = new ArrayList<Object>();
                    for (Object w : wins) {
                        int type = ((Integer) mWinGetType.invoke(w)).intValue();
                        boolean active = ((Boolean) mWinIsActive.invoke(w)).booleanValue();
                        if (type == 1 || type == 4) { // TYPE_APPLICATION or TYPE_ACCESSIBILITY_OVERLAY
                            Object r = mWinGetRoot.invoke(w);
                            if (r != null) {
                                if (active) activeFirst.add(r);
                                else others.add(r);
                            }
                        }
                    }
                    roots.addAll(activeFirst);
                    roots.addAll(others);
                }
            } catch (Throwable ignored) {}
        }
        if (roots.isEmpty()) {
            Object activeRoot = mGetRoot.invoke(uiAutomation);
            if (activeRoot != null) {
                roots.add(activeRoot);
            }
        }
        return roots;
    }

    private static MatchCandidate pollForMatch(String query, int idx, int timeoutMs, boolean preferEditable) throws Exception {
        long deadline = System.currentTimeMillis() + Math.max(0, timeoutMs);
        String normQ = normalize(query);
        while (true) {
            List<MatchCandidate> matches = findMatches(normQ, preferEditable);
            if (matches.size() > idx) {
                return matches.get(idx);
            }
            if (System.currentTimeMillis() >= deadline) {
                return null;
            }
            try { Thread.sleep(55); } catch (InterruptedException ignored) {}
        }
    }

    private static List<MatchCandidate> findMatches(String normQ, boolean preferEditable) throws Exception {
        List<MatchCandidate> out = new ArrayList<MatchCandidate>();
        List<Object> roots = getRoots();
        for (Object r : roots) {
            searchNodes(r, 0, normQ, preferEditable, out);
        }
        Collections.sort(out, new Comparator<MatchCandidate>() {
            public int compare(MatchCandidate a, MatchCandidate b) {
                if (b.score != a.score) return b.score - a.score;
                return a.cy - b.cy;
            }
        });
        return out;
    }

    private static void searchNodes(Object node, int depth, String normQ, boolean preferEditable, List<MatchCandidate> out) throws Exception {
        if (node == null || depth > 35) return;
        boolean visible = true;
        try {
            visible = ((Boolean) mIsVisible.invoke(node)).booleanValue();
        } catch (Throwable ignored) {}
        if (!visible) return;

        String text = str(mGetText.invoke(node)).trim();
        String desc = str(mGetDesc.invoke(node)).trim();
        String resId = str(mGetResId.invoke(node)).trim();
        int slash = resId.lastIndexOf('/');
        if (slash >= 0) resId = resId.substring(slash + 1);

        boolean clickable = ((Boolean) mIsClickable.invoke(node)).booleanValue();
        boolean editable = ((Boolean) mIsEditable.invoke(node)).booleanValue();
        boolean focused = ((Boolean) mIsFocused.invoke(node)).booleanValue();

        int score = 0;
        if (normQ.isEmpty()) {
            // Empty query used for set_text on focused / first editable node
            if (editable) {
                score = focused ? 200 : 120;
            }
        } else {
            String nt = normalize(text);
            String nd = normalize(desc);
            String nr = normalize(resId);

            if (!nt.isEmpty() && nt.equals(normQ)) score = 100;
            else if (!nd.isEmpty() && nd.equals(normQ)) score = 90;
            else if (!nr.isEmpty() && nr.equals(normQ)) score = 85;
            else if (!nt.isEmpty() && nt.startsWith(normQ)) score = 78;
            else if (!nt.isEmpty() && nt.contains(normQ)) score = 70;
            else if (!nd.isEmpty() && nd.startsWith(normQ)) score = 60;
            else if (!nd.isEmpty() && nd.contains(normQ)) score = 50;
            else if (!nr.isEmpty() && nr.contains(normQ)) score = 40;

            if (score > 0 && preferEditable && editable) {
                score += 60;
            }
        }

        if (score > 0) {
            Object rect = rectCtor.newInstance();
            mGetBounds.invoke(node, rect);
            int x1 = fLeft.getInt(rect);
            int y1 = fTop.getInt(rect);
            int x2 = fRight.getInt(rect);
            int y2 = fBottom.getInt(rect);
            if (x2 > x1 && y2 > y1 && x2 > 0 && y2 > 0) {
                MatchCandidate mc = new MatchCandidate();
                mc.node = node;
                mc.label = !text.isEmpty() ? text : (!desc.isEmpty() ? desc : resId);
                mc.cx = (x1 + x2) / 2;
                mc.cy = (y1 + y2) / 2;
                mc.score = score;
                mc.editable = editable;
                out.add(mc);
            }
        }

        int n = ((Integer) mGetChildCount.invoke(node)).intValue();
        for (int i = 0; i < n; i++) {
            Object child = mGetChild.invoke(node, i);
            if (child != null) {
                searchNodes(child, depth + 1, normQ, preferEditable, out);
            }
        }
    }

    private static String performNodeClick(MatchCandidate mc) throws Exception {
        // Walk up to 4 parent levels to find clickable container (e.g. WhatsApp contact_row_container)
        Object cur = mc.node;
        for (int up = 0; up <= 4 && cur != null; up++) {
            boolean cl = ((Boolean) mIsClickable.invoke(cur)).booleanValue();
            if (cl) {
                boolean ok = ((Boolean) mPerformAction.invoke(cur, ACTION_CLICK)).booleanValue();
                if (ok) return "action_click";
                break;
            }
            cur = mGetParent.invoke(cur);
        }
        // Fallback: direct native MotionEvent tap at center
        if (injectTap(mc.cx, mc.cy)) {
            return "inject_tap";
        }
        return "failed";
    }

    private static String doSetText(String query, String text, int timeoutMs, long t0) throws Exception {
        MatchCandidate mc = pollForMatch(query, 0, timeoutMs, true);
        if (mc == null) {
            return "{\"ok\":false,\"error\":\"input_not_found\",\"query\":\"" + esc(query) + "\",\"ms\":" + (System.currentTimeMillis() - t0) + "}";
        }
        Object target = mc.node;
        if (!mc.editable) {
            Object ed = findEditableDescendant(target, 0);
            if (ed != null) target = ed;
        }

        // Tap editable node first if not focused (activates Jetpack Compose / WebView IME state)
        boolean focused = false;
        try {
            focused = ((Boolean) mIsFocused.invoke(target)).booleanValue();
        } catch (Throwable ignored) {}
        if (!focused) {
            injectTap(mc.cx, mc.cy);
            try { Thread.sleep(220); } catch (InterruptedException ignored) {}
            // Re-fetch editable node in case layout shifted after closing drawer / focusing
            MatchCandidate refreshed = pollForMatch(query, 0, 400, true);
            if (refreshed != null) {
                mc = refreshed;
                target = refreshed.node;
                if (!refreshed.editable) {
                    Object ed = findEditableDescendant(target, 0);
                    if (ed != null) target = ed;
                }
            }
        }

        try {
            mPerformAction.invoke(target, ACTION_FOCUS);
        } catch (Throwable ignored) {}

        Object bundle = bundleCls.newInstance();
        mBundlePutCharSeq.invoke(bundle, argSetTextKey, text);
        boolean actionOk = ((Boolean) mPerformActionBundle.invoke(target, ACTION_SET_TEXT, bundle)).booleanValue();

        boolean verified = false;
        if (actionOk) {
            try {
                if (mRefresh != null) mRefresh.invoke(target);
                String after = str(mGetText.invoke(target));
                verified = after.equals(text) || (!text.isEmpty() && after.contains(text.substring(0, Math.min(text.length(), 12))));
            } catch (Throwable ignored) {}
        }

        return "{\"ok\":" + actionOk
                + ",\"method\":\"action_set_text\""
                + ",\"verified\":" + verified
                + ",\"matched\":\"" + esc(mc.label) + "\""
                + ",\"xy\":[" + mc.cx + "," + mc.cy + "]"
                + ",\"ms\":" + (System.currentTimeMillis() - t0) + "}";
    }

    private static Object findEditableDescendant(Object node, int depth) throws Exception {
        if (node == null || depth > 4) return null;
        if (((Boolean) mIsEditable.invoke(node)).booleanValue()) return node;
        int n = ((Integer) mGetChildCount.invoke(node)).intValue();
        for (int i = 0; i < n; i++) {
            Object found = findEditableDescendant(mGetChild.invoke(node, i), depth + 1);
            if (found != null) return found;
        }
        return null;
    }

    private static String doScrollUntil(String query, String dir, int maxSwipes, int w, int h, boolean doClick, long t0) throws Exception {
        String normQ = normalize(query);
        for (int s = 0; s <= maxSwipes; s++) {
            List<MatchCandidate> matches = findMatches(normQ, false);
            if (!matches.isEmpty()) {
                MatchCandidate mc = matches.get(0);
                String method = "found";
                if (doClick) {
                    method = performNodeClick(mc);
                }
                return "{\"ok\":" + (!"failed".equals(method))
                        + ",\"method\":\"" + method + "\""
                        + ",\"swipes\":" + s
                        + ",\"matched\":\"" + esc(mc.label) + "\""
                        + ",\"xy\":[" + mc.cx + "," + mc.cy + "]"
                        + ",\"ms\":" + (System.currentTimeMillis() - t0) + "}";
            }
            if (s < maxSwipes) {
                swipeDirection(dir, w, h, 240);
                try { Thread.sleep(280); } catch (InterruptedException ignored) {}
            }
        }
        return "{\"ok\":false,\"error\":\"not_found\",\"swipes\":" + maxSwipes + ",\"query\":\"" + esc(query) + "\",\"ms\":" + (System.currentTimeMillis() - t0) + "}";
    }

    private static String doBackUntil(String query, int maxBacks, long t0) throws Exception {
        String normQ = normalize(query);
        for (int b = 0; b <= maxBacks; b++) {
            List<MatchCandidate> matches = findMatches(normQ, false);
            if (!matches.isEmpty()) {
                MatchCandidate mc = matches.get(0);
                return "{\"ok\":true,\"backs\":" + b
                        + ",\"matched\":\"" + esc(mc.label) + "\""
                        + ",\"xy\":[" + mc.cx + "," + mc.cy + "]"
                        + ",\"ms\":" + (System.currentTimeMillis() - t0) + "}";
            }
            if (b < maxBacks && mPerformGlobal != null) {
                mPerformGlobal.invoke(uiAutomation, 1); // GLOBAL_ACTION_BACK
                try { Thread.sleep(450); } catch (InterruptedException ignored) {}
            }
        }
        return "{\"ok\":false,\"error\":\"not_found\",\"backs\":" + maxBacks + ",\"query\":\"" + esc(query) + "\",\"ms\":" + (System.currentTimeMillis() - t0) + "}";
    }

    private static boolean swipeDirection(String dir, int w, int h, int dur) throws Exception {
        int cx = w / 2;
        int cy = h / 2;
        String d = dir.toLowerCase();
        if ("up".equals(d)) return injectSwipe(cx, (int) (h * 0.76), cx, (int) (h * 0.24), dur);
        if ("down".equals(d)) return injectSwipe(cx, (int) (h * 0.26), cx, (int) (h * 0.76), dur);
        if ("left".equals(d)) return injectSwipe((int) (w * 0.84), cy, (int) (w * 0.16), cy, dur);
        if ("right".equals(d)) return injectSwipe((int) (w * 0.16), cy, (int) (w * 0.84), cy, dur);
        return false;
    }

    private static boolean injectTap(int x, int y) throws Exception {
        if (mInjectInput == null) return false;
        long downTime = ((Long) mUptimeMillis.invoke(null)).longValue();
        Object down = mMotionObtain.invoke(null, downTime, downTime, MOTION_DOWN, (float) x, (float) y, 0);
        mMotionSetSource.invoke(down, SOURCE_TOUCHSCREEN);
        boolean ok1 = ((Boolean) mInjectInput.invoke(uiAutomation, down, Boolean.TRUE)).booleanValue();
        mMotionRecycle.invoke(down);

        try { Thread.sleep(22); } catch (InterruptedException ignored) {}

        long upTime = ((Long) mUptimeMillis.invoke(null)).longValue();
        Object up = mMotionObtain.invoke(null, downTime, upTime, MOTION_UP, (float) x, (float) y, 0);
        mMotionSetSource.invoke(up, SOURCE_TOUCHSCREEN);
        boolean ok2 = ((Boolean) mInjectInput.invoke(uiAutomation, up, Boolean.TRUE)).booleanValue();
        mMotionRecycle.invoke(up);
        return ok1 && ok2;
    }

    private static boolean injectSwipe(int x1, int y1, int x2, int y2, int durationMs) throws Exception {
        if (mInjectInput == null) return false;
        int steps = Math.max(4, Math.min(20, durationMs / 18));
        long downTime = ((Long) mUptimeMillis.invoke(null)).longValue();
        Object down = mMotionObtain.invoke(null, downTime, downTime, MOTION_DOWN, (float) x1, (float) y1, 0);
        mMotionSetSource.invoke(down, SOURCE_TOUCHSCREEN);
        boolean ok = ((Boolean) mInjectInput.invoke(uiAutomation, down, Boolean.TRUE)).booleanValue();
        mMotionRecycle.invoke(down);

        long sleepPerStep = Math.max(8, durationMs / steps);
        for (int i = 1; i <= steps; i++) {
            try { Thread.sleep(sleepPerStep); } catch (InterruptedException ignored) {}
            float f = (float) i / (float) steps;
            float cx = x1 + (x2 - x1) * f;
            float cy = y1 + (y2 - y1) * f;
            long t = ((Long) mUptimeMillis.invoke(null)).longValue();
            Object mv = mMotionObtain.invoke(null, downTime, t, MOTION_MOVE, cx, cy, 0);
            mMotionSetSource.invoke(mv, SOURCE_TOUCHSCREEN);
            mInjectInput.invoke(uiAutomation, mv, Boolean.TRUE);
            mMotionRecycle.invoke(mv);
        }

        long upTime = ((Long) mUptimeMillis.invoke(null)).longValue();
        Object up = mMotionObtain.invoke(null, downTime, upTime, MOTION_UP, (float) x2, (float) y2, 0);
        mMotionSetSource.invoke(up, SOURCE_TOUCHSCREEN);
        boolean ok2 = ((Boolean) mInjectInput.invoke(uiAutomation, up, Boolean.TRUE)).booleanValue();
        mMotionRecycle.invoke(up);
        return ok && ok2;
    }

    private static String buildDumpJson() {
        long t0 = System.currentTimeMillis();
        try {
            List<Object> roots = getRoots();
            if (roots.isEmpty()) {
                return "{\"ok\":false,\"error\":\"null_root\",\"ms\":" + (System.currentTimeMillis() - t0) + "}";
            }

            String pkg = str(mGetPkgName.invoke(roots.get(0)));
            StringBuilder sb = new StringBuilder(4096);
            sb.append("{\"ok\":true,\"pkg\":\"").append(esc(pkg)).append("\",\"elements\":[");

            int[] count = new int[]{0};
            Set<String> seen = new HashSet<String>();
            for (Object r : roots) {
                traverse(r, 0, sb, count, seen);
            }

            long dt = System.currentTimeMillis() - t0;
            sb.append("],\"count\":").append(count[0]).append(",\"ms\":").append(dt).append("}");
            return sb.toString();
        } catch (Throwable t) {
            long dt = System.currentTimeMillis() - t0;
            return "{\"ok\":false,\"error\":\"" + esc(t.toString()) + "\",\"ms\":" + dt + "}";
        }
    }

    private static void traverse(Object node, int depth, StringBuilder sb, int[] count, Set<String> seen) throws Exception {
        if (node == null || depth > 35 || count[0] >= 120) return;

        boolean visible = true;
        try {
            visible = ((Boolean) mIsVisible.invoke(node)).booleanValue();
        } catch (Throwable ignored) {}
        if (!visible) return;

        String text = str(mGetText.invoke(node)).trim();
        String desc = str(mGetDesc.invoke(node)).trim();
        String resId = str(mGetResId.invoke(node)).trim();
        String cls = str(mGetClassName.invoke(node));
        int dot = cls.lastIndexOf('.');
        if (dot >= 0) cls = cls.substring(dot + 1);
        int slash = resId.lastIndexOf('/');
        if (slash >= 0) resId = resId.substring(slash + 1);

        boolean clickable = ((Boolean) mIsClickable.invoke(node)).booleanValue();
        boolean editable = ((Boolean) mIsEditable.invoke(node)).booleanValue();
        boolean scrollable = ((Boolean) mIsScrollable.invoke(node)).booleanValue();
        boolean focused = ((Boolean) mIsFocused.invoke(node)).booleanValue();

        Object rect = rectCtor.newInstance();
        mGetBounds.invoke(node, rect);
        int x1 = fLeft.getInt(rect);
        int y1 = fTop.getInt(rect);
        int x2 = fRight.getInt(rect);
        int y2 = fBottom.getInt(rect);

        int bw = x2 - x1;
        int bh = y2 - y1;
        boolean hasLabel = !text.isEmpty() || !desc.isEmpty();
        boolean isGiantWrapper = (bw >= 700 && bh >= 1300 && !hasLabel && !editable);

        if (bw > 0 && bh > 0 && x2 > 0 && y2 > 0 && !isGiantWrapper && (hasLabel || clickable || editable)) {
            int cx = (x1 + x2) / 2;
            int cy = (y1 + y2) / 2;
            String tShort = text.length() > 100 ? text.substring(0, 100) + "..." : text;
            String dShort = desc.length() > 80 ? desc.substring(0, 80) + "..." : desc;
            String dedupKey = (cx / 10) + "," + (cy / 10) + "|" + tShort + "|" + dShort;

            if (!seen.contains(dedupKey)) {
                seen.add(dedupKey);
                if (count[0] > 0) sb.append(',');
                count[0]++;
                sb.append("{\"id\":").append(count[0]);
                if (!tShort.isEmpty()) sb.append(",\"t\":\"").append(esc(tShort)).append("\"");
                if (!dShort.isEmpty()) sb.append(",\"d\":\"").append(esc(dShort)).append("\"");
                if (!resId.isEmpty()) sb.append(",\"r\":\"").append(esc(resId)).append("\"");
                sb.append(",\"c\":\"").append(esc(cls)).append("\"");
                if (clickable) sb.append(",\"cl\":true");
                if (editable) sb.append(",\"ed\":true");
                if (scrollable) sb.append(",\"sc\":true");
                if (focused) sb.append(",\"fo\":true");
                sb.append(",\"b\":[").append(x1).append(',').append(y1).append(',').append(x2).append(',').append(y2).append(']');
                sb.append(",\"xy\":[").append(cx).append(',').append(cy).append("]}");
            }
        }

        int n = ((Integer) mGetChildCount.invoke(node)).intValue();
        for (int i = 0; i < n; i++) {
            if (count[0] >= 120) break;
            Object child = mGetChild.invoke(node, i);
            if (child != null) {
                traverse(child, depth + 1, sb, count, seen);
            }
        }
    }

    /** Kazakh + Russian + Latin tolerant lowercase normalization. */
    private static String normalize(String s) {
        if (s == null || s.isEmpty()) return "";
        String lower = s.trim().toLowerCase();
        StringBuilder sb = new StringBuilder(lower.length());
        for (int i = 0; i < lower.length(); i++) {
            char c = lower.charAt(i);
            switch (c) {
                case '\u04d9': sb.append('\u0430'); break; // ә -> а
                case '\u04a3': sb.append('\u043d'); break; // ң -> н
                case '\u0493': sb.append('\u0433'); break; // ғ -> г
                case '\u049b': sb.append('\u043a'); break; // қ -> к
                case '\u04e9': sb.append('\u043e'); break; // ө -> о
                case '\u04af': // ү -> у
                case '\u04b1': sb.append('\u0443'); break; // ұ -> у
                case '\u04bb': sb.append('\u0445'); break; // һ -> х
                case '\u0456': // і -> и
                case '\u0439': sb.append('\u0438'); break; // й -> и
                case '\u0451': sb.append('\u0435'); break; // ё -> е
                default: sb.append(c);
            }
        }
        return sb.toString();
    }

    private static String b64Decode(String s) throws Exception {
        if (s == null || s.isEmpty()) return "";
        int[] map = new int[128];
        for (int i = 0; i < 128; i++) map[i] = -1;
        String alpha = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
        for (int i = 0; i < alpha.length(); i++) map[alpha.charAt(i)] = i;
        // Also support URL-safe Base64
        map['-'] = 62;
        map['_'] = 63;

        byte[] buf = new byte[(s.length() * 3) / 4 + 3];
        int outIdx = 0;
        int acc = 0;
        int bits = 0;
        for (int i = 0; i < s.length(); i++) {
            char ch = s.charAt(i);
            if (ch == '=') break;
            if (ch >= 128 || map[ch] < 0) continue;
            acc = (acc << 6) | map[ch];
            bits += 6;
            if (bits >= 8) {
                bits -= 8;
                buf[outIdx++] = (byte) ((acc >> bits) & 0xFF);
            }
        }
        return new String(buf, 0, outIdx, "UTF-8");
    }

    private static String str(Object o) {
        return o == null ? "" : o.toString();
    }

    private static String esc(String s) {
        if (s == null) return "";
        StringBuilder out = new StringBuilder(s.length() + 8);
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            switch (c) {
                case '"': out.append("\\\""); break;
                case '\\': out.append("\\\\"); break;
                case '\n': out.append("\\n"); break;
                case '\r': out.append("\\r"); break;
                case '\t': out.append("\\t"); break;
                default:
                    if (c < 0x20) out.append(' ');
                    else out.append(c);
            }
        }
        return out.toString();
    }
}
