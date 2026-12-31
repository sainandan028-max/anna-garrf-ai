"""High-fidelity PPTX slide visual renderer (LibreOffice fast-path + pure Python OOXML Pillow/Matplotlib fallback).

Renders every original PowerPoint slide to a faithful raster PNG while extracting
accurate normalized bounding boxes [x0, y0, x1, y1] for every positioned visual
element (headings, text boxes, shapes, pictures, charts, tables, grouped shapes).
"""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from typing import Any, Optional

from PIL import Image, ImageDraw, ImageFont


_DRAWING_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"

_DEFAULT_THEME_COLORS: dict[str, tuple[int, int, int]] = {
    "dk1": (23, 32, 51),
    "lt1": (255, 255, 255),
    "dk2": (30, 41, 59),
    "lt2": (241, 245, 249),
    "accent1": (37, 99, 235),
    "accent2": (16, 185, 129),
    "accent3": (245, 158, 11),
    "accent4": (139, 92, 246),
    "accent5": (20, 184, 166),
    "accent6": (239, 68, 68),
    "tx1": (23, 32, 51),
    "tx2": (71, 85, 105),
    "bg1": (255, 255, 255),
    "bg2": (241, 245, 249),
}


def _hex_to_rgb(hx: str, default: tuple[int, int, int] = (23, 32, 51)) -> tuple[int, int, int]:
    s = str(hx or "").strip().lstrip("#")
    if len(s) == 6:
        try:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
        except Exception:
            pass
    return default


def _extract_theme_palette(prs: Any) -> dict[str, tuple[int, int, int]]:
    palette = dict(_DEFAULT_THEME_COLORS)
    try:
        master = prs.slide_masters[0]
        for rel in master.part.rels.values():
            if "theme" in str(rel.reltype).lower():
                root = ET.fromstring(rel.target_part.blob)
                scheme = root.find(f".//{_DRAWING_NS}clrScheme")
                if scheme is not None:
                    for child in list(scheme):
                        tag = child.tag.split("}")[-1]
                        srgb = child.find(f".//{_DRAWING_NS}srgbClr")
                        sysc = child.find(f".//{_DRAWING_NS}sysClr")
                        if srgb is not None and srgb.attrib.get("val"):
                            palette[tag] = _hex_to_rgb(srgb.attrib["val"])
                        elif sysc is not None and sysc.attrib.get("lastClr"):
                            palette[tag] = _hex_to_rgb(sysc.attrib["lastClr"])
                break
    except Exception:
        pass
    if "dk1" in palette:
        palette["tx1"] = palette["dk1"]
    if "dk2" in palette:
        palette["tx2"] = palette["dk2"]
    if "lt1" in palette:
        palette["bg1"] = palette["lt1"]
    if "lt2" in palette:
        palette["bg2"] = palette["lt2"]
    return palette


def _resolve_color(color_obj: Any, palette: dict[str, tuple[int, int, int]]) -> Optional[tuple[int, int, int]]:
    if color_obj is None:
        return None
    try:
        ctype = getattr(color_obj, "type", None)
        rgb = getattr(color_obj, "rgb", None)
        if rgb is not None:
            return (int(rgb[0]), int(rgb[1]), int(rgb[2]))
        if ctype is not None:
            theme_idx = getattr(color_obj, "theme_color", None)
            if theme_idx is not None:
                name_map = {
                    1: "dk1", 2: "lt1", 3: "dk2", 4: "lt2",
                    5: "accent1", 6: "accent2", 7: "accent3", 8: "accent4", 9: "accent5", 10: "accent6",
                    13: "bg1", 14: "tx1", 15: "bg2", 16: "tx2",
                }
                t_name = name_map.get(int(theme_idx), "")
                if t_name in palette:
                    base = palette[t_name]
                    bri = float(getattr(color_obj, "brightness", 0.0) or 0.0)
                    if bri > 0:
                        return tuple(min(255, int(c + (255 - c) * bri)) for c in base)  # type: ignore[return-value]
                    if bri < 0:
                        return tuple(max(0, int(c * (1.0 + bri))) for c in base)  # type: ignore[return-value]
                    return base
    except Exception:
        pass
    return None


