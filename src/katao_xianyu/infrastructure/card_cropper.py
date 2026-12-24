"""Card-face crop: keep the whole card, drop seller mat and edge ink.

A near-miss aspect is left slightly loose (宁可多留一点边). A box that is not
close to 2.5:3.5 in either orientation is refused for manual review instead of
being sliced into a fake card ratio. Translucent CardHobby type across the
middle of the print is not inpainted — that eats real ink.
"""

from __future__ import annotations

import logging
import math
import os
import tempfile
from pathlib import Path

import cv2
import numpy as np
import requests

log = logging.getLogger(__name__)

# Standard sports card ≈ 2.5" × 3.5" (portrait width/height).
_CARD_ASPECT = 2.5 / 3.5  # ≈ 0.714
_ASPECT_TOL = 0.22
# Final gate. Wider than this is a failed quad/rotation, not a card to upload.
_ASPECT_REJECT = 0.12
# Bottom strip: white ink on dark mat → seller logo like 「拔脚怒射」.
# (Pure white card panels, e.g. Impeccable签名区, must not trip this.)
_WATERMARK_MAT_SCORE_MAX = 0.18
# Reject high-sat "islands" (e.g. Futera Unique patch window) that are not the card.
_MIN_SAT_AREA_RATIO = 0.18
# Final crop must cover enough of the source; ~7% = middle-of-card failure mode.
_MIN_FINAL_AREA_RATIO = 0.16


class CardCropError(RuntimeError):
    pass


def _order_corners(pts: np.ndarray) -> np.ndarray:
    """Return corners in order: tl, tr, br, bl."""
    rect = np.zeros((4, 2), dtype="float32")
    s = pts.sum(axis=1)
    rect[0] = pts[np.argmin(s)]
    rect[2] = pts[np.argmax(s)]
    diff = np.diff(pts, axis=1)
    rect[1] = pts[np.argmin(diff)]
    rect[3] = pts[np.argmax(diff)]
    return rect


def _warp_card(image: np.ndarray, approx: np.ndarray) -> np.ndarray:
    pts = approx.reshape(4, 2).astype("float32")
    rect = _order_corners(pts)
    (tl, tr, br, bl) = rect
    width_a = np.linalg.norm(br - bl)
    width_b = np.linalg.norm(tr - tl)
    max_w = max(int(width_a), int(width_b), 1)
    height_a = np.linalg.norm(tr - br)
    height_b = np.linalg.norm(tl - bl)
    max_h = max(int(height_a), int(height_b), 1)
    dst = np.array(
        [[0, 0], [max_w - 1, 0], [max_w - 1, max_h - 1], [0, max_h - 1]],
        dtype="float32",
    )
    matrix = cv2.getPerspectiveTransform(rect, dst)
    return cv2.warpPerspective(image, matrix, (max_w, max_h))


def _axis_aligned_crop(image: np.ndarray, contour: np.ndarray) -> np.ndarray:
    x, y, w, h = cv2.boundingRect(contour)
    h_img, w_img = image.shape[:2]
    pad = 2
    x0 = max(0, x - pad)
    y0 = max(0, y - pad)
    x1 = min(w_img, x + w + pad)
    y1 = min(h_img, y + h + pad)
    return image[y0:y1, x0:x1]


def _aspect_ok(width: float, height: float) -> bool:
    if height <= 1 or width <= 1:
        return False
    aspect = width / height
    portrait = abs(aspect - _CARD_ASPECT) <= _ASPECT_TOL
    landscape = abs(aspect - (1.0 / _CARD_ASPECT)) <= _ASPECT_TOL * (1.0 / _CARD_ASPECT)
    return portrait or landscape


def _aspect_score(width: float, height: float) -> float:
    """0 = perfect 2.5:3.5 card ratio (symmetric for portrait and landscape)."""
    if height <= 1 or width <= 1:
        return 9.0
    aspect = width / float(height)
    return (
        min(
            abs(math.log(aspect / _CARD_ASPECT)),
            abs(math.log(aspect * _CARD_ASPECT)),
        )
        * _CARD_ASPECT
    )


def _is_portrait(img: np.ndarray) -> bool:
    h, w = img.shape[:2]
    return h >= w


def _normalize_card_orientation(
    crop: np.ndarray, *, source_shape: tuple[int, int] | None = None
) -> np.ndarray:
    """Never flip portrait→landscape; rotate landscape→portrait only when needed.

    Portrait/square sources (after EXIF) already hold upright cards — including
    true landscape designs like Ferran. Rotating those landscape boxes makes
    the content sideways. Only rotate when the *source photo* itself is
    landscape (sideways phone shot without usable EXIF).
    """
    h, w = crop.shape[:2]
    if min(h, w) < 16:
        return crop
    # Already portrait: do not silently turn into landscape.
    if h >= w * 0.95:
        return crop
    if source_shape is not None:
        sh, sw = source_shape
        if sh >= sw * 0.95:
            return crop

    keep_wm = watermark_mat_score(crop)
    best = crop
    best_wm = keep_wm
    for flag in (cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_90_COUNTERCLOCKWISE):
        rotated = cv2.rotate(crop, flag)
        if not _is_portrait(rotated):
            continue
        wm = watermark_mat_score(rotated)
        if wm + 0.03 < best_wm or (abs(wm - best_wm) <= 0.02 and best is crop):
            best = rotated
            best_wm = wm
    return best


