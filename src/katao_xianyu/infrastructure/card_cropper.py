"""Card-face crop: drop seller edge watermarks; keep only the trading-card rectangle."""

from __future__ import annotations

import logging
from pathlib import Path

import cv2
import numpy as np
import requests

log = logging.getLogger(__name__)

# Standard sports card ≈ 2.5" × 3.5" (portrait width/height).
_CARD_ASPECT = 2.5 / 3.5  # ≈ 0.714
_ASPECT_TOL = 0.22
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
    """0 = perfect card ratio; lower is better."""
    if height <= 1 or width <= 1:
        return 9.0
    aspect = width / float(height)
    return min(abs(aspect - _CARD_ASPECT), abs(aspect - (1.0 / _CARD_ASPECT)))


def _is_portrait(img: np.ndarray) -> bool:
    h, w = img.shape[:2]
    return h >= w


def _upright_edge_score(crop: np.ndarray) -> float:
    """Higher when vertical structure dominates (upright portrait text/edges).

    Sideways cards put long edges / signature strokes horizontally.
    """
    h, w = crop.shape[:2]
    if h < 16 or w < 16:
        return 0.0
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    # Vertical edges (gx) strong ⇒ upright content; horizontal edges (gy) ⇒ sideways.
    return float(np.mean(np.abs(gx))) - float(np.mean(np.abs(gy)))


def _normalize_card_orientation(crop: np.ndarray) -> np.ndarray:
    """Pick upright orientation; never silently flip a portrait card to landscape.

    - Portrait crops stay portrait unless upright score clearly prefers a 90° turn
      that remains portrait (rare; usually a no-op).
    - Landscape crops may rotate to portrait when upright score + watermark improve.
    - True landscape designs stay landscape when rotation does not help.
    """
    h, w = crop.shape[:2]
    if min(h, w) < 16:
        return crop

    candidates = [crop]
    cw = cv2.rotate(crop, cv2.ROTATE_90_CLOCKWISE)
    ccw = cv2.rotate(crop, cv2.ROTATE_90_COUNTERCLOCKWISE)
    candidates.extend([cw, ccw])

    portrait_src = _is_portrait(crop)

    def _score(img: np.ndarray) -> float:
        # Strongly prefer keeping the source aspect class for portrait sources
        # (Gimenez regression: do not accept landscape after a "helpful" rotate).
        if portrait_src and not _is_portrait(img):
            return -1e9
        upright = _upright_edge_score(img)
        wm = watermark_mat_score(img)
        return upright - 2.5 * wm

    best = max(candidates, key=_score)
    # Landscape source: only rotate to portrait when clearly better.
    if (not portrait_src) and _is_portrait(best):
        if _score(best) < _score(crop) + 0.15:
            return crop
    return best


def _match_cached_orientation(new_crop: np.ndarray, cached: np.ndarray) -> np.ndarray:
    """When re-cropping, keep the same portrait/landscape class as the cache."""
    if _is_portrait(new_crop) == _is_portrait(cached):
        return new_crop
    for flag in (cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_90_COUNTERCLOCKWISE):
        rotated = cv2.rotate(new_crop, flag)
        if _is_portrait(rotated) == _is_portrait(cached):
            return rotated
    raise CardCropError(
        "re-crop flipped orientation vs cached crop "
        f"(cached={'portrait' if _is_portrait(cached) else 'landscape'}, "
        f"new={'portrait' if _is_portrait(new_crop) else 'landscape'}); "
        "abort upload — restore cache or crop manually"
    )


def _pad_crop(crop: np.ndarray, image_bgr: np.ndarray, *, pad_frac: float = 0.02) -> np.ndarray:
    """Add a thin border from the source so force crops do not clip serial digits."""
    # We only have the cropped array here; pad by replicating edge pixels.
    h, w = crop.shape[:2]
    pad_y = max(2, int(round(h * pad_frac)))
    pad_x = max(2, int(round(w * pad_frac)))
    return cv2.copyMakeBorder(
        crop, pad_y, pad_y, pad_x, pad_x, cv2.BORDER_REPLICATE
    )


def _trim_to_card_aspect(crop: np.ndarray) -> np.ndarray:
    """Trim excess strip toward 2.5:3.5 — portrait or landscape, matching orientation."""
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
    return w, d, w * (0.5 + d)