def _resolve_fill_color(fill_obj: Any, palette: dict[str, tuple[int, int, int]]) -> Optional[tuple[int, int, int]]:
    if fill_obj is None:
        return None
    try:
        ftype = getattr(fill_obj, "type", None)
        if ftype is None:
            return None
        f_int = int(ftype)
        if f_int == 1:  # SOLID
            return _resolve_color(fill_obj.fore_color, palette)
        if f_int == 3:  # GRADIENT
            stops = getattr(fill_obj, "gradient_stops", None)
            if stops:
                return _resolve_color(stops[0].color, palette)
    except Exception:
        pass
    return None


def _luminance(rgb: tuple[int, int, int]) -> float:
    return 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]


def _load_font(size_px: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    size = max(10, min(96, int(size_px)))
    candidates = (
        ["C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"]
        if bold
        else ["C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"]
    )
    for fp in candidates:
        if os.path.exists(fp):
            try:
                return ImageFont.truetype(fp, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: Any, max_w: int) -> list[str]:
    if max_w <= 12:
        return [text]
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    cur = words[0]
    for w in words[1:]:
        cand = cur + " " + w
        try:
            bbox = draw.textbbox((0, 0), cand, font=font)
            tw = bbox[2] - bbox[0]
        except Exception:
            tw = len(cand) * 8
        if tw <= max_w:
            cur = cand
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines


def _render_chart_png(shape: Any, w_px: int, h_px: int) -> Optional[Image.Image]:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        ch = shape.chart
        plot = ch.plots[0] if ch.plots else None
        if not plot or not plot.series:
            return None
        cats = [str(c.label)[:16] for c in (plot.categories or [])][:12]
        series = list(plot.series)[:4]
        if not cats:
            n_vals = len(list(series[0].values or []))
            cats = [f"C{i+1}" for i in range(n_vals)]
        dpi = 100
        fig, ax = plt.subplots(figsize=(max(2.6, w_px / dpi), max(1.8, h_px / dpi)), dpi=dpi)
        fig.patch.set_facecolor("#ffffff")
        ax.set_facecolor("#f8fafc")

        ctype_str = str(ch.chart_type).upper()
        colors = ["#2563eb", "#10b981", "#f59e0b", "#8b5cf6"]
        if "LINE" in ctype_str:
            for si, ser in enumerate(series):
                vals = [float(v) if v is not None else 0.0 for v in ser.values][: len(cats)]
                ax.plot(cats[: len(vals)], vals, marker="o", linewidth=2.2, label=str(ser.name or f"S{si+1}"), color=colors[si % len(colors)])
        elif "PIE" in ctype_str:
            vals = [max(0.0, float(v) if v is not None else 0.0) for v in series[0].values][: len(cats)]
            if sum(vals) > 0:
                ax.pie(vals, labels=cats[: len(vals)], autopct="%1.0f%%", textprops={"fontsize": 8})
        else:
            import numpy as np
            x = np.arange(len(cats))
            width = 0.72 / max(1, len(series))
            for si, ser in enumerate(series):
                vals = [float(v) if v is not None else 0.0 for v in ser.values][: len(cats)]
                offset = (si - (len(series) - 1) / 2) * width
                ax.bar(x + offset, vals, width=width * 0.9, label=str(ser.name or f"S{si+1}"), color=colors[si % len(colors)])
            ax.set_xticks(x)
            ax.set_xticklabels(cats, fontsize=8, rotation=12 if len(cats) > 5 else 0)

        if getattr(ch, "has_title", False) and ch.chart_title.has_text_frame:
            ax.set_title(ch.chart_title.text_frame.text.strip()[:60], fontsize=10, fontweight="bold", pad=6)
        if len(series) > 1 and "PIE" not in ctype_str:
            ax.legend(fontsize=7.5, frameon=False)
        ax.grid(axis="y", alpha=0.28)
        fig.tight_layout(pad=0.6)
        buf = io.BytesIO()
        fig.savefig(buf, format="PNG")
        plt.close(fig)
        buf.seek(0)
        return Image.open(buf).convert("RGBA").resize((max(40, w_px), max(30, h_px)), Image.Resampling.LANCZOS)
    except Exception:
        return None


def _draw_background(slide: Any, prs: Any, canvas: Image.Image, palette: dict[str, tuple[int, int, int]]) -> tuple[int, int, int]:
    draw = ImageDraw.Draw(canvas)
    w, h = canvas.size
    bg_rgb: Optional[tuple[int, int, int]] = None

    for owner in (slide, getattr(slide, "slide_layout", None), getattr(getattr(slide, "slide_layout", None), "slide_master", None)):
        if owner is None:
            continue
        try:
            bg = owner.background
            # Picture background check via XML blip
            sp_pr = getattr(bg, "_element", None)
            if sp_pr is not None:
                fill_col = _resolve_fill_color(bg.fill, palette)
                if fill_col is not None:
                    # Check gradient vs solid
                    try:
                        if int(bg.fill.type) == 3 and len(bg.fill.gradient_stops) >= 2:
                            c1 = _resolve_color(bg.fill.gradient_stops[0].color, palette) or fill_col
                            c2 = _resolve_color(bg.fill.gradient_stops[-1].color, palette) or fill_col
                            for y in range(h):
                                t = y / max(1, h - 1)
                                col = (
                                    int(c1[0] + (c2[0] - c1[0]) * t),
                                    int(c1[1] + (c2[1] - c1[1]) * t),
                                    int(c1[2] + (c2[2] - c1[2]) * t),
                                )
                                draw.line([(0, y), (w, y)], fill=col)
                            return c1
                    except Exception:
                        pass
                    bg_rgb = fill_col
                    break
        except Exception:
            continue

    if bg_rgb is None:
        bg_rgb = palette.get("bg1", (255, 255, 255))
    draw.rectangle([(0, 0), (w, h)], fill=bg_rgb)
    return bg_rgb


def _try_libreoffice_render(raw_bytes: bytes) -> tuple[dict[int, bytes], str]:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return {}, ""
    try:
        import pypdfium2 as pdfium  # type: ignore
    except Exception:
        return {}, ""

    out: dict[int, bytes] = {}
    with tempfile.TemporaryDirectory() as tmpdir:
        in_path = os.path.join(tmpdir, "input.pptx")
        with open(in_path, "wb") as f:
            f.write(raw_bytes)
        proc = subprocess.run(
            [soffice, "--headless", "--norestore", "--convert-to", "pdf", "--outdir", tmpdir, in_path],
            capture_output=True,
            timeout=45,
        )
        pdf_path = os.path.join(tmpdir, "input.pdf")
        if proc.returncode != 0 or not os.path.exists(pdf_path):
            return {}, ""
        pdf_doc = pdfium.PdfDocument(pdf_path)
        try:
            for idx in range(len(pdf_doc)):
                page = pdf_doc[idx]
                pw, _ = page.get_size()
                scale = max(1.5, 1280.0 / max(1.0, float(pw)))
                bmp = page.render(scale=scale)
                pil_img = bmp.to_pil().convert("RGB")
                buf = io.BytesIO()
                pil_img.save(buf, format="PNG")
                out[idx + 1] = buf.getvalue()
                page.close()
        finally:
            pdf_doc.close()
    return out, "libreoffice_pdfium"


def render_pptx_slides(raw_bytes: bytes) -> tuple[dict[int, bytes], dict[int, list[dict[str, Any]]], str]:
    """Render each PPTX slide to PNG and capture normalized shape bounding boxes.

    Returns:
        (slide_png_bytes_by_num, semantic_regions_by_num, renderer_used)
    """
    from pptx import Presentation
    prs = Presentation(io.BytesIO(raw_bytes))
    slide_w_emu = float(prs.slide_width or 12192000)
    slide_h_emu = float(prs.slide_height or 6858000)
    palette = _extract_theme_palette(prs)

    target_w = 1280
    target_h = max(480, min(1400, int(round(target_w * (slide_h_emu / max(1.0, slide_w_emu))))))
    sx = target_w / slide_w_emu
    sy = target_h / slide_h_emu

    lo_pngs, lo_mode = _try_libreoffice_render(raw_bytes)
    rendered_pngs: dict[int, bytes] = {}
    regions_by_slide: dict[int, list[dict[str, Any]]] = {}

    for slide_idx, slide in enumerate(prs.slides, 1):
        slide_regions: list[dict[str, Any]] = []
        canvas: Optional[Image.Image] = None
        draw: Optional[ImageDraw.ImageDraw] = None
        bg_rgb: tuple[int, int, int] = (255, 255, 255)
        if slide_idx not in lo_pngs:
            canvas = Image.new("RGBA", (target_w, target_h), (255, 255, 255, 255))
            bg_rgb = _draw_background(slide, prs, canvas, palette)
            draw = ImageDraw.Draw(canvas)

        def _walk_and_render(shapes_iter: Any, off_x: float = 0.0, off_y: float = 0.0, scale_x: float = 1.0, scale_y: float = 1.0) -> None:
            for sh in shapes_iter:
                stype = int(getattr(sh, "shape_type", 0) or 0)
                sh_left = off_x + float(getattr(sh, "left", 0) or 0) * scale_x
                sh_top = off_y + float(getattr(sh, "top", 0) or 0) * scale_y
                sh_w = max(1.0, float(getattr(sh, "width", 0) or 0) * scale_x)
                sh_h = max(1.0, float(getattr(sh, "height", 0) or 0) * scale_y)

                if stype == 6 and hasattr(sh, "shapes"):
                    # GroupShape: map child coordinates via grpSpPr chOff / chExt when available
                    ch_ox, ch_oy, ch_sx, ch_sy = sh_left, sh_top, scale_x, scale_y
                    sub_texts: list[str] = []
                    try:
                        xfrm = sh._element.find(f".//{_DRAWING_NS}xfrm")
                        if xfrm is not None:
                            ch_off = xfrm.find(f"{_DRAWING_NS}chOff")
                            ch_ext = xfrm.find(f"{_DRAWING_NS}chExt")
                            if ch_off is not None and ch_ext is not None:
                                cx0 = float(ch_off.attrib.get("x", 0))
                                cy0 = float(ch_off.attrib.get("y", 0))
                                cw = max(1.0, float(ch_ext.attrib.get("cx", sh_w)))
                                ch = max(1.0, float(ch_ext.attrib.get("cy", sh_h)))
                                ch_sx = sh_w / cw
                                ch_sy = sh_h / ch
                                ch_ox = sh_left - cx0 * ch_sx
                                ch_oy = sh_top - cy0 * ch_sy
                    except Exception:
                        pass
                    _walk_and_render(sh.shapes, ch_ox, ch_oy, ch_sx, ch_sy)
                    for sub in sh.shapes:
                        if getattr(sub, "has_text_frame", False):
                            st = sub.text_frame.text.strip()
                            if st:
                                sub_texts.append(st[:80])
                    if sh_w > 300000 and sh_h > 300000:
                        slide_regions.append(
                            {
                                "element_id": f"sl_{slide_idx:02d}_grp{len(slide_regions)+1}",
                                "kind": "diagram",
                                "label": " / ".join(sub_texts[:3]) or f"Diagram Group {len(slide_regions)+1}",
                                "text": " ".join(sub_texts),
                                "bbox": {
                                    "x0": round(max(0.0, min(1.0, sh_left / slide_w_emu)), 4),
                                    "y0": round(max(0.0, min(1.0, sh_top / slide_h_emu)), 4),
                                    "x1": round(max(0.0, min(1.0, (sh_left + sh_w) / slide_w_emu)), 4),
                                    "y1": round(max(0.0, min(1.0, (sh_top + sh_h) / slide_h_emu)), 4),
                                },
                            }
                        )
                    continue

                px0 = int(round(sh_left * sx))
                py0 = int(round(sh_top * sy))
                pw_px = max(2, int(round(sh_w * sx)))
                ph_px = max(2, int(round(sh_h * sy)))
                px1 = min(target_w, px0 + pw_px)
                py1 = min(target_h, py0 + ph_px)
                bbox_norm = {
                    "x0": round(max(0.0, min(1.0, sh_left / slide_w_emu)), 4),
                    "y0": round(max(0.0, min(1.0, sh_top / slide_h_emu)), 4),
                    "x1": round(max(0.0, min(1.0, (sh_left + sh_w) / slide_w_emu)), 4),
                    "y1": round(max(0.0, min(1.0, (sh_top + sh_h) / slide_h_emu)), 4),
                }

                # Picture
                if stype == 13:
                    slide_regions.append(
                        {
                            "element_id": f"sl_{slide_idx:02d}_pic{len(slide_regions)+1}",
                            "kind": "image",
                            "label": getattr(sh, "name", "") or f"Image on Slide {slide_idx}",
                            "text": getattr(sh, "name", "") or "diagram figure picture image",
                            "bbox": bbox_norm,
                        }
                    )
                    if canvas is not None:
                        try:
                            im = Image.open(io.BytesIO(sh.image.blob)).convert("RGBA")
                            im = im.resize((max(2, pw_px), max(2, ph_px)), Image.Resampling.LANCZOS)
                            canvas.alpha_composite(im, (max(0, px0), max(0, py0)))
                        except Exception:
                            pass
                    continue

                # Chart
                if getattr(sh, "has_chart", False):
                    ch_title = ""
                    try:
                        if getattr(sh.chart, "has_title", False):
                            ch_title = sh.chart.chart_title.text_frame.text.strip()
                    except Exception:
                        pass
                    slide_regions.append(
                        {
                            "element_id": f"sl_{slide_idx:02d}_chart{len(slide_regions)+1}",
                            "kind": "chart",
                            "label": ch_title or f"Chart on Slide {slide_idx}",
                            "text": f"chart graph {ch_title}",
                            "bbox": bbox_norm,
                        }
                    )
                    if canvas is not None:
                        ch_img = _render_chart_png(sh, pw_px, ph_px)
                        if ch_img is not None:
                            canvas.alpha_composite(ch_img, (max(0, px0), max(0, py0)))
                    continue

                # Table
                if getattr(sh, "has_table", False):
                    rows_txt = [[c.text.strip() for c in r.cells] for r in sh.table.rows]
                    slide_regions.append(
                        {
                            "element_id": f"sl_{slide_idx:02d}_tbl{len(slide_regions)+1}",
                            "kind": "table",
                            "label": "Table: " + (" | ".join(rows_txt[0][:4]) if rows_txt else f"Slide {slide_idx}"),
                            "text": " ".join(" ".join(r) for r in rows_txt[:6]),
                            "bbox": bbox_norm,
                        }
                    )
                    if canvas is not None and draw is not None and rows_txt:
                        nrows = max(1, len(rows_txt))
                        ncols = max(1, len(rows_txt[0]))
                        cw = max(12, pw_px / ncols)
                        ch_row = max(16, ph_px / nrows)
                        t_font = _load_font(min(16, int(ch_row * 0.42)), bold=False)
                        h_font = _load_font(min(17, int(ch_row * 0.45)), bold=True)
                        for ri, row_cells in enumerate(rows_txt):
                            for ci, val in enumerate(row_cells):
                                cx0 = int(round(px0 + ci * cw))
                                cy0 = int(round(py0 + ri * ch_row))
                                cx1 = int(round(px0 + (ci + 1) * cw))
                                cy1 = int(round(py0 + (ri + 1) * ch_row))
                                cell_bg = (30, 64, 124) if ri == 0 else ((241, 245, 249) if ri % 2 == 1 else (255, 255, 255))
                                txt_col = (255, 255, 255) if ri == 0 else (15, 23, 42)
                                draw.rectangle([(cx0, cy0), (cx1, cy1)], fill=cell_bg, outline=(148, 163, 184), width=1)
                                lines = _wrap_text(draw, val[:120], h_font if ri == 0 else t_font, int(cw - 8))
                                if lines:
                                    draw.text((cx0 + 5, cy0 + 4), "\n".join(lines[:2]), fill=txt_col, font=h_font if ri == 0 else t_font)
                    continue

                # AutoShape / Line / TextBox
                fill_rgb = None
                try:
                    fill_rgb = _resolve_fill_color(getattr(sh, "fill", None), palette)
                except Exception:
                    fill_rgb = None
                line_rgb: Optional[tuple[int, int, int]] = None
                try:
                    ln = getattr(sh, "line", None)
                    if ln is not None and getattr(ln, "fill", None) is not None and int(ln.fill.type or 0) == 1:
                        line_rgb = _resolve_color(ln.color, palette)
                except Exception:
                    pass

                as_name = ""
                if stype == 1:
                    try:
                        as_name = str(sh.auto_shape_type).upper()
                    except Exception:
                        as_name = ""

                if canvas is not None and draw is not None:
                    if stype == 9 or "CONNECTOR" in as_name:
                        lcol = line_rgb or palette.get("accent1", (37, 99, 235))
                        draw.line([(px0, py0), (px1, py1)], fill=lcol, width=3)
                    elif fill_rgb is not None or line_rgb is not None:
                        if "OVAL" in as_name or "CIRCLE" in as_name:
                            draw.ellipse([(px0, py0), (px1, py1)], fill=fill_rgb, outline=line_rgb, width=2 if line_rgb else 0)
                        elif "ROUNDED" in as_name:
                            draw.rounded_rectangle([(px0, py0), (px1, py1)], radius=max(6, min(18, min(pw_px, ph_px) // 6)), fill=fill_rgb, outline=line_rgb, width=2 if line_rgb else 0)
                        elif "RIGHT_ARROW" in as_name:
                            ym = (py0 + py1) // 2
                            x_stem = px0 + int(pw_px * 0.62)
                            pts = [(px0, py0 + int(ph_px * 0.25)), (x_stem, py0 + int(ph_px * 0.25)), (x_stem, py0), (px1, ym), (x_stem, py1), (x_stem, py1 - int(ph_px * 0.25)), (px0, py1 - int(ph_px * 0.25))]
                            draw.polygon(pts, fill=fill_rgb, outline=line_rgb)
                        else:
                            draw.rectangle([(px0, py0), (px1, py1)], fill=fill_rgb, outline=line_rgb, width=2 if line_rgb else 0)

                if getattr(sh, "has_text_frame", False):
                    raw_text = sh.text_frame.text.strip()
                    if raw_text:
                        is_title = False
                        try:
                            if getattr(sh, "is_placeholder", False):
                                ptype = str(sh.placeholder_format.type).upper()
                                is_title = "TITLE" in ptype
                        except Exception:
                            pass
                        slide_regions.append(
                            {
                                "element_id": f"sl_{slide_idx:02d}_{'heading' if is_title else 'txt' + str(len(slide_regions)+1)}",
                                "kind": "heading" if is_title else "bullet",
                                "label": raw_text[:80],
                                "text": raw_text[:400],
                                "bbox": bbox_norm,
                            }
                        )
                        if canvas is not None and draw is not None:
                            local_bg = fill_rgb or bg_rgb
                            default_fg = (248, 250, 252) if _luminance(local_bg) < 125 else (23, 32, 51)
                            cur_y = py0 + 6
                            for p_idx, para in enumerate(sh.text_frame.paragraphs):
                                p_txt = para.text.strip()
                                if not p_txt:
                                    cur_y += 10
                                    continue
                                f_pt = None
                                is_bold = bool(getattr(para.font, "bold", False)) or is_title
                                p_col: Optional[tuple[int, int, int]] = None
                                try:
                                    if para.font.size:
                                        f_pt = para.font.size.pt
                                    p_col = _resolve_color(para.font.color, palette)
                                    for run in para.runs:
                                        if run.font.size and f_pt is None:
                                            f_pt = run.font.size.pt
                                        if run.font.bold:
                                            is_bold = True
                                        if p_col is None:
                                            p_col = _resolve_color(run.font.color, palette)
                                except Exception:
                                    pass
                                if f_pt is None:
                                    f_pt = 28 if is_title else (18 if p_idx == 0 else 16)
                                px_font_sz = int(round(f_pt * (target_w / 720.0) * 1.15))
                                font = _load_font(px_font_sz, bold=is_bold)
                                # Sample rendered canvas behind transparent textbox so white text on dark header bar is never darkened
                                if fill_rgb is None and canvas is not None:
                                    try:
                                        smp_x = max(0, min(canvas.width - 1, (px0 + px1) // 2))
                                        smp_y = max(0, min(canvas.height - 1, (py0 + py1) // 2))
                                        sampled = canvas.getpixel((smp_x, smp_y))[:3]
                                        local_bg = sampled
                                        default_fg = (248, 250, 252) if _luminance(local_bg) < 125 else (23, 32, 51)
                                    except Exception:
                                        pass
                                fg = p_col or default_fg
                                # Guard unreadable same-on-same text
                                if abs(_luminance(fg) - _luminance(local_bg)) < 45:
                                    fg = default_fg

                                level = int(getattr(para, "level", 0) or 0)
                                has_lead_bullet = p_txt.startswith(("•", "◦", "▪", "-", "–", "*", "✓", "→"))
                                prefix = "• " if (not is_title and not has_lead_bullet and (level > 0 or len(sh.text_frame.paragraphs) > 1)) else ""
                                indent = level * 18
                                wrapped = _wrap_text(draw, prefix + p_txt, font, max(24, pw_px - 14 - indent))
                                line_h = max(14, int(px_font_sz * 1.28))
                                for ln in wrapped:
                                    if cur_y + line_h > py1 + 12:
                                        break
                                    align_str = str(getattr(para, "alignment", "") or "").upper()
                                    try:
                                        tb = draw.textbbox((0, 0), ln, font=font)
                                        lw = tb[2] - tb[0]
                                    except Exception:
                                        lw = len(ln) * 8
                                    tx_x = px0 + 8 + indent
                                    if "CENTER" in align_str:
                                        tx_x = px0 + max(4, (pw_px - lw) // 2)
                                    elif "RIGHT" in align_str:
                                        tx_x = max(px0 + 4, px1 - lw - 8)
                                    draw.text((tx_x, cur_y), ln, fill=fg, font=font)
                                    cur_y += line_h
                                cur_y += 4

        _walk_and_render(slide.shapes)

        if slide_idx in lo_pngs:
            rendered_pngs[slide_idx] = lo_pngs[slide_idx]
        elif canvas is not None:
            buf = io.BytesIO()
            canvas.convert("RGB").save(buf, format="PNG")
            rendered_pngs[slide_idx] = buf.getvalue()

        regions_by_slide[slide_idx] = slide_regions

    return rendered_pngs, regions_by_slide, (lo_mode or "ooxml_pillow_matplotlib")