def _match_cached_orientation(new_crop: np.ndarray, cached: np.ndarray) -> np.ndarray:
    """When re-cropping, prefer the orientation class of the human-accepted cache.

    Rotate content (not just the frame) via 90° turns; if still mismatched, abort
    so we never upload a sideways card inside a portrait JPEG.
    """
    if _is_portrait(new_crop) == _is_portrait(cached):
        return new_crop
    candidates = []
    for flag in (cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_90_COUNTERCLOCKWISE):
        rotated = cv2.rotate(new_crop, flag)
        if _is_portrait(rotated) == _is_portrait(cached):
            candidates.append(rotated)
    if not candidates:
        raise CardCropError(
            "re-crop flipped orientation vs cached crop "
            f"(cached={'portrait' if _is_portrait(cached) else 'landscape'}, "
            f"new={'portrait' if _is_portrait(new_crop) else 'landscape'}); "
            "abort upload — restore cache or crop manually"
        )
    # Among aspect-matching rotations, pick the cleaner mat.
    return min(candidates, key=watermark_mat_score)


def _locate_view_in_source(
    crop: np.ndarray, source: np.ndarray
) -> tuple[int, int, int, int] | None:
    """Recover exact (x, y, w, h) in O(1) when `crop` is a NumPy view of `source`."""
    if not np.shares_memory(crop, source):
        return None
    if crop.strides != source.strides or crop.dtype != source.dtype:
        return None
    offset = (
        int(crop.__array_interface__["data"][0])
        - int(source.__array_interface__["data"][0])
    )
    row_stride, col_stride = int(source.strides[0]), int(source.strides[1])
    if offset < 0 or row_stride <= 0 or col_stride <= 0:
        return None
    y, rem = divmod(offset, row_stride)
    if rem % col_stride != 0:
        return None
    x = rem // col_stride
    ch, cw = crop.shape[:2]
    sh, sw = source.shape[:2]
    if x < 0 or y < 0 or x + cw > sw or y + ch > sh:
        return None
    return x, y, cw, ch


def _expand_crop_from_source(
    crop: np.ndarray, source: np.ndarray, *, pad_frac: float = 0.04
) -> np.ndarray:
    """Pad using real source pixels (not edge replicate) so serial digits stay intact."""
    ch, cw = crop.shape[:2]
    sh, sw = source.shape[:2]
    if ch + 4 >= sh or cw + 4 >= sw or ch < 16 or cw < 16:
        return crop
    box = _locate_view_in_source(crop, source)
    if box is not None:
        x, y, cw, ch = box
    else:
        try:
            result = cv2.matchTemplate(source, crop, cv2.TM_CCOEFF_NORMED)
        except cv2.error:
            return crop
        _min_val, max_val, _min_loc, max_loc = cv2.minMaxLoc(result)
        if max_val < 0.55:
            return crop
        x, y = max_loc
    pad_x = max(4, int(round(cw * pad_frac)))
    pad_y = max(4, int(round(ch * pad_frac)))
    x0 = max(0, x - pad_x)
    y0 = max(0, y - pad_y)
    x1 = min(sw, x + cw + pad_x)
    y1 = min(sh, y + ch + pad_y)
    return source[y0:y1, x0:x1]


