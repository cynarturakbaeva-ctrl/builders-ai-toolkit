#!/usr/bin/env python3
"""
DeadLine AI — v3 ULTRA-SMOOTH Cinema PowerPoint Morph (.pptx) Engine
Upgrades over v2:
  1. Silky 1.40s–1.85s native PowerPoint Morph timing (p14:dur="1400" / "1850")
  2. Real Google Flow folded antique newspaper sheet (multiply-blended ink + fold creases +
     4-column archive layout + red archive stamp + 2 vintage engraved photos + 3D drop shadow!)
  3. 100% continuous Morph object handoffs across EVERY slide transition (ZERO abrupt cross-fades!)
  4. True Hollywood camera dolly-out on S7 -> S8: museum wall pre-staged 3.8x zoomed around
     the painting on S7, pulling back in mathematical lockstep into the golden museum frame on S8!
"""

import os
from typing import Any, Dict, List, Tuple

import numpy as np
from lxml import etree
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

WORK_DIR = "/sdcard/Movies/MorphPPTX_KazakhHistory"
OUT_PPTX = "/sdcard/Download/Qazaq_Handygy_TikTok_ULTRA_v3.pptx"
FONT_SERIF_BOLD = "/system/fonts/NotoSerif-Bold.ttf"
FONT_SERIF_REG = "/system/fonts/NotoSerif-Regular.ttf"
FONT_SERIF_ITAL = "/system/fonts/NotoSerif-Italic.ttf"
FONT_SANS_BOLD = "/system/fonts/DroidSans-Bold.ttf"

SLIDE_W = 13.333
SLIDE_H = 7.5
PX_PER_IN = 96


def add_morph_transition(slide, dur_ms: int = 1400) -> None:
    """Inject silky PowerPoint 2019+/365 Morph XML with explicit millisecond duration (p14:dur)."""
    MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
    P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
    P14_NS = "http://schemas.microsoft.com/office/powerpoint/2010/main"
    P159_NS = "http://schemas.microsoft.com/office/powerpoint/2015/09/main"

    ac = etree.Element(f"{{{MC_NS}}}AlternateContent", nsmap={"mc": MC_NS})
    choice = etree.SubElement(ac, f"{{{MC_NS}}}Choice", nsmap={"p159": P159_NS}, Requires="p159")
    trans = etree.SubElement(
        choice, f"{{{P_NS}}}transition",
        nsmap={"p": P_NS, "p14": P14_NS},
        spd="med",
    )
    trans.set(f"{{{P14_NS}}}dur", str(dur_ms))
    etree.SubElement(trans, f"{{{P159_NS}}}morph", option="byObject")

    fallback = etree.SubElement(ac, f"{{{MC_NS}}}Fallback")
    f_trans = etree.SubElement(fallback, f"{{{P_NS}}}transition", spd="med")
    etree.SubElement(f_trans, f"{{{P_NS}}}fade")

    sld = slide._element
    insert_idx = 1
    for i, child in enumerate(sld):
        if etree.QName(child).localname in ("cSld", "clrMapOvr"):
            insert_idx = i + 1
    sld.insert(insert_idx, ac)


def add_soft_shadow(in_path: str, out_path: str, offset=(18, 22), blur=26, opacity=125) -> str:
    """Bake a clean cinema 3D drop shadow onto a PNG (works identically in every PowerPoint version!)."""
    src = Image.open(in_path).convert("RGBA")
    pad = blur * 2 + max(abs(offset[0]), abs(offset[1]))
    W, H = src.width + pad * 2, src.height + pad * 2
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    alpha = src.split()[3]
    sh_a = alpha.point(lambda p: int(p * (opacity / 255.0)))
    shadow = Image.new("RGBA", src.size, (18, 12, 8, 255))
    shadow.putalpha(sh_a)
    sh_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sh_layer.paste(shadow, (pad + offset[0], pad + offset[1]))
    sh_layer = sh_layer.filter(ImageFilter.GaussianBlur(blur))
    canvas.alpha_composite(sh_layer)
    canvas.alpha_composite(src, (pad, pad))
    canvas.save(out_path)
    return out_path


def chroma_cutout(in_path: str, out_path: str, crop_pad: int = 8) -> Tuple[str, int, int]:
    im = Image.open(in_path).convert("RGBA")
    arr = np.array(im, dtype=np.float32)
    r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
    rb_max = np.maximum(r, b)
    green_dom = g - rb_max

    lo, hi = 24.0, 70.0
    alpha = np.clip((hi - green_dom) / (hi - lo), 0.0, 1.0)
    alpha[(g > 150) & (green_dom > 52)] = 0.0
    g_clean = np.where(green_dom > 8.0, rb_max + np.minimum(green_dom, 8.0) * 0.30, g)

    out_arr = np.zeros_like(arr, dtype=np.uint8)
    out_arr[:, :, 0] = np.clip(r, 0, 255).astype(np.uint8)
    out_arr[:, :, 1] = np.clip(g_clean, 0, 255).astype(np.uint8)
    out_arr[:, :, 2] = np.clip(b, 0, 255).astype(np.uint8)
    out_arr[:, :, 3] = np.clip(alpha * 255.0, 0, 255).astype(np.uint8)

    out_im = Image.fromarray(out_arr, "RGBA")
    a_ch = out_im.split()[3].filter(ImageFilter.GaussianBlur(0.6))
    out_im.putalpha(a_ch)
    mask = np.array(a_ch) > 25
    ys, xs = np.where(mask)
    if len(ys) > 50:
        y0, y1 = max(0, int(ys.min()) - crop_pad), min(out_im.height, int(ys.max()) + crop_pad)
        x0, x1 = max(0, int(xs.min()) - crop_pad), min(out_im.width, int(xs.max()) + crop_pad)
        out_im = out_im.crop((x0, y0, x1, y1))
    out_im.save(out_path)
    return out_path, out_im.size[0], out_im.size[1]


def detect_golden_frame_box(wall_path: str) -> Tuple[float, float, float, float]:
    im = Image.open(wall_path).convert("RGB")
    w, h = im.size
    arr = np.array(im, dtype=np.float32)
    lum = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
    x0s, x1s = int(w * 0.35), int(w * 0.65)
    y0s, y1s = int(h * 0.22), int(h * 0.68)
    dark = lum[y0s:y1s, x0s:x1s] < 72.0
    ry = np.where(dark.mean(axis=1) > 0.45)[0]
    cx = np.where(dark.mean(axis=0) > 0.45)[0]
    if len(ry) > int(h * 0.15) and len(cx) > int(w * 0.15):
        fx0, fx1 = (x0s + int(cx[0])) / w, (x0s + int(cx[-1])) / w
        fy0, fy1 = (y0s + int(ry[0])) / h, (y0s + int(ry[-1])) / h
        return (fx0 * SLIDE_W, fy0 * SLIDE_H, (fx1 - fx0) * SLIDE_W, (fy1 - fy0) * SLIDE_H)
    return (5.08, 1.68, 3.16, 3.28)


