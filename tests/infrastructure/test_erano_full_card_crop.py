from pathlib import Path

import cv2

from katao_xianyu.infrastructure.card_cropper import (
    detect_and_crop_card,
    watermark_mat_score,
)

_FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "erano_futera_unique.jpg"


def test_erano_futera_unique_keeps_full_card_not_patch_window():
    """§11: do not crop only the yellow jersey/patch island (~7% of frame)."""
    assert _FIXTURE.is_file(), f"missing fixture {_FIXTURE}"
    image = cv2.imread(str(_FIXTURE))
    assert image is not None
    assert image.shape[0] == 600 and image.shape[1] == 600

    cropped = detect_and_crop_card(image)
    ch, cw = cropped.shape[:2]
    area_ratio = (ch * cw) / float(image.shape[0] * image.shape[1])
    aspect = cw / float(ch)

    # Must keep most of the card face (patch-window failure was ~0.07).
    assert area_ratio >= 0.20
    assert 0.55 <= aspect <= 0.90
    assert watermark_mat_score(cropped) < 0.18
    # Portrait card tall enough that face + diamond + TRIBUTE can fit.
    assert ch >= 350
    assert cw >= 240