def _trim_to_card_aspect(crop: np.ndarray) -> np.ndarray:
    """Trim excess strip toward 2.5:3.5 — portrait or landscape, matching orientation.

    Not used on the upload path: slicing to the ratio cuts off names and borders.
    Kept so callers and tests can still target the helper.
    """
    h, w = crop.shape[:2]
    if h < 32 or w < 32:
        return crop
    aspect = w / float(h)
    # Match the nearer standard orientation; do not force landscape → portrait.
    target = _CARD_ASPECT if aspect <= 1.0 else (1.0 / _CARD_ASPECT)
    if abs(aspect - target) < 0.05:
        return crop
    if aspect < target:
        # Too tall for target → keep the most saturated vertical band.
        new_h = max(32, int(round(w / target)))
        if new_h >= h:
            return crop
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        sat = hsv[:, :, 1].astype(np.float32)
        row_energy = sat.mean(axis=1)
        best_y, best_score = 0, -1.0
        step = max(1, (h - new_h) // 40 or 1)
        for y0 in range(0, h - new_h + 1, step):
            score = float(row_energy[y0 : y0 + new_h].mean())
            if score > best_score:
                best_score = score
                best_y = y0
        return crop[best_y : best_y + new_h, :]
    # Too wide for target → keep the most saturated horizontal band.
    new_w = max(32, int(round(h * target)))
    if new_w >= w:
        return crop
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    sat = hsv[:, :, 1].astype(np.float32)
    col_energy = sat.mean(axis=0)
    best_x, best_score = 0, -1.0
    step = max(1, (w - new_w) // 40 or 1)
    for x0 in range(0, w - new_w + 1, step):
        score = float(col_energy[x0 : x0 + new_w].mean())
        if score > best_score:
            best_score = score
            best_x = x0
    return crop[:, best_x : best_x + new_w]


def watermark_white_ratio(image_bgr: np.ndarray, *, y0_frac: float = 0.72) -> float:
    """Fraction of bright low-sat pixels in the lower band (legacy helper / tests)."""
    white, _dark, _score = _bottom_white_dark(image_bgr, y0_frac=y0_frac)
    return white


def watermark_mat_score(image_bgr: np.ndarray, *, y0_frac: float = 0.72) -> float:
    """Seller-logo score: white ink co-occurring with dark mat in the lower band."""
    _white, _dark, score = _bottom_white_dark(image_bgr, y0_frac=y0_frac)
    return score


def _bottom_white_dark(
    image_bgr: np.ndarray, *, y0_frac: float = 0.72
) -> tuple[float, float, float]:
    if image_bgr is None or image_bgr.size == 0:
        return 1.0, 1.0, 1.0
    h = image_bgr.shape[0]
    bottom = image_bgr[int(h * y0_frac) :, :]
    if bottom.size == 0:
        return 0.0, 0.0, 0.0
    hsv = cv2.cvtColor(bottom, cv2.COLOR_BGR2HSV)
    white = (hsv[:, :, 2] > 190) & (hsv[:, :, 1] < 50)
    dark = hsv[:, :, 2] < 50
    w = float(white.mean())
    d = float(dark.mean())
    # True co-occurrence of white ink + dark mat: pure white/silver card panels
    # (d ≈ 0) stay well below threshold, while seller logos on dark mat score high.
    return w, d, w * (0.2 + 1.4 * d)


def _crop_via_saturation_projection(image_bgr: np.ndarray) -> np.ndarray | None:
    """Colorful card on dark mat: project saturation energy to a tight bbox."""
    h, w = image_bgr.shape[:2]
    hsv = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2HSV)
    sat = hsv[:, :, 1].astype(np.float32) / 255.0
    val = hsv[:, :, 2].astype(np.float32)
    # Color energy. White/silver stock is picked up by the card mask instead;
    # boosting bright pixels here also swallows seller calligraphy above the card.
    score = sat * np.clip((val - 25.0) / 190.0, 0.0, 1.0)

    def _span(energy: np.ndarray, thr_frac: float) -> tuple[int, int] | None:
        if energy.size == 0 or float(energy.max()) < 1e-6:
            return None
        kernel = max(9, energy.size // 64 | 1)
        smooth = np.convolve(energy, np.ones(kernel) / kernel, mode="same")
        thr = max(0.03, float(smooth.max()) * thr_frac)
        on = np.where(smooth >= thr)[0]
        if on.size < 8:
            return None
        return int(on[0]), int(on[-1]) + 1

    # Lower threshold so white/silver borders stay inside the span.
    # Mat and seller ink that come along are peeled after the box is chosen.
    row_span = _span(score.mean(axis=1), 0.26)
    col_span = _span(score.mean(axis=0), 0.26)
    if row_span is None or col_span is None:
        return None
    y0, y1 = row_span
    x0, x1 = col_span
    bw, bh = x1 - x0, y1 - y0
    area_ratio = (bw * bh) / float(h * w)
    # Patch windows / jersey color blobs are colorful but tiny vs the real card.
    # Near-full-frame spans are usually mat fused to the card; peel may still
    # recover them, so only drop the ones that are essentially the whole photo.
    if area_ratio < _MIN_SAT_AREA_RATIO or area_ratio > 0.92:
        return None
    if not _aspect_ok(bw, bh) and _aspect_score(bw, bh) > 0.35:
        # Still accept if close after trim
        if _aspect_score(bw, bh) > 0.55:
            return None
    # Small source-pixel margin so a slightly shy span does not shave the edge.
    pad_x = max(4, int(round(bw * 0.02)))
    pad_y = max(4, int(round(bh * 0.02)))
    x0 = max(0, x0 - pad_x)
    y0 = max(0, y0 - pad_y)
    x1 = min(w, x1 + pad_x)
    y1 = min(h, y1 + pad_y)
    return image_bgr[y0:y1, x0:x1]


def _crop_via_edges(image_bgr: np.ndarray) -> np.ndarray | None:
    h, w = image_bgr.shape[:2]
    area_img = float(h * w)
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blur, 50, 150)
    edges = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=1)
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None

    center = np.array([w / 2.0, h / 2.0])
    candidates: list[tuple[float, np.ndarray, bool]] = []

    for contour in contours:
        area = cv2.contourArea(contour)
        ratio = area / area_img
        # Reject near-full-frame blobs (card+watermark fused). Bounding-rect
        # area also checked — contour area alone missed Ramos/Ferran loose boxes.
        if ratio < 0.12 or ratio > 0.65:
            continue
        peri = cv2.arcLength(contour, True)
        approx = cv2.approxPolyDP(contour, 0.02 * peri, True)
        x, y, bw, bh = cv2.boundingRect(contour)
        if bw < 1 or bh < 1:
            continue
        bbox_ratio = (bw * bh) / area_img
        if bbox_ratio > 0.72:
            continue
        if not _aspect_ok(bw, bh):
            continue
        m = cv2.moments(contour)
        if m["m00"] == 0:
            continue
        cx = m["m10"] / m["m00"]
        cy = m["m01"] / m["m00"]
        dist = np.linalg.norm(np.array([cx, cy]) - center) / max(w, h)
        aspect_pen = _aspect_score(bw, bh)
        # Preview the axis-aligned crop: penalize seller logo on dark mat under the card.
        preview = image_bgr[y : y + bh, x : x + bw]
        wm = watermark_mat_score(preview)
        # Stronger watermark penalty so loose boxes that swallow mat logos lose.
        if wm <= _WATERMARK_MAT_SCORE_MAX:
            wm_pen = 1.2 * wm
        else:
            wm_pen = 3.5 * wm
        # Prefer tighter boxes; penalize fat bounding rects.
        score = (
            ratio
            - 0.35 * dist
            - 0.8 * aspect_pen
            - wm_pen
            - 0.35 * max(0.0, bbox_ratio - 0.45)
        )
        is_quad = len(approx) == 4 and cv2.isContourConvex(approx)
        if is_quad:
            score += 0.08
        candidates.append((score, approx if is_quad else contour, is_quad))

    if not candidates:
        return None
    candidates.sort(key=lambda t: t[0], reverse=True)
    _score, shape, is_quad = candidates[0]
    if is_quad:
        return _warp_card(image_bgr, shape)
    return _axis_aligned_crop(image_bgr, shape)


