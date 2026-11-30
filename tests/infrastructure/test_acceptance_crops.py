"""Regression crops from 2026-11-30 acceptance (real CardHobby jqimg)."""

from pathlib import Path

import cv2

from katao_xianyu.infrastructure.card_cropper import (
    _is_portrait,
    detect_and_crop_card,
    load_image_file,
    watermark_mat_score,
)

_FIX = Path(__file__).resolve().parent.parent / "fixtures" / "acceptance"


def test_ramos_crop_not_near_full_frame():
    img = load_image_file(_FIX / "ramos.jpg")
    crop = detect_and_crop_card(img)
    ch, cw = crop.shape[:2]
    area = (ch * cw) / float(img.shape[0] * img.shape[1])
    assert area < 0.72
    assert _is_portrait(crop)
    assert cw < 520 and ch < 700
    assert watermark_mat_score(crop) < 0.15


def test_ferran_crop_stays_landscape():
    img = load_image_file(_FIX / "ferran.jpg")
    crop = detect_and_crop_card(img)
    ch, cw = crop.shape[:2]
    area = (ch * cw) / float(img.shape[0] * img.shape[1])
    assert area < 0.72
    assert not _is_portrait(crop)  # horizontal jersey card
    assert cw > ch
    assert watermark_mat_score(crop) < 0.22


def test_gimenez_crop_is_upright_portrait():
    img = load_image_file(_FIX / "gimenez.jpg")
    crop = detect_and_crop_card(img)
    assert _is_portrait(crop)
    # Old good crop was ~418×529; reject sideways landscape content.
    ch, cw = crop.shape[:2]
    assert ch > cw
    assert cw >= 280
    # Seller 拔脚 band should be mostly peeled.
    bottom = crop[int(ch * 0.88) :, :]
    hsv = cv2.cvtColor(bottom, cv2.COLOR_BGR2HSV)
    dark = float((hsv[:, :, 2] < 50).mean())
    assert dark < 0.55


def test_neves_force_pad_keeps_serial_region():
    img = load_image_file(_FIX / "neves.jpg")
    tight = detect_and_crop_card(img)
    padded = detect_and_crop_card(img, allow_watermark_heavy=True, pad_edges=True)
    assert _is_portrait(padded)
    # Force pad must grow the box using source pixels (not shrink further).
    assert padded.shape[0] * padded.shape[1] >= tight.shape[0] * tight.shape[1]
    assert padded.shape[0] >= 360
    assert padded.shape[1] >= 250