def _crop_via_saturation_projection(image_bgr: np.ndarray) -> np.ndarray | None:
    """Colorful card on dark mat: project saturation energy to a tight bbox."""
    h, w = image_bgr.shape[:2]
    hsv = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2HSV)
    sat = hsv[:, :, 1].astype(np.float32) / 255.0
    val = hsv[:, :, 2].astype(np.float32)
    # Down-weight near-black mat and bright low-sat watermark ink.
    score = sat * np.clip((val - 30.0) / 200.0, 0.0, 1.0)
    score *= np.clip(1.0 - ((val > 170) & (hsv[:, :, 1] < 55)).astype(np.float32), 0.25, 1.0)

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

    # Slightly tighter threshold → less watermark/mat bleed into the box.
    row_span = _span(score.mean(axis=1), 0.40)
    col_span = _span(score.mean(axis=0), 0.40)
    if row_span is None or col_span is None:
        return None
    y0, y1 = row_span
    x0, x1 = col_span
    bw, bh = x1 - x0, y1 - y0
    area_ratio = (bw * bh) / float(h * w)
    # Patch windows / jersey color blobs are colorful but tiny vs the real card.
    if area_ratio < _MIN_SAT_AREA_RATIO or area_ratio > 0.82:
        return None
    if not _aspect_ok(bw, bh) and _aspect_score(bw, bh) > 0.35:
        # Still accept if close after trim
        if _aspect_score(bw, bh) > 0.55:
            return None
    # Minimal pad — prefer tight card edges over mat/watermark bleed.
    pad = 2
    x0 = max(0, x0 - pad)
    y0 = max(0, y0 - pad)
    x1 = min(w, x1 + pad)
    y1 = min(h, y1 + pad)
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
        # Reject near-full-frame blobs (card+watermark fused).
        if ratio < 0.12 or ratio > 0.72:
            continue
        peri = cv2.arcLength(contour, True)
        approx = cv2.approxPolyDP(contour, 0.02 * peri, True)
        x, y, bw, bh = cv2.boundingRect(contour)
        if bw < 1 or bh < 1:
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
        # Mild preference for tighter boxes once aspect/wm look right.
        score = ratio - 0.35 * dist - 0.8 * aspect_pen - wm_pen - 0.05 * max(0.0, ratio - 0.45)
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

    if not attempts:
        raise CardCropError("no card-like contour in area band")

    scored: list[tuple[float, np.ndarray]] = []
    for raw in attempts:
        crop = _normalize_card_orientation(raw)
        crop = _trim_to_card_aspect(crop)
        if crop.size == 0 or min(crop.shape[:2]) < 32:
            continue
        ch, cw = crop.shape[:2]
        area_ratio = (ch * cw) / src_area
        # Futera Unique patch-window failure: colorful middle strip ~7% of frame.
        if area_ratio < _MIN_FINAL_AREA_RATIO:
            continue
        aspect_pen = _aspect_score(cw, ch)
        wm = watermark_mat_score(crop)
        # Skip logo-on-mat crops unless caller explicitly allows them.
        if wm > _WATERMARK_MAT_SCORE_MAX and not allow_watermark_heavy:
            continue
        # Prefer clean mat + card aspect; slight preference against overly loose boxes.
        score = -aspect_pen - 3.5 * max(0.0, wm - 0.04) + 0.45 * area_ratio
        scored.append((score, crop))

    if not scored:
        raise CardCropError(
            "no credible card crop (candidates too small or watermark-heavy); "
            "refuse partial patch-window crops; use prepare-image/backfill --force "
            "only after human review"
        )

    scored.sort(key=lambda t: t[0], reverse=True)
    best = scored[0][1]
    best_ratio = (best.shape[0] * best.shape[1]) / src_area
    if best_ratio < _MIN_FINAL_AREA_RATIO:
        raise CardCropError(
            f"crop area too small ({best_ratio:.1%} of source); refusing partial card face"
        )
    wm = watermark_mat_score(best)
    if wm > _WATERMARK_MAT_SCORE_MAX and not allow_watermark_heavy:
        raise CardCropError(
            f"crop still looks watermark-heavy (mat_score={wm:.3f}); "
            "re-check source or crop manually (prepare-image/backfill --force "
            "accepts after human review)"
        )
    if wm > _WATERMARK_MAT_SCORE_MAX and allow_watermark_heavy:
        log.warning(
            "accepting watermark-heavy crop (mat_score=%.3f) because allow_watermark_heavy=True",
            wm,
        )
    if pad_edges:
        best = _pad_crop(best, image_bgr, pad_frac=0.025)
    return best


def download_image(url: str, *, timeout: float = 60.0) -> np.ndarray:
    headers = {
        "User-Agent": "katao-xianyu/0.1 (+card-crop)",
        "Referer": "https://www.cardhobby.com.cn/",
    }
    resp = requests.get(url, headers=headers, timeout=timeout)
    resp.raise_for_status()
    arr = np.frombuffer(resp.content, dtype=np.uint8)
    image = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if image is None:
        raise CardCropError("failed to decode downloaded image")
    return image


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
            cached = cv2.imread(str(out))

        image = download_image(source_url)
        cropped = detect_and_crop_card(
            image,
            allow_watermark_heavy=self._allow_watermark_heavy,
            # Force path: leave a thin border so serial digits (06/99) are not clipped.
            pad_edges=bool(self._allow_watermark_heavy or self._force),
        )
        if cached is not None and cached.size > 0:
            cropped = _match_cached_orientation(cropped, cached)
        ok = cv2.imwrite(str(out), cropped, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
        if not ok or not out.is_file():
            raise CardCropError(f"failed to write crop file: {out}")
        log.info("cropped card %s → %s", external_id, out)
        return out
