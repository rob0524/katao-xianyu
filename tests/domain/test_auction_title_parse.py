from katao_xianyu.domain.auction_title_parse import parse_identity_from_auction_title
from katao_xianyu.domain.title import build_content, build_title


def test_parse_rodri_immaculate_title():
    title = (
        "2021 Panini Immaculate 爱咪咪 89/99编 物料 签字 罗德里 "
        "曼城 西班牙 巴塞罗那 金球先生"
    )
    identity = parse_identity_from_auction_title(title)
    assert identity.year == "2021"
    assert identity.brand == "Panini"
    assert identity.series == "Immaculate"
    assert identity.serial == "89"
    assert identity.print_run == "99"
    assert identity.signed is True
    assert "物料" in identity.attribute_form or "签字" in identity.attribute_form
    assert "罗德里" in identity.players or identity.player_query == "罗德里"
    title_out = build_title(identity, fallback="153912665")
    assert title_out != "153912665"
    assert "Panini" in title_out
    assert "拔脚" not in title_out


def test_parse_does_not_invent_when_sparse():
    identity = parse_identity_from_auction_title("随便看看")
    assert identity.brand == ""
    assert identity.year == ""
    assert identity.players == ()


def test_build_content_no_dashes_when_parsed():
    title = "2025 Topps 欧冠 20/99 银折物料签字 安东尼"
    identity = parse_identity_from_auction_title(title)
    from katao_xianyu.domain.models import WonCard

    card = WonCard(
        external_id="153882661",
        source_task="2026-11-27-BAJIAO57-LIVE",
        auction_title=title,
        cost_yuan=96.8,
        image_url="",
        identity=identity,
    )
    content = build_content(card)
    assert "年份：—" not in content
    assert "品牌：—" not in content
    assert "Topps" in content