def _source_background(image_bgr: np.ndarray) -> tuple[np.ndarray, bool]:
    """Median corner color, and whether that corner is colored cloth (not dark leather)."""
    h, w = image_bgr.shape[:2]
    m = max(8, int(min(h, w) * 0.05))
    patches = (
        image_bgr[:m, :m],
        image_bgr[:m, -m:],
        image_bgr[-m:, :m],
        image_bgr[-m:, -m:],
    )
    best_std = None
    bg = np.zeros(3, dtype=np.float32)
    for patch in patches:
        std = float(patch.astype(np.float32).std())
        med = np.median(patch.reshape(-1, 3), axis=0).astype(np.float32)
        if best_std is None or std < best_std:
            best_std = std
            bg = med
    px = np.uint8([[np.clip(bg, 0, 255).astype(np.uint8)]])
    hsv = cv2.cvtColor(px, cv2.COLOR_BGR2HSV)[0, 0]
    colored = int(hsv[1]) > 35 and int(hsv[2]) > 50
    return bg, colored


def _inner_span(arr: np.ndarray) -> np.ndarray:
    """Drop the ends of a strip so the other edge's mat does not poison this one."""
    if arr.ndim == 1:
        n = arr.shape[0]
        a, b = int(n * 0.15), max(int(n * 0.85), int(n * 0.15) + 1)
        return arr[a:b] if b - a >= 8 else arr
    height, width = arr.shape[:2]
    if width >= height:
        a, b = int(width * 0.12), max(int(width * 0.88), int(width * 0.12) + 1)
        return arr[:, a:b] if b - a >= 8 else arr
    a, b = int(height * 0.15), max(int(height * 0.85), int(height * 0.15) + 1)
    return arr[a:b, :] if b - a >= 8 else arr


def _strip_is_exterior(vv: np.ndarray, ss: np.ndarray) -> bool:
    """Dark cloth or white seller-ink with black gaps. Not a solid card edge."""
    if vv.size == 0:
        return False
    vv = _inner_span(vv)
    ss = _inner_span(ss)
    if vv.size == 0:
        return False
    # Require V > 65 for colorfulness so dark blue-gray leather mats (V ≈ 40..60,
    # inflated HSV S) are not mistaken for colorful card print.
    sat = float(((ss > 40) & (vv > 65)).mean())
    if sat >= 0.18:
        return False
    p10 = float(np.percentile(vv, 10))
    dark = float((vv < 70).mean())
    white = float(((vv > 170) & (ss < 80)).mean())
    # p10 stays low when black mat shows through graffiti strokes.
    # A solid white/silver border has a high p10 and is kept.
    return p10 < 78 and (dark > 0.08 or white > 0.12)


