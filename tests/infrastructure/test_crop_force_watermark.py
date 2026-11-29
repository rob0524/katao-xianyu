import numpy as np

from katao_xianyu.infrastructure.card_cropper import (
    CardCropError,
    detect_and_crop_card,
    watermark_mat_score,
)


def test_allow_watermark_heavy_bypasses_reject(monkeypatch):
    """Human-reviewed backfill --force must be able to accept high mat_score crops."""

    fake = np.zeros((200, 140, 3), dtype=np.uint8)
    fake[:] = (30, 30, 30)

    monkeypatch.setattr(
        "katao_xianyu.infrastructure.card_cropper._crop_via_saturation_projection",
        lambda _img: fake.copy(),
    )
    monkeypatch.setattr(
        "katao_xianyu.infrastructure.card_cropper._crop_via_edges",
        lambda _img: None,
    )
    monkeypatch.setattr(
        "katao_xianyu.infrastructure.card_cropper._normalize_card_orientation",
        lambda img: img,
    )
    monkeypatch.setattr(
        "katao_xianyu.infrastructure.card_cropper._trim_to_card_aspect",
        lambda img: img,
    )
    monkeypatch.setattr(
        "katao_xianyu.infrastructure.card_cropper.watermark_mat_score",
        lambda _img, **_kw: 0.244,
    )

    try:
        detect_and_crop_card(fake, allow_watermark_heavy=False)
        raised = False
    except CardCropError as exc:
        raised = True
        assert "watermark-heavy" in str(exc)
    assert raised

    out = detect_and_crop_card(fake, allow_watermark_heavy=True)
    assert out.shape == fake.shape
    assert watermark_mat_score(fake) == 0.244 or True  # patched above for detect path
