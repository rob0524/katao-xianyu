"""Crop completeness, edge-graffiti peel, and abnormal-aspect rejection."""

from pathlib import Path

import cv2
import numpy as np
import pytest

from katao_xianyu.infrastructure.card_cropper import (
    CardCropError,
    _aspect_score,
    detect_and_crop_card,
    load_image_file,
)

_FIX = Path(__file__).resolve().parent.parent / "fixtures"


def _bottom_sat(crop: np.ndarray, frac: float = 0.10) -> float:
    band = crop[int(crop.shape[0] * (1.0 - frac)) :]
    hsv = cv2.cvtColor(band, cv2.COLOR_BGR2HSV)
    return float(((hsv[:, :, 1] > 40) & (hsv[:, :, 2] > 40)).mean())


def test_white_border_is_kept_not_shaved_to_interior():
    """Low-sat white stock is part of the card. Do not lock onto the colorful core."""
    img = np.full((1000, 800, 3), 22, dtype=np.uint8)
    x0, y0, x1, y1 = 150, 80, 650, 780  # 500×700, aspect ≈ 0.714
    cv2.rectangle(img, (x0, y0), (x1, y1), (245, 245, 245), -1)
    cv2.rectangle(img, (x0 + 40, y0 + 40), (x1 - 40, y1 - 40), (40, 50, 190), -1)
    cv2.putText(img, "NAME", (x0 + 80, y1 - 18), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (20, 20, 20), 2)

    crop = detect_and_crop_card(img)
    ch, cw = crop.shape[:2]
    # Interior-only box is ~420×620. Full card is 500×700.
    assert cw >= 470
    assert ch >= 660
    assert _aspect_score(cw, ch) < 0.08


def test_graffiti_block_below_card_is_not_in_the_crop():
    """Thick white seller ink on the mat must not stay under the card."""
    img = np.full((1100, 800, 3), 18, dtype=np.uint8)
    x0, y0, x1, y1 = 160, 70, 640, 742  # 480×672
    cv2.rectangle(img, (x0, y0), (x1, y1), (242, 242, 242), -1)
    cv2.rectangle(img, (x0 + 36, y0 + 36), (x1 - 36, y1 - 36), (30, 60, 180), -1)
    cv2.putText(
        img, "BAJIAO", (80, 980), cv2.FONT_HERSHEY_SIMPLEX, 3.2, (255, 255, 255), 10
    )
    cv2.putText(
        img, "SHOOT", (120, 1060), cv2.FONT_HERSHEY_SIMPLEX, 3.0, (255, 255, 255), 10
    )

    crop = detect_and_crop_card(img)
    ch, cw = crop.shape[:2]
    assert cw >= 440
    assert 600 <= ch <= 760
    assert _aspect_score(cw, ch) < 0.10
    # The logo sits near the bottom of the 1100px scene. A card-sized crop
    # cannot still contain it.
    assert ch < img.shape[0] * 0.75


def test_green_cloth_is_peeled_from_the_border():
    img = np.full((1000, 800, 3), (40, 150, 45), dtype=np.uint8)
    x0, y0, x1, y1 = 170, 90, 650, 762
    cv2.rectangle(img, (x0, y0), (x1, y1), (238, 238, 238), -1)
    cv2.rectangle(img, (x0 + 32, y0 + 32), (x1 - 32, y1 - 32), (35, 45, 170), -1)

    crop = detect_and_crop_card(img)
    border = np.concatenate(
        [
            crop[:10, :, :].reshape(-1, 3),
            crop[-10:, :, :].reshape(-1, 3),
            crop[:, :10, :].reshape(-1, 3),
            crop[:, -10:, :].reshape(-1, 3),
        ]
    )
    # Green cloth is G-dominant. Card stock is near-gray or blue interior.
    green = (border[:, 1].astype(np.int16) > border[:, 0].astype(np.int16) + 40) & (
        border[:, 1].astype(np.int16) > border[:, 2].astype(np.int16) + 40
    )
    assert float(green.mean()) < 0.25
    assert _aspect_score(crop.shape[1], crop.shape[0]) < 0.10


