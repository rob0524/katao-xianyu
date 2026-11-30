import numpy as np

from katao_xianyu.infrastructure.card_cropper import (
    CardCropError,
    detect_and_crop_card,
    watermark_mat_score,
)


def test_allow_watermark_heavy_bypasses_reject(monkeypatch):
    """Human-reviewed backfill --force must be able to accept high mat_score crops."""

    source = np.zeros((400, 280, 3), dtype=np.uint8)
    source[:] = (30, 30, 30)
    # Crop must be <72% of source so the near-full-frame guard does not fire.
    crop = np.zeros((200, 140, 3), dtype=np.uint8)
    crop[:] = (30, 30, 30)

    monkeypatch.setattr(
        "katao_xianyu.infrastructure.card_cropper._crop_via_saturation_projection",
        lambda _img: crop.copy(),
    )
    monkeypatch.setattr(
        "katao_xianyu.infrastructure.card_cropper._crop_via_edges",
        lambda _img: None,
    )
    monkeypatch.setattr(
        "katao_xianyu.infrastructure.card_cropper._normalize_card_orientation",
        lambda img, **_kw: img,
    )
    monkeypatch.setattr(
        "katao_xianyu.infrastructure.card_cropper._trim_to_card_aspect",
        lambda img: img,
    )
    monkeypatch.setattr(
        "katao_xianyu.infrastructure.card_cropper._trim_dark_mat_borders",
        lambda img: img,
    )
    monkeypatch.setattr(
        "katao_xianyu.infrastructure.card_cropper.watermark_mat_score",
        # Above the 0.30 portrait autograph headroom and the base 0.18 limit.
        lambda _img, **_kw: 0.35,
    )

    try:
        detect_and_crop_card(source, allow_watermark_heavy=False)
        raised = False
    except CardCropError as exc:
        raised = True
        assert "watermark-heavy" in str(exc)
    assert raised

    out = detect_and_crop_card(source, allow_watermark_heavy=True)
    assert out.shape == crop.shape