def _strip_matches_colored_bg(
    strip_bgr: np.ndarray, bg_bgr: np.ndarray | None, bg_colored: bool
) -> bool:
    if not bg_colored or bg_bgr is None or strip_bgr.size == 0:
        return False
    med = np.median(strip_bgr.reshape(-1, 3), axis=0).astype(np.float32)
    dist = float(np.linalg.norm(med - bg_bgr))
    gray = cv2.cvtColor(strip_bgr, cv2.COLOR_BGR2GRAY)
    return dist < 28.0 and float(gray.std()) < 42.0


def _peel_exterior_borders(
    crop: np.ndarray,
    *,
    bg_bgr: np.ndarray | None = None,
    bg_colored: bool = False,
) -> np.ndarray:
    """Drop mat / seller-ink strips outside the card, then keep a few pixels of margin."""
    h, w = crop.shape[:2]
    if h < 64 or w < 64:
        return crop
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    s, v = hsv[:, :, 1], hsv[:, :, 2]

    def rows_bad(a: int, b: int, x0: int, x1: int) -> bool:
        a = max(0, min(h, a))
        b = max(a + 1, min(h, b))
        if x1 <= x0:
            return False
        if _strip_is_exterior(v[a:b, x0:x1], s[a:b, x0:x1]):
            return True
        return _strip_matches_colored_bg(crop[a:b, x0:x1], bg_bgr, bg_colored)

    def cols_bad(a: int, b: int, y0: int, y1: int) -> bool:
        a = max(0, min(w, a))
        b = max(a + 1, min(w, b))
        if y1 <= y0:
            return False
        if _strip_is_exterior(v[y0:y1, a:b], s[y0:y1, a:b]):
            return True
        return _strip_matches_colored_bg(crop[y0:y1, a:b], bg_bgr, bg_colored)

    sample = max(1, h // 36)
    flags = [rows_bad(i, min(h, i + 1), 0, w) for i in range(0, h, sample)]
    # Flat crops (and the watermark-bypass unit stub) have no card/mat boundary.
    if flags and (sum(flags) / len(flags)) > 0.72:
        return crop

    y0, y1, x0, x1 = 0, h, 0, w
    step = max(2, min(h, w) // 160)
    min_h = max(32, int(h * 0.55))
    min_w = max(32, int(w * 0.55))
    for _ in range(120):
        if y1 - y0 <= min_h or not rows_bad(y0, y0 + step, x0, x1):
            break
        y0 += step
    for _ in range(120):
        if y1 - y0 <= min_h or not rows_bad(y1 - step, y1, x0, x1):
            break
        y1 -= step
    for _ in range(120):
        if x1 - x0 <= min_w or not cols_bad(x0, x0 + step, y0, y1):
            break
        x0 += step
    for _ in range(120):
        if x1 - x0 <= min_w or not cols_bad(x1 - step, x1, y0, y1):
            break
        x1 -= step
    # 宁可多留一点边, but do not put colored cloth or white ink back.
    slack = max(3, int(round(0.008 * min(max(1, y1 - y0), max(1, x1 - x0)))))

    def _safe_restore_rows(a: int, b: int) -> bool:
        return not rows_bad(a, b, x0, x1)

    def _safe_restore_cols(a: int, b: int) -> bool:
        return not cols_bad(a, b, y0, y1)

    if y0 > 0 and _safe_restore_rows(max(0, y0 - slack), y0):
        y0 = max(0, y0 - slack)
    if y1 < h and _safe_restore_rows(y1, min(h, y1 + slack)):
        y1 = min(h, y1 + slack)
    if x0 > 0 and _safe_restore_cols(max(0, x0 - slack), x0):
        x0 = max(0, x0 - slack)
    if x1 < w and _safe_restore_cols(x1, min(w, x1 + slack)):
        x1 = min(w, x1 + slack)
    peeled = crop[y0:y1, x0:x1]
    if min(peeled.shape[:2]) < 32:
        return crop
    return peeled


def _border_exterior_fraction(crop: np.ndarray) -> float:
    """How deep mat/seller-ink still runs in from the rim, as a fraction of the side.

    A few pixels of dark margin are intentional. Only a thick run counts.
    """
    h, w = crop.shape[:2]
    if h < 16 or w < 16:
        return 1.0
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    s, v = hsv[:, :, 1], hsv[:, :, 2]

    def run_rows(indexes: range) -> int:
        n = 0
        for i in indexes:
            if not _strip_is_exterior(v[i : i + 1, :], s[i : i + 1, :]):
                break
            n += 1
        return n

    def run_cols(indexes: range) -> int:
        n = 0
        for i in indexes:
            if not _strip_is_exterior(v[:, i : i + 1], s[:, i : i + 1]):
                break
            n += 1
        return n

    top = run_rows(range(0, h)) / float(h)
    bottom = run_rows(range(h - 1, -1, -1)) / float(h)
    left = run_cols(range(0, w)) / float(w)
    right = run_cols(range(w - 1, -1, -1)) / float(w)
    return float(max(top, bottom, left, right))


def _bottom_is_ink_on_dark(crop: np.ndarray) -> bool:
    """True when the lower band is white strokes on a dark mat, not a light card panel."""
    h = crop.shape[0]
    if h < 16:
        return False
    band = crop[int(h * 0.88) :]
    hsv = cv2.cvtColor(band, cv2.COLOR_BGR2HSV)
    v, s = hsv[:, :, 2], hsv[:, :, 1]
    return _strip_is_exterior(v, s)


def _inpaint_edge_ink(crop: np.ndarray) -> np.ndarray:
    """Inpaint leftover white seller-ink that still touches a dark exterior rim."""
    h, w = crop.shape[:2]
    if min(h, w) < 48:
        return crop
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    v, s = hsv[:, :, 2], hsv[:, :, 1]
    local = cv2.medianBlur(v, 15)
    ink = (v > 188) & (s < 55) & (local < 95)
    band = min(12, max(3, int(min(h, w) * 0.025)))
    mask = np.zeros((h, w), dtype=np.uint8)

    def paint(sl_y: slice, sl_x: slice) -> None:
        v_side = v[sl_y, sl_x]
        side = ink[sl_y, sl_x]
        if side.size == 0 or float(side.mean()) > 0.25:
            return
        # Only touch rims that actually sit on dark exterior mat — never smear
        # white serial digits or corner logos printed inside a card border.
        if float((v_side < 75).mean()) < 0.45 or float(np.median(v_side)) >= 85.0:
            return
        mask[sl_y, sl_x] = side.astype(np.uint8) * 255

    paint(slice(0, band), slice(None))
    paint(slice(h - band, h), slice(None))
    paint(slice(None), slice(0, band))
    paint(slice(None), slice(w - band, w))
    if int(mask.sum() // 255) < 12 or float(mask.mean()) > 20.0:
        return crop
    return cv2.inpaint(crop, mask, 2, cv2.INPAINT_TELEA)


def _odd_k(n: int) -> int:
    n = max(3, int(n))
    return n if n % 2 else n + 1


def _crop_via_card_mask(image_bgr: np.ndarray) -> list[np.ndarray]:
    """Boxes around colorful print or solid bright card stock, minus colored cloth."""
    h, w = image_bgr.shape[:2]
    hsv = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2HSV)
    s, v = hsv[:, :, 1], hsv[:, :, 2]
    raw = ((s > 40) & (v > 42)) | ((v > 158) & (s < 88))
    bg, colored = _source_background(image_bgr)
    if colored:
        lab = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
        bg_px = np.uint8([[np.clip(bg, 0, 255).astype(np.uint8)]])
        bg_lab = cv2.cvtColor(bg_px, cv2.COLOR_BGR2LAB).astype(np.float32)[0, 0]
        dist = np.linalg.norm(lab - bg_lab, axis=2)
        raw = raw & (dist > 20.0)
    base = raw.astype(np.uint8) * 255
    crops: list[np.ndarray] = []
    center = np.array([w / 2.0, h / 2.0])
    # Small close keeps graffiti from bridging back. A slightly larger close
    # reconnects white card stock that a dark inner line split off.
    kernel_pairs = (
        (0.008, 0.55),
        (0.012, 0.55),
        (0.010, 1.35),
    )
    for frac, close_scale in kernel_pairs:
        ok = _odd_k(round(min(h, w) * frac))
        ck = _odd_k(int(ok * close_scale))
        ck = min(ck, _odd_k(round(min(h, w) * 0.02)))
        opened = cv2.morphologyEx(
            base, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (ok, ok))
        )
        closed = cv2.morphologyEx(
            opened, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (ck, ck))
        )
        contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        best: tuple[float, int, int, int, int] | None = None
        for contour in contours:
            area = cv2.contourArea(contour)
            if area < 0.08 * h * w:
                continue
            x, y, bw, bh = cv2.boundingRect(contour)
            if bw * bh > 0.90 * h * w or bw < 24 or bh < 24:
                continue
            moments = cv2.moments(contour)
            if moments["m00"] == 0:
                continue
            cx = moments["m10"] / moments["m00"]
            cy = moments["m01"] / moments["m00"]
            dist = float(np.linalg.norm(np.array([cx, cy]) - center) / max(h, w))
            score = area / float(h * w) - 0.35 * dist
            if best is None or score > best[0]:
                best = (score, x, y, bw, bh)
        if best is None:
            continue
        _score, x, y, bw, bh = best
        pad_x = max(4, int(round(bw * 0.02)))
        pad_y = max(4, int(round(bh * 0.02)))
        x0, y0 = max(0, x - pad_x), max(0, y - pad_y)
        x1, y1 = min(w, x + bw + pad_x), min(h, y + bh + pad_y)
        crops.append(image_bgr[y0:y1, x0:x1])
    return crops


