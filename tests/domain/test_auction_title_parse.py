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
    assert "/99" in title_out
    assert "89/99" not in title_out
    assert "拔脚" not in title_out


def test_parse_muller_revolution_title():
    title = (
        "2017 Panini Revolution 革命 Thomas Muller 托马斯 穆勒 拜仁 德国 "
        "二娃 折射 特卡 签字 收藏必备 瑕疵如图｜拔脚之王J21"
    )
    identity = parse_identity_from_auction_title(title)
    assert identity.series == "Revolution"
    assert identity.series_display == "革命"
    assert identity.brand == "Panini"
    assert identity.year == "2017"
    assert "革命" not in identity.players
    assert identity.player_query != "革命"
    assert (
        "Thomas Muller" in identity.players
        or identity.player_query == "Thomas Muller"
        or "穆勒" in identity.players
        or "穆勒" in identity.player_query
    )
    title_out = build_title(identity, fallback="154223396")
    assert "Revolution" in title_out or "革命" in title_out
    assert "革命" != title_out.split()[0] or "Muller" in title_out or "穆勒" in title_out


def test_parse_cancelo_impeccable_title():
    title = (
        "2021-22 #腕龙天菜ZP1# PANINI IMPECCABLE 英超 小真金 坎塞洛 曼城 "
        "葡萄牙 94编 卡签 签字 俱乐部历史签 大比例 JOÃO CANCELO 已拍多图看"
    )
    identity = parse_identity_from_auction_title(title)
    assert identity.series == "Impeccable"
    assert identity.brand == "Panini"
    assert "英超" not in identity.players
    assert identity.player_query != "英超"
    assert (
        "JOÃO CANCELO" in identity.players
        or "João Cancelo".upper() in identity.player_query.upper()
        or "坎塞洛" in identity.players
        or identity.player_query == "坎塞洛"
        or "CANCELO" in identity.player_query.upper()
    )
    assert "俱乐部历史签" not in identity.players
    assert "已拍多图看" not in identity.players
    assert identity.print_run == "94"
    assert identity.serial == ""
    title_out = build_title(identity, fallback="153554164")
    assert "/94" in title_out
    assert "94/94" not in title_out


def test_parse_does_not_invent_when_sparse():
    identity = parse_identity_from_auction_title("随便看看")
    assert identity.brand == ""
    assert identity.year == ""
    assert identity.players == ()


def test_parse_pepe_not_press_proof():
    title = "2015 Panini Donruss 元年 Pepe 佩佩 Press Proof 45/199"
    identity = parse_identity_from_auction_title(title)
    assert "Press Proof" not in identity.players
    assert "Press" not in identity.player_query
    assert (
        identity.player_query in {"Pepe", "佩佩"}
        or "Pepe" in identity.players
        or "佩佩" in identity.players
    )
    title_out = build_title(identity, fallback="153802898")
    assert "Press Proof" not in title_out
    assert "Pepe" in title_out or "佩佩" in title_out


def test_parse_gimenez_strips_pz_code():
    title = "2022 Panini World Cup Prizm 世界杯 PZ Jose Maria Gimenez 签字"
    identity = parse_identity_from_auction_title(title)
    assert not identity.player_query.startswith("PZ")
    assert "PZ" not in identity.players
    assert "Gimenez" in identity.player_query or any(
        "Gimenez" in p for p in identity.players
    )


def test_parse_pique_strips_fifa():
    title = "2024-25 panini select FIFA Gerard Pique 签字"
    identity = parse_identity_from_auction_title(title)
    assert not identity.player_query.upper().startswith("FIFA")
    assert "FIFA" not in identity.players
    assert "Pique" in identity.player_query or any("Pique" in p for p in identity.players)


def test_parse_futera_unique_not_player():
    title = "2024 Futera Unique 物料 12/20编 铜平行"
    identity = parse_identity_from_auction_title(title)
    assert identity.series == "Unique"
    assert identity.player_query != "Unique"
    assert "Unique" not in identity.players
    assert "铜平行" not in identity.players


def test_print_run_only_still_extracts_player():
    """Slash/solo 编 leaves serial empty; player gate must still open."""
    identity = parse_identity_from_auction_title("罗德里 /99编")
    assert identity.print_run == "99"
    assert identity.serial == ""
    assert "罗德里" in identity.players or identity.player_query == "罗德里"

    solo = parse_identity_from_auction_title("坎塞洛 94编")
    assert solo.print_run == "94"
    assert "坎塞洛" in solo.players or solo.player_query == "坎塞洛"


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
    assert "/99" in content
    assert "20/99" not in content
    assert "商家编码" not in content
    assert "153882661" not in content