def make_museum_newspaper_v3(paper_tex_path: str, riders_photo: str, batyr_photo: str, out_path: str) -> str:
    """Museum-grade broadsheet newspaper with multiply-blended ink over real folded archival paper!"""
    W, H = 2000, 1340
    # 1. Load real Google Flow folded antique paper texture (or warm fallback)
    if os.path.isfile(paper_tex_path):
        paper = Image.open(paper_tex_path).convert("RGB").resize((W, H), Image.LANCZOS)
        # Keep paper bright & warm archival cream so ink pops crisply
        p_arr = np.array(paper, dtype=np.float32)
        p_arr = np.clip(p_arr * 0.72 + np.array([68.0, 64.0, 56.0]), 0, 255).astype(np.uint8)
        paper = Image.fromarray(p_arr, "RGB")
    else:
        paper = Image.new("RGB", (W, H), (238, 229, 208))

    # 2. Draw crisp archival broadsheet typography onto pure white ink canvas (for real multiply ink blend!)
    ink = Image.new("RGB", (W, H), (255, 255, 255))
    draw = ImageDraw.Draw(ink)

    INK_BLK = (26, 23, 20)
    INK_MID = (64, 56, 48)
    INK_RED = (168, 24, 20)

    # Authentic double-ruled broadsheet frame
    draw.rectangle([34, 30, W - 34, H - 30], outline=INK_BLK, width=6)
    draw.rectangle([48, 44, W - 48, H - 44], outline=INK_MID, width=2)

    f_meta = ImageFont.truetype(FONT_SERIF_ITAL, 30)
    f_meta_b = ImageFont.truetype(FONT_SANS_BOLD, 24)
    f_mast = ImageFont.truetype(FONT_SERIF_BOLD, 126)
    f_sub = ImageFont.truetype(FONT_SERIF_BOLD, 50)
    f_banner = ImageFont.truetype(FONT_SANS_BOLD, 31)
    f_col_h = ImageFont.truetype(FONT_SERIF_BOLD, 25)
    f_drop = ImageFont.truetype(FONT_SERIF_BOLD, 88)
    f_body = ImageFont.truetype(FONT_SERIF_REG, 19)
    f_cap = ImageFont.truetype(FONT_SERIF_ITAL, 20)

    # Top archival header strip
    draw.text((76, 60), "ҰЛЫ ДАЛА ШЕЖІРЕСІ  •  АРХИВТІК БАСЫЛЫМ", fill=INK_MID, font=f_meta)
    draw.text((W - 430, 64), "№ 1  •  1465 ЖЫЛ  •  ШУ АЛҚАБЫ", fill=INK_MID, font=f_meta_b)
    draw.line([(72, 108), (W - 72, 108)], fill=INK_BLK, width=5)
    draw.line([(72, 117), (W - 72, 117)], fill=INK_MID, width=2)

    # Monumental Masthead
    title = "ҚАЗАҚ ХАНДЫҒЫ"
    tb = draw.textbbox((0, 0), title, font=f_mast)
    draw.text(((W - (tb[2] - tb[0])) // 2, 126), title, fill=INK_BLK, font=f_mast)

    sub = "ШУ МЕН ТАЛАС АЛҚАБЫНДАҒЫ ТАРИХИ БЕТБҰРЫС"
    sb = draw.textbbox((0, 0), sub, font=f_sub)
    draw.text(((W - (sb[2] - sb[0])) // 2, 276), sub, fill=INK_RED, font=f_sub)

    # Bold crimson archival banner
    draw.rectangle([72, 346, W - 72, 400], fill=INK_RED)
    btxt = "1465 ЖЫЛ  •  КЕРЕЙ МЕН ЖӘНІБЕК СҰЛТАНДАР  •  ҚОЗЫБАСЫ  •  МӘҢГІЛІК ЕЛ БАСТАУЫ"
    bb = draw.textbbox((0, 0), btxt, font=f_banner)
    draw.text(((W - (bb[2] - bb[0])) // 2, 355), btxt, fill=(252, 246, 236), font=f_banner)

    # 3 vertical column grid: Col1 (72..565), Col2+3 Center (595..1430), Col4 (1460..1928)
    draw.line([(580, 422), (580, H - 64)], fill=INK_MID, width=2)
    draw.line([(1445, 422), (1445, H - 64)], fill=INK_MID, width=2)

    # --- COLUMN 1: Drop-cap article + small archival etching ---
    y = 432
    draw.text((76, y), "МЕМЛЕКЕТТІЛІК БАСТАУЫ", fill=INK_RED, font=f_col_h)
    draw.line([(76, y + 36), (558, y + 36)], fill=INK_RED, width=2)
    y += 48
    # Red drop-cap "XV"
    draw.text((76, y - 10), "XV", fill=INK_RED, font=f_drop)
    for line in [
        "ғасырдың ортасында Керей мен",
        "Жәнібек сұлтандар бастаған",
        "рулар Жетісу өңіріндегі Шу",
    ]:
        draw.text((228, y), line, fill=INK_BLK, font=f_body)
        y += 32
    y += 8
    for line in [
        "мен Талас алқабына қоныс аударып, дербес",
        "Қазақ хандығының туын тікті. Моғолстан",
        "билеушісі Есенбұға хан оларға Қозыбасы",
        "өңірін беріп, одақтас елге айналды.",
        "",
        "Мұхаммед Хайдар Дулатидің «Тарих-и Рашиди»",
        "еңбегінде хандықтың құрылған уақыты 1465",
        "жыл деп нақты жазылған. Қасым хан тұсында",
        "халық саны 1 миллионнан асып, «Қасым",
        "ханның қасқа жолы» заңдары бүкіл далаға",
        "тарады.",
    ]:
        draw.text((76, y), line, fill=INK_BLK, font=f_body)
        y += 33

    # Vintage halftone vignette box at bottom of Col 1
    draw.rectangle([76, 978, 558, 1248], outline=INK_BLK, width=3)
    draw.rectangle([82, 984, 552, 1022], fill=INK_BLK)
    draw.text((102, 989), "ДАЛА ЗАҢДАРЫНЫҢ ШЕЖІРЕСІ", fill=(252, 246, 236), font=f_meta_b)
    for idx, law in enumerate([
        "• «Қасым ханның қасқа жолы» (XVI ғ.)",
        "• «Есім ханның ескі жолы» (XVII ғ.)",
        "• «Тәуке ханның Жеті Жарғысы» (XVII ғ.)",
        "• Үш жүздің Құрылтай шешімдері",
        "• Ұлы Жібек жолы дипломатиясы",
    ]):
        draw.text((96, 1042 + idx * 38), law, fill=INK_BLK, font=f_body)

    # --- CENTER FEATURE (Columns 2 & 3): Halftone engraving + 2 sub-columns ---
    if os.path.isfile(riders_photo):
        art = Image.open(riders_photo).convert("L").resize((816, 460), Image.LANCZOS)
        # Vintage newsprint halftone contrast
        a = np.array(art, dtype=np.float32)
        a = np.clip((a - 128.0) * 1.18 + 132.0, 18, 248)
        # Subtle vintage halftone grain
        rng = np.random.default_rng(7)
        a = np.clip(a + rng.normal(0, 7.0, a.shape), 15, 250).astype(np.uint8)
        ink.paste(Image.merge("RGB", (Image.fromarray(a),) * 3), (604, 434))
        draw.rectangle([602, 432, 1422, 896], outline=INK_BLK, width=4)
        draw.text((606, 906), "Суретте: Ұлы Дала сарбаздары мен ту ұстаған батырлар", fill=INK_MID, font=f_cap)

    draw.line([(602, 944), (1422, 944)], fill=INK_BLK, width=2)
    draw.line([(1012, 956), (1012, H - 64)], fill=INK_MID, width=2)

    # Sub-column 2A (clean 25px gutter from divider!)
    yc = 960
    draw.text((604, yc), "ТҮРКІСТАН — РУХАНИ ОРДА", fill=INK_RED, font=f_col_h)
    yc += 38
    for line in [
        "XVI ғасырдан бастап Түркістан",
        "қаласы Қазақ хандығының саяси",
        "әрі рухани астанасына айналды.",
        "Қожа Ахмет Ясауи кесенесінде",
        "хандар мен билер ұлы",
        "құрылтайлар өткізіп отырған.",
    ]:
        draw.text((604, yc), line, fill=INK_BLK, font=f_body)
        yc += 34

    # Sub-column 2B (clean 25px gutter from divider!)
    yc2 = 960
    draw.text((1034, yc2), "АБЫЛАЙ ХАН ДӘУІРІ", fill=INK_RED, font=f_col_h)
    yc2 += 38
    for line in [
        "XVIII ғасырда Абылай хан үш",
        "жүздің басын біріктіріп, ел",
        "азаттығын қорғап қалды.",
        "Қабанбай, Бөгенбай, Наурызбай",
        "батырлардың ерлігі халық",
        "жадында мәңгі сақталды.",
    ]:
        draw.text((1034, yc2), line, fill=INK_BLK, font=f_body)
        yc2 += 34

    # --- COLUMN 4 (Right): Khans chronology + portrait stamp ---
    y4 = 432
    draw.text((1468, y4), "ҰЛЫ ХАНДАР ТІЗІМІ", fill=INK_RED, font=f_col_h)
    draw.line([(1468, y4 + 36), (1922, y4 + 36)], fill=INK_RED, width=2)
    y4 += 48
    for line in [
        "1465–1473  •  Керей хан",
        "1473–1480  •  Жәнібек хан",
        "1511–1521  •  Қасым хан",
        "1538–1580  •  Хақназар хан",
        "1598–1628  •  Есім хан",
        "1680–1715  •  Тәуке хан",
        "1771–1781  •  Абылай хан",
        "1841–1847  •  Кенесары хан",
    ]:
        draw.text((1468, y4), line, fill=INK_BLK, font=f_body)
        y4 += 38

    # Engraved batyr thumbnail in Col 4 (clean spacing below Khans list)
    if os.path.isfile(batyr_photo):
        bt = Image.open(batyr_photo).convert("RGBA")
        bg_b = Image.new("RGB", bt.size, (236, 232, 224))
        bg_b.paste(bt, (0, 0), bt)
        bt_g = bg_b.convert("L").resize((436, 360), Image.LANCZOS)
        ink.paste(Image.merge("RGB", (bt_g,) * 3), (1472, 812))
        draw.rectangle([1470, 810, 1910, 1174], outline=INK_BLK, width=3)
        draw.text((1474, 1186), "XV ғ. қазақ батырының бейнесі", fill=INK_MID, font=f_cap)

    # Tilted archival red ink stamp on top-right of banner!
    stamp = Image.new("RGBA", (320, 110), (0, 0, 0, 0))
    sd = ImageDraw.Draw(stamp)
    sd.rounded_rectangle([8, 8, 312, 102], radius=14, outline=(176, 24, 20, 210), width=6)
    sd.rounded_rectangle([16, 16, 304, 94], radius=10, outline=(176, 24, 20, 180), width=2)
    f_st = ImageFont.truetype(FONT_SANS_BOLD, 28)
    sd.text((34, 34), "АРХИВ • 1465", fill=(176, 24, 20, 215), font=f_st)
    stamp = stamp.rotate(14, resample=Image.BICUBIC, expand=True)

    # 3. MULTIPLY BLEND ink into real folded antique paper texture (100% authentic printed look!)
    p_f = np.array(paper, dtype=np.float32) / 255.0
    i_f = np.array(ink, dtype=np.float32) / 255.0
    # Slight warm sepia paper edge vignette + realistic center fold shadow line
    yy = np.linspace(-1, 1, H)[:, None]
    xx = np.linspace(-1, 1, W)[None, :]
    vig = 1.0 - 0.14 * np.clip((xx ** 2 + yy ** 2) - 0.55, 0.0, 1.5)
    fold_v = 1.0 - 0.06 * np.exp(-((xx) ** 2) / 0.0008)
    fold_h = 1.0 - 0.05 * np.exp(-((yy) ** 2) / 0.0012)
    blended = np.clip(p_f * i_f * (vig * fold_v * fold_h)[:, :, None] * 255.0, 0, 255).astype(np.uint8)

    final_im = Image.fromarray(blended, "RGB").convert("RGBA")
    final_im.alpha_composite(stamp, (W - 410, 130))

    raw_out = out_path.replace(".png", "_raw.png")
    final_im.save(raw_out)
    # Add cinema 3D drop shadow around the floating newspaper sheet!
    return add_soft_shadow(raw_out, out_path, offset=(22, 26), blur=28, opacity=120)


def make_soft_cloud(out_path: str) -> str:
    W, H = 640, 260
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    for x0, y0, x1, y1, a in [
        (110, 120, 290, 215, 175), (210, 75, 430, 210, 200),
        (340, 95, 535, 215, 180), (170, 130, 480, 225, 195),
        (55, 145, 220, 220, 130), (430, 135, 595, 220, 130),
    ]:
        draw.ellipse([x0, y0, x1, y1], fill=(252, 248, 238, a))
    im.filter(ImageFilter.GaussianBlur(18)).save(out_path)
    return out_path


def make_gradient_panel(out_path: str, rgb: Tuple[int, int, int], direction: str = "left", max_alpha: int = 240) -> str:
    W, H = 900, 720
    t = np.linspace(0.0, 1.0, W)[None, :]
    a = (np.clip((1.0 - t) / 0.38, 0.0, 1.0) if direction == "left" else np.clip(t / 0.38, 0.0, 1.0)) ** 1.4
    alpha = np.broadcast_to((a * max_alpha).astype(np.uint8), (H, W))
    arr = np.zeros((H, W, 4), dtype=np.uint8)
    arr[:, :, 0], arr[:, :, 1], arr[:, :, 2], arr[:, :, 3] = rgb[0], rgb[1], rgb[2], alpha
    Image.fromarray(arr, "RGBA").save(out_path)
    return out_path


def make_bottom_fade(out_path: str, rgb=(14, 10, 8), max_alpha=215) -> str:
    W, H = 1280, 260
    t = np.linspace(0.0, 1.0, H)[:, None] ** 1.5
    arr = np.zeros((H, W, 4), dtype=np.uint8)
    arr[:, :, 0], arr[:, :, 1], arr[:, :, 2], arr[:, :, 3] = rgb[0], rgb[1], rgb[2], np.broadcast_to((t * max_alpha).astype(np.uint8), (H, W))
    Image.fromarray(arr, "RGBA").save(out_path)
    return out_path


def make_frame_vignette(out_path: str) -> str:
    W, H = 480, 480
    y, x = np.linspace(-1, 1, H)[:, None], np.linspace(-1, 1, W)[None, :]
    edge = np.maximum(np.abs(x), np.abs(y))
    arr = np.zeros((H, W, 4), dtype=np.uint8)
    arr[:, :, 3] = (np.clip((edge - 0.84) / 0.16, 0.0, 1.0) ** 1.6 * 185).astype(np.uint8)
    Image.fromarray(arr, "RGBA").save(out_path)
    return out_path


def make_crimson_splash(out_path: str) -> str:
    W, H = 260, 420
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    c = (176, 26, 22, 220)
    draw.rounded_rectangle([18, 12, 242, 42], radius=14, fill=c)
    for x, y, w, h in [(38, 30, 14, 210), (72, 30, 10, 125), (108, 30, 18, 290),
                       (150, 30, 12, 165), (186, 30, 16, 245), (218, 30, 10, 105)]:
        draw.rounded_rectangle([x, y, x + w, y + h], radius=w // 2, fill=c)
        draw.ellipse([x - 2, y + h - w, x + w + 2, y + h + 4], fill=c)
    im.filter(ImageFilter.GaussianBlur(0.8)).save(out_path)
    return out_path


def make_crimson_odometer_assets(work_dir: str, win_top_in: float, win_h_in: float):
    W, H = 1920, 1080
    y = np.linspace(0, 1, H)[:, None]
    x = np.linspace(-1, 1, W)[None, :]
    glow = np.exp(-((y - 0.90) ** 2) / 0.16) * np.exp(-(x ** 2) / 1.35)
    arr = np.stack([
        np.clip(14 + glow * 225, 0, 255),
        np.clip(12 + glow * 36, 0, 255),
        np.clip(14 + glow * 20, 0, 255),
    ], axis=2).astype(np.uint8)
    im = Image.fromarray(arr, "RGB")
    draw = ImageDraw.Draw(im)
    draw.polygon([(0, H), (0, H - 150), (220, H - 195), (500, H - 155), (840, H - 220),
                  (1180, H - 170), (1540, H - 225), (1800, H - 180), (W, H - 200), (W, H)], fill=(135, 18, 16))
    draw.polygon([(0, H), (0, H - 85), (360, H - 115), (760, H - 75), (1200, H - 128),
                  (1600, H - 90), (W, H - 105), (W, H)], fill=(58, 7, 9))
    bg_path = os.path.join(work_dir, "crimson_bg_v3.png")
    im.save(bg_path)
    y_top_px = int(round((win_top_in / SLIDE_H) * H))
    y_bot_px = int(round(((win_top_in + win_h_in) / SLIDE_H) * H))
    mt, mb = os.path.join(work_dir, "odo_mask_top_v3.png"), os.path.join(work_dir, "odo_mask_bot_v3.png")
    im.crop((0, 0, W, y_top_px)).save(mt)
    im.crop((0, y_bot_px, W, H)).save(mb)
    return bg_path, mt, mb


def make_odometer_strip(out_path: str) -> str:
    W, CELL_H = 140, 180
    im = Image.new("RGBA", (W, CELL_H * 10), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    font = ImageFont.truetype(FONT_SANS_BOLD, 144)
    for d in range(10):
        s = str(d)
        bb = draw.textbbox((0, 0), s, font=font)
        x = (W - (bb[2] - bb[0])) // 2 - bb[0]
        y = d * CELL_H + (CELL_H - (bb[3] - bb[1])) // 2 - bb[1]
        draw.text((x, y), s, fill=(252, 248, 240, 255), font=font)
    im.save(out_path)
    return out_path


class DualSlideBuilder:
    def __init__(self, prs, blank_layout, bg_rgb: Tuple[int, int, int], morph: bool = False, dur_ms: int = 1400):
        self.slide = prs.slides.add_slide(blank_layout)
        self.bg_rgb = bg_rgb
        fill = self.slide.background.fill
        fill.solid()
        fill.fore_color.rgb = RGBColor(*bg_rgb)
        if morph:
            add_morph_transition(self.slide, dur_ms=dur_ms)
        self.items: List[Dict[str, Any]] = []

    def pic(self, path: str, left: float, top: float, width: float = None, height: float = None,
            name: str = "", rotation: float = 0.0):
        im = Image.open(path)
        iw, ih = im.size
        im.close()
        if width is not None and height is None:
            height = width * (ih / iw)
        elif height is not None and width is None:
            width = height * (iw / ih)
        elif width is None and height is None:
            width, height = SLIDE_W, SLIDE_H

        sh = self.slide.shapes.add_picture(path, Inches(left), Inches(top), width=Inches(width), height=Inches(height))
        if name:
            sh.name = name
        if rotation:
            sh.rotation = rotation
        self.items.append({
            "kind": "pic", "path": path, "left": left, "top": top,
            "width": width, "height": height, "rotation": rotation, "name": name
        })
        return sh

    def rect(self, left: float, top: float, width: float, height: float,
             color: Tuple[int, int, int], name: str = ""):
        sh = self.slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(left), Inches(top), Inches(width), Inches(height))
        sh.fill.solid()
        sh.fill.fore_color.rgb = RGBColor(*color)
        sh.line.fill.background()
        if name:
            sh.name = name
        self.items.append({"kind": "rect", "left": left, "top": top, "width": width, "height": height, "color": color})
        return sh

    def text(self, txt: str, left: float, top: float, width: float, height: float,
             size: int = 24, bold: bool = False, color: Tuple[int, int, int] = (28, 24, 22),
             align=PP_ALIGN.LEFT, font_name: str = "Georgia", name: str = ""):
        tb = self.slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
        if name:
            tb.name = name
        tf = tb.text_frame
        tf.word_wrap = True
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = Inches(0.03)
        for idx, para_txt in enumerate(txt.split("\n")):
            p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
            p.alignment = align
            run = p.add_run()
            run.text = para_txt
            run.font.size = Pt(size)
            run.font.bold = bold
            run.font.name = font_name
            run.font.color.rgb = RGBColor(*color)
        self.items.append({
            "kind": "text", "text": txt, "left": left, "top": top, "width": width, "height": height,
            "size": size, "bold": bold, "color": color, "align": align, "font_name": font_name
        })
        return tb

    def render_preview(self) -> Image.Image:
        W, H = int(round(SLIDE_W * PX_PER_IN)), int(round(SLIDE_H * PX_PER_IN))
        canvas = Image.new("RGBA", (W, H), (*self.bg_rgb, 255))
        draw = ImageDraw.Draw(canvas)
        for it in self.items:
            x, y = int(round(it["left"] * PX_PER_IN)), int(round(it["top"] * PX_PER_IN))
            w, h = int(round(it["width"] * PX_PER_IN)), int(round(it["height"] * PX_PER_IN))
            # Skip completely off-canvas pre-staged items for fast preview rendering
            if x + w < -50 or y + h < -50 or x > W + 50 or y > H + 50:
                continue
            if it["kind"] == "rect":
                draw.rectangle([x, y, x + w, y + h], fill=(*it["color"], 255))
            elif it["kind"] == "pic":
                # Clamp extreme zoomed preview sizes safely
                if w > W * 5 or h > H * 5:
                    continue
                src = Image.open(it["path"]).convert("RGBA").resize((max(1, w), max(1, h)), Image.LANCZOS)
                rot = it.get("rotation", 0.0)
                if rot:
                    cx, cy = x + w // 2, y + h // 2
                    src = src.rotate(-rot, resample=Image.BICUBIC, expand=True)
                    canvas.paste(src, (cx - src.width // 2, cy - src.height // 2), src)
                else:
                    canvas.paste(src, (x, y), src)
            elif it["kind"] == "text":
                px_sz = max(10, int(round(it["size"] * 1.33)))
                fp = FONT_SANS_BOLD if it["font_name"].lower().startswith("arial") else (FONT_SERIF_BOLD if it["bold"] else FONT_SERIF_REG)
                font = ImageFont.truetype(fp, px_sz)
                cy = y + 3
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
                            lines.append(cur); cur = wd
                    if cur: lines.append(cur)
                    for ln in lines:
                        lw = draw.textbbox((0, 0), ln, font=font)[2]
                        tx = x + (w - lw) // 2 if it["align"] == PP_ALIGN.CENTER else (x + w - lw - 4 if it["align"] == PP_ALIGN.RIGHT else x + 4)
                        draw.text((tx, cy), ln, fill=(*it["color"], 255), font=font)
                        cy += int(px_sz * 1.24)
        return canvas.convert("RGB")


def build_v3() -> str:
    os.makedirs(WORK_DIR, exist_ok=True)
    def to_png(src_name: str, dst_name: str) -> str:
        dst = os.path.join(WORK_DIR, dst_name)
        Image.open(os.path.join(WORK_DIR, src_name)).convert("RGB").save(dst, format="PNG")
        return dst

    map3d_png = to_png("kf_map3d.png", "real_map3d.png")
    finale_png = to_png("kf_finale_painting.png", "real_finale_painting.png")
    wall_png = to_png("kf_museum_wall.png", "real_museum_wall.png")
    paper_tex = os.path.join(WORK_DIR, "kf_paper_tex.png")

    batyr1_raw, b1w, b1h = chroma_cutout(os.path.join(WORK_DIR, "kf_batyr.png"), os.path.join(WORK_DIR, "cut_batyr1_v3.png"))
    batyr2_raw, b2w, b2h = chroma_cutout(os.path.join(WORK_DIR, "kf_batyr2.png"), os.path.join(WORK_DIR, "cut_batyr2_v3.png"))
    eagle_png, ew, eh = chroma_cutout(os.path.join(WORK_DIR, "kf_eagle_real.png"), os.path.join(WORK_DIR, "cut_eagle_v3.png"))
    khan_raw, kw, kh = chroma_cutout(os.path.join(WORK_DIR, "kf_khan.png"), os.path.join(WORK_DIR, "cut_khan_v3.png"))

    # Add soft 3D cinema drop shadows to hero cutouts!
    batyr1_png = add_soft_shadow(batyr1_raw, os.path.join(WORK_DIR, "cut_batyr1_sh.png"), offset=(-14, 14), blur=22, opacity=105)
    batyr2_png = add_soft_shadow(batyr2_raw, os.path.join(WORK_DIR, "cut_batyr2_sh.png"), offset=(14, 14), blur=22, opacity=105)
    khan_png = add_soft_shadow(khan_raw, os.path.join(WORK_DIR, "cut_khan_sh.png"), offset=(-12, 12), blur=20, opacity=115)

    # Re-measure shadowed PNG aspect ratios accurately
    def wh(p):
        im = Image.open(p); s = im.size; im.close(); return s
    b1w, b1h = wh(batyr1_png)
    b2w, b2h = wh(batyr2_png)
    kw, kh = wh(khan_png)

    # Museum-grade real-folded archival broadsheet newspaper with drop shadow!
    news_png = make_museum_newspaper_v3(paper_tex, finale_png, batyr1_raw, os.path.join(WORK_DIR, "museum_newspaper_v3.png"))
    odo_png = make_odometer_strip(os.path.join(WORK_DIR, "odometer_strip_v3.png"))
    cloud_png = make_soft_cloud(os.path.join(WORK_DIR, "cloud_soft_v3.png"))
    splash_png = make_crimson_splash(os.path.join(WORK_DIR, "crimson_splash_v3.png"))
    left_wash = make_gradient_panel(os.path.join(WORK_DIR, "wash_left_v3.png"), (238, 229, 210), "left", 242)
    right_wash = make_gradient_panel(os.path.join(WORK_DIR, "wash_right_v3.png"), (244, 236, 218), "right", 238)
    right_wash_s4 = make_gradient_panel(os.path.join(WORK_DIR, "wash_right_s4_v3.png"), (238, 229, 210), "right", 242)
    bot_fade = make_bottom_fade(os.path.join(WORK_DIR, "bot_fade_v3.png"), (14, 10, 8), 215)
    frame_vig = make_frame_vignette(os.path.join(WORK_DIR, "frame_vig_v3.png"))

    win_top_in, cell_h_in = 2.65, 1.40
    crimson_bg, mask_top_png, mask_bot_png = make_crimson_odometer_assets(WORK_DIR, win_top_in, cell_h_in)
    fx, fy, fw, fh = detect_golden_frame_box(wall_png)
    print(f"Golden frame lock (in): {[round(v, 2) for v in (fx, fy, fw, fh)]}")

    prs = Presentation()
    prs.slide_width = Inches(SLIDE_W)
    prs.slide_height = Inches(SLIDE_H)
    blank = prs.slide_layouts[6]

    CREAM = (238, 229, 210)
    DARK = (26, 22, 19)
    CRIMSON = (168, 26, 22)
    GOLD = (212, 166, 62)
    WHITE = (252, 248, 240)

    builders: List[DualSlideBuilder] = []

    # =========================================================================
    # SLIDE 1: PURE CINEMA OPENING — Clean vintage canvas + folded broadsheet entering!
    # =========================================================================
    b1 = DualSlideBuilder(prs, blank, CREAM, morph=False)
    b1.rect(0.75, 2.05, 1.2, 0.08, CRIMSON, name="!!bar1")
    b1.text("ҰЛЫ ДАЛА ТАРИХЫ", 0.75, 2.28, 5.2, 0.45, size=18, bold=True, color=CRIMSON, font_name="Arial", name="!!s1_kicker")
    b1.text("ҚАЗАҚ\nХАНДЫҒЫ", 0.72, 2.80, 5.4, 2.2, size=62, bold=True, color=DARK, font_name="Georgia", name="!!s1_title")
    b1.text("1465 — 2026", 0.75, 5.05, 4.5, 0.6, size=24, bold=True, color=(105, 92, 76), font_name="Georgia", name="!!s1_sub")
    # Real folded broadsheet tilted dramatically entering from right with 3D shadow
    b1.pic(news_png, left=6.15, top=0.05, width=10.2, name="!!newspaper", rotation=-18.0)
    b1.pic(eagle_png, left=-4.5, top=0.5, width=2.8, name="!!eagle", rotation=-6.0)
    builders.append(b1)

    # =========================================================================
    # SLIDE 2 (1.35s SILKY MORPH): Broadsheet rotates -18° -> 0° & fills screen!
    # =========================================================================
    b2 = DualSlideBuilder(prs, blank, CREAM, morph=True, dur_ms=1350)
    b2.rect(-5.5, 2.05, 1.2, 0.08, CRIMSON, name="!!bar1")
    b2.text("ҰЛЫ ДАЛА ТАРИХЫ", -6.5, 2.28, 5.2, 0.45, size=18, bold=True, color=CRIMSON, font_name="Arial", name="!!s1_kicker")
    b2.text("ҚАЗАҚ\nХАНДЫҒЫ", -6.8, 2.80, 5.4, 2.2, size=62, bold=True, color=DARK, font_name="Georgia", name="!!s1_title")
    b2.text("1465 — 2026", -6.5, 5.05, 4.5, 0.6, size=24, bold=True, color=(105, 92, 76), font_name="Georgia", name="!!s1_sub")
    b2.pic(news_png, left=0.32, top=-0.18, width=12.68, name="!!newspaper", rotation=0.0)
    # Pre-stage S3 incoming layers off-screen so they glide in silky-smooth!
    b2.pic(left_wash, left=-8.0, top=0.0, width=7.6, height=SLIDE_H, name="!!wash_l")
    b2.pic(eagle_png, left=-4.0, top=0.35, width=2.5, name="!!eagle", rotation=-6.0)
    b2.pic(batyr1_png, left=6.2, top=8.2, height=6.5, name="!!batyr1")
    builders.append(b2)

    # =========================================================================
    # SLIDE 3 (1.45s SILKY MORPH): Camera dives INTO newspaper + Batyr #1 & Eagle emerge!
    # =========================================================================
    b3 = DualSlideBuilder(prs, blank, CREAM, morph=True, dur_ms=1450)
    # Newspaper zooms 1.25x & tilts -9° like camera diving into the archive!
    b3.pic(news_png, left=-2.8, top=-1.2, width=11.4, name="!!newspaper", rotation=-9.0)
    b3.pic(left_wash, left=0.0, top=0.0, width=7.6, height=SLIDE_H, name="!!wash_l")
    b3.rect(0.65, 1.35, 1.15, 0.08, CRIMSON, name="!!bar3")
    b3.text("1465 ЖЫЛ  •  ШУ МЕН ТАЛАС", 0.65, 1.56, 5.1, 0.45, size=16, bold=True, color=CRIMSON, font_name="Arial", name="!!s3_kicker")
    b3.text("Ұлы Даланың\nқорғаушылары", 0.65, 2.08, 5.1, 1.45, size=36, bold=True, color=DARK, font_name="Georgia", name="!!s3_title")
    b3.text(
        "Керей мен Жәнібек хандар Қозыбасы өңірінде Қазақ хандығының туын тігіп, дербес мемлекеттіліктің іргетасын қалады.\n\n"
        "Қасым хан тұсында ел аумағы Еділден Алтайға дейін кеңейіп, халық саны 1 миллионнан асты.",
        0.65, 3.65, 5.05, 3.1, size=17, color=(48, 42, 36), font_name="Georgia", name="!!s3_body",
    )
    b3.pic(eagle_png, left=4.65, top=0.22, width=2.55, name="!!eagle", rotation=6.0)
    b1_h = 6.55
    b1_w = b1_h * (b1w / b1h)
    b3.pic(batyr1_png, left=SLIDE_W - b1_w + 0.10, top=SLIDE_H - b1_h + 0.15, height=b1_h, name="!!batyr1")
    # Pre-stage S4 incoming elements cleanly off-screen
    b3.pic(batyr2_png, left=0.25, top=8.2, height=6.85, name="!!batyr2")
    b3.pic(splash_png, left=11.35, top=-4.2, width=1.75, name="!!splash")
    b3.pic(right_wash_s4, left=14.0, top=0.0, width=8.70, height=SLIDE_H, name="!!wash_r4")
    builders.append(b3)

    # =========================================================================
    # SLIDE 4 (1.45s SILKY MORPH): Horizontal pan -> Hero #2 Abylai Khan + Crimson Drips
    # =========================================================================
    b4 = DualSlideBuilder(prs, blank, CREAM, morph=True, dur_ms=1450)
    # Smoothly sweep S3 outgoing elements off-screen
    b4.pic(left_wash, left=-8.5, top=0.0, width=7.6, height=SLIDE_H, name="!!wash_l")
    b4.pic(batyr1_png, left=14.5, top=1.0, height=b1_h, name="!!batyr1")
    b4.pic(eagle_png, left=14.6, top=0.1, width=2.55, name="!!eagle", rotation=12.0)
    # Newspaper glides cleanly into upper-right margin (zero bleed behind text!)
    b4.pic(news_png, left=9.0, top=-3.3, width=9.6, name="!!newspaper", rotation=11.0)
    b4.pic(right_wash_s4, left=4.65, top=0.0, width=8.70, height=SLIDE_H, name="!!wash_r4")
    b4.pic(splash_png, left=11.35, top=-0.35, width=1.75, name="!!splash")
    b2_h = 6.85
    b2_w = b2_h * (b2w / b2h)
    b4.pic(batyr2_png, left=0.22, top=SLIDE_H - b2_h + 0.15, height=b2_h, name="!!batyr2")
    b4.rect(6.65, 1.55, 1.15, 0.08, CRIMSON, name="!!bar4")
    b4.text("XVII–XVIII ҒАСЫРЛАР  •  БІРЛІК ДӘУІРІ", 6.65, 1.76, 5.7, 0.45, size=16, bold=True, color=CRIMSON, font_name="Arial", name="!!s4_kicker")
    b4.text("Абылай хан және\nүш жүздің бірлігі", 6.65, 2.28, 5.7, 1.45, size=36, bold=True, color=DARK, font_name="Georgia", name="!!s4_title")
    b4.text(
        "Тәуке ханның «Жеті Жарғы» заңдар жинағы мен Абылай ханның көреген дипломатиясы қазақ жерінің тұтастығын сақтап қалды.\n\n"
        "Үш жүздің басы бірігіп, Ұлы Дала тәуелсіздік рухын ғасырларға жеткізді.",
        6.65, 3.85, 5.65, 3.0, size=17, color=(48, 42, 36), font_name="Georgia", name="!!s4_body",
    )
    # PRE-STAGE S5 CRIMSON CURTAIN + ODOMETER BELOW CANVAS (100% continuous wipe-up, ZERO hard fade!)
    b4.pic(crimson_bg, left=0.0, top=7.8, width=SLIDE_W, height=SLIDE_H, name="!!crimson_bg")
    digits = "2724900"
    strip_w_in = 0.98
    xs = [1.55, 2.85, 3.92, 4.99, 6.29, 7.36, 8.43]
    for i in range(len(digits)):
        b4.pic(odo_png, left=xs[i], top=8.1 + i * 0.16, width=strip_w_in, height=cell_h_in * 10, name=f"!!od_{i}")
    b4.pic(mask_top_png, left=0.0, top=7.8, width=SLIDE_W, height=win_top_in, name="!!mask_top")
    b4.pic(mask_bot_png, left=0.0, top=7.8 + win_top_in + cell_h_in, width=SLIDE_W, height=SLIDE_H - (win_top_in + cell_h_in), name="!!mask_bot")
    builders.append(b4)

    # =========================================================================
    # SLIDE 5 (1.50s SILKY MORPH): Crimson Curtain rises + Seamless Odometer 2 724 900!
    # =========================================================================
    b5 = DualSlideBuilder(prs, blank, (14, 12, 14), morph=True, dur_ms=1500)
    # S4 Hero & Splash smoothly exit UP off-screen as Crimson rises!
    b5.pic(batyr2_png, left=0.22, top=-7.5, height=b2_h, name="!!batyr2")
    b5.pic(splash_png, left=11.35, top=-4.5, width=1.75, name="!!splash")
    b5.pic(crimson_bg, left=0.0, top=0.0, width=SLIDE_W, height=SLIDE_H, name="!!crimson_bg")
    for i, ch in enumerate(digits):
        d = int(ch)
        b5.pic(odo_png, left=xs[i], top=win_top_in - d * cell_h_in, width=strip_w_in, height=cell_h_in * 10, name=f"!!od_{i}")
    b5.pic(mask_top_png, left=0.0, top=0.0, width=SLIDE_W, height=win_top_in, name="!!mask_top")
    b5.pic(mask_bot_png, left=0.0, top=win_top_in + cell_h_in, width=SLIDE_W, height=SLIDE_H - (win_top_in + cell_h_in), name="!!mask_bot")
    b5.text("ҰЛЫ ДАЛА АУМАҒЫ", 0.8, 1.25, 11.73, 0.72, size=34, bold=True, color=(240, 78, 56), align=PP_ALIGN.CENTER, font_name="Arial", name="!!od_title")
    b5.text("км²", 9.70, 3.25, 2.0, 0.85, size=44, bold=True, color=GOLD, align=PP_ALIGN.LEFT, font_name="Arial", name="!!od_unit")
    b5.text("ӘЛЕМДЕГІ ЕҢ ІРІ 9-МЕМЛЕКЕТ  •  БАБАЛАР АМАНАТЫ", 0.8, 4.52, 11.73, 0.70, size=22, bold=True, color=WHITE, align=PP_ALIGN.CENTER, font_name="Arial", name="!!od_sub")
    # Pre-stage S6 3D Map, Wash, Clouds & Eagle cleanly off-screen
    b5.pic(map3d_png, left=-1.15, top=7.8, width=SLIDE_W, height=SLIDE_H, name="!!map3d")
    b5.pic(right_wash, left=7.35, top=7.8, width=6.05, height=SLIDE_H, name="!!wash_map")
    b5.pic(eagle_png, left=-3.8, top=0.8, width=2.35, name="!!eagle", rotation=-6.0)
    b5.pic(cloud_png, left=-4.8, top=0.1, width=3.8, name="!!cloud1")
    b5.pic(cloud_png, left=14.2, top=5.35, width=3.9, name="!!cloud2")
    builders.append(b5)

    # =========================================================================
    # SLIDE 6 (1.50s SILKY MORPH): Full-Bleed 3D Kazakhstan Map + Eagle & Clouds sweep!
    # =========================================================================
    b6 = DualSlideBuilder(prs, blank, (244, 236, 218), morph=True, dur_ms=1500)
    # S5 Crimson curtain exits UP cleanly!
    b6.pic(crimson_bg, left=0.0, top=-7.8, width=SLIDE_W, height=SLIDE_H, name="!!crimson_bg")
    b6.pic(map3d_png, left=-1.15, top=0.0, width=SLIDE_W, height=SLIDE_H, name="!!map3d")
    b6.pic(right_wash, left=7.35, top=0.0, width=6.05, height=SLIDE_H, name="!!wash_map")
    b6.pic(cloud_png, left=0.35, top=0.10, width=3.8, name="!!cloud1")
    b6.pic(cloud_png, left=4.65, top=5.35, width=3.9, name="!!cloud2")
    b6.pic(eagle_png, left=2.35, top=0.45, width=2.35, name="!!eagle", rotation=4.0)
    b6.rect(8.55, 1.15, 0.09, 5.25, CRIMSON, name="!!bar6")
    b6.text("1465 — 1781", 8.85, 1.12, 4.0, 0.72, size=38, bold=True, color=CRIMSON, font_name="Georgia", name="!!s6_year")
    b6.text("Ұлы Жібек жолы\nастаналары", 8.85, 1.98, 4.0, 1.15, size=25, bold=True, color=DARK, font_name="Georgia", name="!!s6_title")
    b6.text(
        "• ТҮРКІСТАН — рухани орда\n\n"
        "• СЫҒАНАҚ — сауда орталығы\n\n"
        "• САРАЙШЫҚ — батыс қақпасы\n\n"
        "• СОЗАҚ & ШУ — алғашқы тірек",
        8.85, 3.25, 4.05, 3.3, size=16, color=(48, 42, 36), font_name="Georgia", name="!!s6_body",
    )
    # Pre-stage S7 Finale Painting small at bottom-center + ribbon above top
    b6.pic(finale_png, left=4.2, top=8.1, width=4.93, height=2.77, name="!!finale_painting")
    b6.rect(5.15, -1.5, 3.03, 1.15, (166, 26, 22), name="!!ribbon")
    b6.text("1465", 5.15, -1.34, 3.03, 0.85, size=48, bold=True, color=WHITE, align=PP_ALIGN.CENTER, font_name="Georgia", name="!!s7_year")
    builders.append(b6)

    # =========================================================================
    # SLIDE 7 (1.50s SILKY MORPH): Epic Full-Bleed Painting + LOCKSTEP DOLLY PRE-STAGE!
    # =========================================================================
    b7 = DualSlideBuilder(prs, blank, (16, 12, 10), morph=True, dur_ms=1500)
    # S6 Map, Eagle & Clouds glide smoothly off-screen!
    b7.pic(map3d_png, left=-14.5, top=0.0, width=SLIDE_W, height=SLIDE_H, name="!!map3d")
    b7.pic(eagle_png, left=14.4, top=0.2, width=2.35, name="!!eagle", rotation=8.0)
    b7.pic(cloud_png, left=14.0, top=0.1, width=3.8, name="!!cloud1")
    b7.pic(cloud_png, left=-5.0, top=5.35, width=3.9, name="!!cloud2")

    # HOLLYWOOD CAMERA DOLLY-OUT TRICK:
    # Pre-stage !!museum_wall zoomed ~3.8x behind !!finale_painting so its golden frame aligns
    # mathematically with the 4 edges of Slide 7 -> S7->S8 pulls the ENTIRE room back smoothly!!
    sx = SLIDE_W / fw
    sy = SLIDE_H / fh
    b7.pic(wall_png, left=-fx * sx, top=-fy * sy, width=SLIDE_W * sx, height=SLIDE_H * sy, name="!!museum_wall")

    # Full-bleed epic painting + glass vignette (transparent/outer)
    b7.pic(finale_png, left=0.0, top=0.0, width=SLIDE_W, height=SLIDE_H, name="!!finale_painting")
    b7.pic(frame_vig, left=0.0, top=0.0, width=SLIDE_W, height=SLIDE_H, name="!!frame_vig")

    # Iconic 1465 crimson ribbon drops in from top!
    b7.rect(5.15, 0.0, 3.03, 1.15, (166, 26, 22), name="!!ribbon")
    b7.text("1465", 5.15, 0.16, 3.03, 0.85, size=48, bold=True, color=WHITE, align=PP_ALIGN.CENTER, font_name="Georgia", name="!!s7_year")
    b7.pic(bot_fade, left=0.0, top=5.45, width=SLIDE_W, height=2.05, name="!!bot_fade")
    b7.text("МӘҢГІЛІК ЕЛ РУХЫ  •  1465 — 2026", 1.5, 6.42, 10.33, 0.72, size=30, bold=True, color=WHITE, align=PP_ALIGN.CENTER, font_name="Georgia", name="!!s7_cap")

    # Pre-stage S8 Khan & Thanks smoothly off-screen
    k_h = 5.65
    k_w = k_h * (kw / kh)
    b7.pic(khan_png, left=SLIDE_W - k_w - 0.35, top=8.2, height=k_h, name="!!khan")
    b7.text("Назарларыңызға рахмет!", -8.5, 5.48, 7.6, 0.80, size=38, bold=True, color=(248, 236, 208), font_name="Georgia", name="!!s8_thanks")
    b7.text("Қазақ хандығы  •  1465–2026  •  DeadLine AI", -8.5, 6.28, 7.2, 0.48, size=18, color=(216, 186, 134), font_name="Arial", name="!!s8_sub")
    builders.append(b7)

    # =========================================================================
    # SLIDE 8 (1.85s LIQUID CAMERA DOLLY-OUT MORPH!): Entire Room & Painting Pull Back!
    # =========================================================================
    b8 = DualSlideBuilder(prs, blank, (26, 20, 16), morph=True, dur_ms=1850)
    # S7 Ribbon & Caption exit smoothly UP & DOWN!
    b8.rect(5.15, -1.8, 3.03, 1.15, (166, 26, 22), name="!!ribbon")
    b8.text("1465", 5.15, -1.64, 3.03, 0.85, size=48, bold=True, color=WHITE, align=PP_ALIGN.CENTER, font_name="Georgia", name="!!s7_year")
    b8.pic(bot_fade, left=0.0, top=8.0, width=SLIDE_W, height=2.05, name="!!bot_fade")
    b8.text("МӘҢГІЛІК ЕЛ РУХЫ  •  1465 — 2026", 1.5, 8.4, 10.33, 0.72, size=30, bold=True, color=WHITE, align=PP_ALIGN.CENTER, font_name="Georgia", name="!!s7_cap")

    # LOCKSTEP DOLLY-OUT: Museum wall & Painting shrink together into exact 16:9 hall!
    b8.pic(wall_png, left=0.0, top=0.0, width=SLIDE_W, height=SLIDE_H, name="!!museum_wall")
    b8.pic(finale_png, left=fx, top=fy, width=fw, height=fh, name="!!finale_painting")
    b8.pic(frame_vig, left=fx, top=fy, width=fw, height=fh, name="!!frame_vig")
    b8.pic(khan_png, left=SLIDE_W - k_w - 0.35, top=SLIDE_H - k_h + 0.12, height=k_h, name="!!khan")
    b8.text("Назарларыңызға рахмет!", 0.72, 5.48, 7.6, 0.80, size=38, bold=True, color=(248, 236, 208), font_name="Georgia", name="!!s8_thanks")
    b8.text("Қазақ хандығы  •  1465–2026  •  DeadLine AI", 0.75, 6.28, 7.2, 0.48, size=18, color=(216, 186, 134), font_name="Arial", name="!!s8_sub")
    builders.append(b8)

    os.makedirs(os.path.dirname(OUT_PPTX), exist_ok=True)
    prs.save(OUT_PPTX)
    sz_mb = os.path.getsize(OUT_PPTX) / (1024 * 1024)
    print(f"\nSUCCESS_V3: {OUT_PPTX} ({sz_mb:.2f} MB, {len(prs.slides)} slides, silky 1.35s-1.85s Morph XML!)")

    # Render full 8-slide QC grid + high-res Slide 2 (new museum newspaper close-up!)
    tw, th, hh = 480, 270, 26
    sheet = Image.new("RGB", (tw * 4, (th + hh) * 2), (16, 16, 20))
    d_qc = ImageDraw.Draw(sheet)
    f_lbl = ImageFont.truetype(FONT_SANS_BOLD, 17)
    labels = [
        "S1: Folded Broadsheet Intro", "S2: Morph 1.35s Museum Paper",
        "S3: Morph 1.45s Dive + Batyr", "S4: Morph 1.45s Abylai Khan",
        "S5: Morph 1.50s Wipe Odometer", "S6: Morph 1.50s 3D Map + Eagle",
        "S7: Morph 1.50s Epic 1465", "S8: Morph 1.85s Camera Dolly-Out",
    ]
    for idx, bld in enumerate(builders):
        prv = bld.render_preview()
        prv.save(os.path.join(WORK_DIR, f"v3_slide_{idx+1:02d}.jpg"), quality=92)
        r, c = divmod(idx, 4)
        x0, y0 = c * tw, r * (th + hh)
        d_qc.rectangle([x0, y0, x0 + tw, y0 + hh], fill=(30, 32, 40))
        d_qc.text((x0 + 8, y0 + 4), labels[idx], fill=(246, 240, 226), font=f_lbl)
        sheet.paste(prv.resize((tw, th), Image.LANCZOS), (x0, y0 + hh))

    qc_path = os.path.join(WORK_DIR, "slides_v3_qc.jpg")
    sheet.save(qc_path, quality=92)
    print(f"V3_QC_SAVED: {qc_path}")
    return OUT_PPTX


if __name__ == "__main__":
    build_v3()