def detect_and_crop_card(
    image_bgr: np.ndarray,
    *,
    allow_watermark_heavy: bool = False,
    pad_edges: bool = False,
) -> np.ndarray:
    """Detect the dominant card rectangle and return a cropped BGR image."""
    if image_bgr is None or image_bgr.size == 0:
        raise CardCropError("empty image")

    src_h, src_w = image_bgr.shape[:2]
    src_area = float(src_h * src_w)

    attempts: list[np.ndarray] = []
    sat_crop = _crop_via_saturation_projection(image_bgr)
    if sat_crop is not None:
        attempts.append(sat_crop)
    edge_crop = _crop_via_edges(image_bgr)
    if edge_crop is not None:
        attempts.append(edge_crop)
    attempts.extend(_crop_via_card_mask(image_bgr))

    if not attempts:
        raise CardCropError("no card-like contour in area band")

    bg_bgr, bg_colored = _source_background(image_bgr)
    scored: list[tuple[float, np.ndarray, float, float]] = []
    rejected_aspect = False
    source_is_portrait = src_h >= src_w * 0.95
    for raw in attempts:
        # Expand on the unrotated source first so force-pad recovers real pixels
        # (serial digits / headroom) instead of replicating clipped edges.
        candidate = raw
        if pad_edges:
            candidate = _expand_crop_from_source(candidate, image_bgr, pad_frac=0.045)
        crop = _normalize_card_orientation(
            candidate, source_shape=(src_h, src_w)
        )
        crop = _peel_exterior_borders(crop, bg_bgr=bg_bgr, bg_colored=bg_colored)
        crop = _inpaint_edge_ink(crop)
        crop = _trim_dark_mat_borders(crop)
        if crop.size == 0 or min(crop.shape[:2]) < 32:
            continue
        ch, cw = crop.shape[:2]
        area_ratio = (ch * cw) / src_area
        # Futera Unique patch-window failure: colorful middle strip ~7% of frame.
        if area_ratio < _MIN_FINAL_AREA_RATIO:
            continue
        # Near-full-frame = watermark/mat still inside (Ramos 562×798 / Ferran 585×800).
        if area_ratio > 0.75:
            continue
        aspect_pen = _aspect_score(cw, ch)
        # Do not slice a bad quad down to 2.5:3.5. Flag it for manual review.
        if aspect_pen > _ASPECT_REJECT:
            rejected_aspect = True
            continue
        graffiti = _border_exterior_fraction(crop)
        ink_on_dark = _bottom_is_ink_on_dark(crop)
        wm = watermark_mat_score(crop)
        wm_limit = _watermark_limit(crop, aspect_pen, area_ratio)
        if graffiti > 0.45 and not allow_watermark_heavy:
            continue
        if ink_on_dark and wm > wm_limit and not allow_watermark_heavy:
            continue
        # Penalize crops whose top/bottom outer bands still swallow empty tabletop/mat
        # (e.g. a horizontal card fused with a price sticker on leather below it).
        band_h = max(1, int(ch * 0.20))
        outer_bands = np.concatenate(
            [crop[:band_h, :, :], crop[ch - band_h :, :, :]], axis=0
        )
        outer_bg_dist = np.linalg.norm(
            outer_bands.astype(np.float32) - bg_bgr, axis=2
        )
        outer_bg_frac = float((outer_bg_dist < 28.0).mean())
        # Prefer a complete card over a tight interior. Graffiti / mat bleed loses.
        score = (
            -2.4 * aspect_pen
            - 3.2 * graffiti
            - 2.2 * max(0.0, outer_bg_frac - 0.08)
            - (2.4 if ink_on_dark else 0.4) * max(0.0, wm - 0.08)
            + 0.9 * min(area_ratio, 0.55)
            - 1.5 * max(0.0, area_ratio - 0.68)
        )
        # After EXIF, gently prefer upright portrait boxes on portrait photos without
        # letting a giant mat-swallowing portrait blob override a crisp horizontal card.
        if source_is_portrait and _is_portrait(crop):
            score += 0.18
        scored.append((score, crop, wm, graffiti))

    if not scored:
        if rejected_aspect:
            raise CardCropError(
                "crop aspect is outside the trading-card range "
                "(portrait or landscape ~2.5:3.5); refusing a bad detection "
                "for manual review"
            )
        raise CardCropError(
            "no credible card crop (candidates too small or watermark-heavy); "
            "refuse partial patch-window crops; use prepare-image/backfill --force "
            "only after human review"
        )

    scored.sort(key=lambda t: t[0], reverse=True)
    _best_score, best, wm, graffiti = scored[0]
    if (wm > _WATERMARK_MAT_SCORE_MAX or graffiti > 0.45) and allow_watermark_heavy:
        log.warning(
            "accepting watermark-heavy crop (mat_score=%.3f, border=%.2f) "
            "because allow_watermark_heavy=True",
            wm,
            graffiti,
        )
    return best