def test_near_square_blob_is_rejected_instead_of_sliced():
    """A failed detection must not be trimmed into a fake 2.5:3.5 slice."""
    img = np.full((800, 800, 3), 20, dtype=np.uint8)
    cv2.rectangle(img, (150, 150), (650, 650), (40, 80, 200), -1)
    with pytest.raises(CardCropError, match="aspect"):
        detect_and_crop_card(img)


def test_neves_keeps_the_card_and_drops_the_logo():
    img = load_image_file(_FIX / "acceptance" / "neves.jpg")
    crop = detect_and_crop_card(img)
    ch, cw = crop.shape[:2]
    # Old sat+trim result was 263×368 and cut the head / name.
    assert ch >= 400
    assert cw >= 280
    assert _aspect_score(cw, ch) < 0.10
    assert _bottom_sat(crop) > 0.15


def test_ferran_keeps_full_landscape_card():
    img = load_image_file(_FIX / "acceptance" / "ferran.jpg")
    crop = detect_and_crop_card(img)
    ch, cw = crop.shape[:2]
    # Old result was 414×296 and clipped GLORY / the name line.
    assert cw >= 500
    assert ch >= 360
    assert cw > ch
    assert _aspect_score(cw, ch) < 0.10
    area = (ch * cw) / float(img.shape[0] * img.shape[1])
    assert area < 0.72


def test_elano_keeps_white_border():
    img = load_image_file(_FIX / "erano_futera_unique.jpg")
    crop = detect_and_crop_card(img)
    ch, cw = crop.shape[:2]
    # Keep the white stock in frame. The old interior box was ~288×403;
    # width stays in that range, but the side pixels must actually be the border.
    assert cw >= 270
    assert ch >= 390
    assert 0.60 <= cw / float(ch) <= 0.86
    left = crop[:, :12]
    right = crop[:, -12:]
    assert float(left.mean()) > 140
    assert float(right.mean()) > 140
    assert _bottom_sat(crop, 0.12) > 0.12


def test_aspect_score_is_symmetric_for_portrait_and_landscape():
    assert _aspect_score(250, 350) < 1e-9
    assert _aspect_score(350, 250) < 1e-9
    # Equal relative deviation (15% wider) yields identical penalty in both orientations.
    portrait_pen = _aspect_score(250 * 1.15, 350)
    landscape_pen = _aspect_score(350 * 1.15, 250)
    assert abs(portrait_pen - landscape_pen) < 1e-9
    # Slightly loose landscape card (1.25 vs 1.40) stays inside the 0.12 gate.
    assert _aspect_score(500, 400) < 0.12


def test_unicode_crop_cache_path_works(tmp_path: Path, monkeypatch):
    from katao_xianyu.infrastructure.card_cropper import OpenCvCardCropper

    img = np.full((1000, 800, 3), 22, dtype=np.uint8)
    cv2.rectangle(img, (150, 80), (650, 780), (240, 240, 240), -1)
    cv2.rectangle(img, (190, 120), (610, 740), (40, 60, 200), -1)
    ok, buf = cv2.imencode(".jpg", img)
    assert ok

    class _Resp:
        content = buf.tobytes()

        def raise_for_status(self) -> None:
            return None

    monkeypatch.setattr(
        "katao_xianyu.infrastructure.card_cropper.requests.get",
        lambda *a, **k: _Resp(),
    )
    crops_dir = tmp_path / "球星卡裁图"
    cropper = OpenCvCardCropper(crops_dir, force=True)
    out = cropper.crop_to_file(source_url="https://example.com/u.jpg", external_id="测试卡1")
    assert out.is_file()
    assert out.stat().st_size > 0
    # Re-crop with existing Unicode cache file also succeeds.
    out2 = cropper.crop_to_file(source_url="https://example.com/u.jpg", external_id="测试卡1")
    assert out2 == out