def _watermark_limit(crop: np.ndarray, aspect_pen: float, area_ratio: float) -> float:
    """Autograph / nameplate cards inflate mat_score; allow headroom on a clean portrait."""
    wm_limit = _WATERMARK_MAT_SCORE_MAX
    if _is_portrait(crop) and aspect_pen <= 0.08 and 0.25 <= area_ratio <= 0.65:
        wm_limit = max(wm_limit, 0.30)
    return wm_limit


def _trim_dark_mat_borders(crop: np.ndarray) -> np.ndarray:
    """Peel dark seller-mat strips (拔脚 logo band) from crop borders."""
    h, w = crop.shape[:2]
    if h < 64 or w < 64:
        return crop
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    y0, y1 = 0, h
    x0, x1 = 0, w
    step = max(4, h // 40)

    def _mat_band(band: np.ndarray) -> bool:
        if band.size == 0:
            return False
        dark = float((band[:, :, 2] < 50).mean())
        white = float(((band[:, :, 2] > 190) & (band[:, :, 1] < 55)).mean())
        return dark >= 0.40 and white >= 0.02

    # Bottom then top; stop before eating >20% of the card.
    while y1 - y0 > int(h * 0.80) and _mat_band(hsv[max(y0, y1 - step) : y1, x0:x1]):
        y1 -= step
    while y1 - y0 > int(h * 0.80) and _mat_band(hsv[y0 : y0 + step, x0:x1]):
        y0 += step
    trimmed = crop[y0:y1, x0:x1]
    return trimmed if min(trimmed.shape[:2]) >= 32 else crop


def _apply_exif_orientation(image_bgr: np.ndarray, encoded: bytes) -> np.ndarray:
    """Honor JPEG EXIF orientation (iPhone shots often store rotate flags)."""
    try:
        from PIL import Image, ImageOps
        import io

        pil = Image.open(io.BytesIO(encoded))
        if pil.getexif().get(274, 1) in (1, None):
            return image_bgr
        fixed = ImageOps.exif_transpose(pil)
        rgb = np.array(fixed.convert("RGB"))
        return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    except Exception:  # noqa: BLE001 — EXIF is best-effort
        return image_bgr


def load_image_bytes(encoded: bytes) -> np.ndarray:
    """Decode JPEG/PNG bytes and apply EXIF orientation."""
    arr = np.frombuffer(encoded, dtype=np.uint8)
    image = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if image is None:
        raise CardCropError("failed to decode image bytes")
    return _apply_exif_orientation(image, encoded)


def load_image_file(path: Path) -> np.ndarray:
    return load_image_bytes(Path(path).read_bytes())


def download_image(url: str, *, timeout: float = 60.0) -> np.ndarray:
    headers = {
        "User-Agent": "katao-xianyu/0.1 (+card-crop)",
        "Referer": "https://www.cardhobby.com.cn/",
    }
    resp = requests.get(url, headers=headers, timeout=timeout)
    resp.raise_for_status()
    return load_image_bytes(resp.content)


def _write_jpeg_atomic(path: Path, image_bgr: np.ndarray, *, quality: int = 92) -> None:
    """Encode JPEG in memory and write atomically (safe with Unicode paths on Windows)."""
    ok, encoded = cv2.imencode(".jpg", image_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    if not ok:
        raise CardCropError(f"failed to encode JPEG for {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent),
        prefix=f".{path.stem}.",
        suffix=".tmp",
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(encoded.tobytes())
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


class OpenCvCardCropper:
    """Download + OpenCV card-face crop with local JPEG cache under crops_dir."""

    def __init__(
        self,
        crops_dir: Path,
        *,
        force: bool = False,
        allow_watermark_heavy: bool = False,
    ) -> None:
        self._crops_dir = crops_dir
        self._force = force
        self._allow_watermark_heavy = allow_watermark_heavy

    def crop_to_file(self, *, source_url: str, external_id: str) -> Path:
        self._crops_dir.mkdir(parents=True, exist_ok=True)
        out = self._crops_dir / f"{external_id}.jpg"
        if out.is_file() and not self._force and out.stat().st_size > 0:
            return out

        cached = None
        if out.is_file() and out.stat().st_size > 0:
            try:
                cached = load_image_file(out)
            except CardCropError:
                cached = None

        image = download_image(source_url)
        cropped = detect_and_crop_card(
            image,
            allow_watermark_heavy=self._allow_watermark_heavy,
            # Force path: leave a thin border so serial digits (06/99) are not clipped.
            pad_edges=bool(self._allow_watermark_heavy or self._force),
        )
        if cached is not None and cached.size > 0:
            cropped = _match_cached_orientation(cropped, cached)
        _write_jpeg_atomic(out, cropped, quality=92)
        if not out.is_file():
            raise CardCropError(f"failed to write crop file: {out}")
        log.info("cropped card %s → %s", external_id, out)
        return out
