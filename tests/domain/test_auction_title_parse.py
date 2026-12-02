from katao_xianyu.domain.auction_title_parse import parse_identity_from_auction_title
from katao_xianyu.domain.listing_copy import goofish_len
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


def test_parse_ferrantorres_not_kakawow():
    title = (
        "2025-26 卡卡沃 KAKAWOW 队盒 费兰 托雷斯 巴塞罗那 巴萨 西班牙 "
        "100编 物料 球衣卡 FERRAN 多图已拍看品"
    )
    identity = parse_identity_from_auction_title(title)
    assert identity.brand == "KAKAWOW"
    assert identity.player_query != "KAKAWOW"
    assert "KAKAWOW" not in identity.players
    assert (
        "FERRAN" in identity.players
        or identity.player_query == "FERRAN"
        or any("费兰" in p for p in identity.players)
    )
    assert any("费兰" in p for p in identity.players)
    assert "西班牙" in identity.nationalities
    assert "巴塞罗那" in identity.teams or "巴萨" in identity.teams
    assert identity.print_run == "100"
    assert "球衣卡" in identity.extras
    title_out = build_title(identity, fallback="154149147")
    assert goofish_len(title_out) <= 60
    assert "KAKAWOW" in title_out
    assert "费兰" in title_out or "FERRAN" in title_out


def test_parse_mbeumo_not_incredible():
    title = (
        "2026 Futera Incredible 福特拉手提 Bryan Mbeumo 姆伯莫 布伦特福德 曼联 "
        "喀麦隆 2/3编 超低编 物料切割 球衣 GU落场 收藏必备 瑕疵如图"
    )
    identity = parse_identity_from_auction_title(title)
    assert identity.brand == "Futera"
    assert identity.series == "Incredible"
    assert identity.player_query != "Incredible"
    assert "Incredible" not in identity.players
    assert (
        "Bryan Mbeumo" in identity.players
        or identity.player_query == "Bryan Mbeumo"
    )
    assert "姆伯莫" in identity.players
    assert "喀麦隆" in identity.nationalities
    assert "布伦特福德" in identity.teams or "曼联" in identity.teams
    assert identity.print_run == "3"
    assert "超低编" in identity.extras or "物料切割" in identity.extras
    title_out = build_title(identity, fallback="154412451")
    assert goofish_len(title_out) <= 60
    assert "Incredible" in title_out
    assert "Mbeumo" in title_out or "姆伯莫" in title_out


def test_parse_dual_players_pedro_hwang():
    title = (
        "【拔脚代卖】2023-24 Panini Impeccable 英超 小真金 Pedro Neto "
        "佩德罗Hee-chan Hwang 黄喜灿 双人 双窗物料切割 球衣 50/99编 "
        "收藏必备 瑕疵如图｜拔脚绿豆G158"
    )
    identity = parse_identity_from_auction_title(title)
    assert "Pedro Neto" in identity.players or "Neto" in identity.player_query
    assert "黄喜灿" in identity.players
    assert "佩德罗" in identity.players
    joined = " ".join(identity.players)
    assert "双人" not in joined
    assert "双窗" not in joined
    assert "Hee-chan" in joined or "Hwang" in joined
    title_out = build_title(identity, fallback="154489806")
    assert "黄喜灿" in title_out
    assert "双人" not in title_out or title_out.index("黄喜灿") < title_out.index("双人")
    assert goofish_len(title_out) <= 60


def test_parse_ramos_rejects_road_and_tail_noise():
    title = (
        "2025-26 【腕龙代卖】 #腕龙亦风ZX2# Panini Donruss 世界杯之路 杜蕾斯 "
        "贡萨洛 拉莫斯 巴黎圣日耳曼 葡萄牙 尾编 25/25编 紫mojo折 GONÇALO RAMOS"
    )
    identity = parse_identity_from_auction_title(title)
    joined = " ".join(identity.players)
    assert "之路" not in joined
    assert "尾编" not in identity.players
    assert "贡萨洛" in joined and "拉莫斯" in joined
    assert identity.teams == ("巴黎圣日耳曼",)


def test_parse_neves_rejects_knockout_box_glue():
    title = (
        "【拔脚代卖】2026 Topps knockout欧冠淘汰盒 Joao Neves 本菲卡 若奥 内维斯 "
        "大巴黎 签字 06/99编 收藏必备 瑕疵如图｜拔脚很快BQ33"
    )
    identity = parse_identity_from_auction_title(title)
    joined = " ".join(identity.players)
    assert "淘汰盒" not in joined
    assert "若奥" in joined and "内维斯" in joined
    assert identity.series == "Knockout"
    assert "大巴黎" in identity.teams and "本菲卡" in identity.teams


def test_parse_gimenez_keeps_five_char_cn_name():
    title = (
        "【拔脚代卖】2023 Panini Immaculate 爱咪咪 Jose Maria Gimenez "
        "何塞希门尼斯 吉梅内斯 马竞  乌拉圭 大窗物料切割 48/99编 "
        "收藏必备 瑕疵如图｜拔脚曼波E46"
    )
    identity = parse_identity_from_auction_title(title)
    assert "何塞希门尼斯" in identity.players
    joined = " ".join(identity.players)
    assert "大窗" not in joined
    assert "何塞" not in identity.players  # not split off the 5-char name


def test_parse_ferran_dedupes_barca_alias():
    title = (
        "2025-26 卡卡沃 KAKAWOW 队盒 费兰 托雷斯 巴塞罗那 巴萨 西班牙 "
        "100编 物料 球衣卡 FERRAN 多图已拍看品"
    )
    identity = parse_identity_from_auction_title(title)
    assert identity.teams == ("巴塞罗那",)


def test_parse_debruyne_keeps_team_order():
    title = (
        "2024 Topps Stadium Club Chrome 竞技场 Kevin De Bruyne 凯文 德布劳内 "
        "丁丁 比利时 曼城 那不勒斯 签字 会员盒独占 变化版 橙棱镜折 25编"
    )
    identity = parse_identity_from_auction_title(title)
    assert identity.teams == ("曼城", "那不勒斯")
    assert "丁丁" in identity.nicknames


def test_football_star_card_not_player():
    identity = parse_identity_from_auction_title("2024 Topps 足球球星卡 Messi 梅西")
    assert "足球球星卡" not in identity.players
    assert "球星卡" not in identity.players
    assert "Messi" in identity.players or "梅西" in identity.players


def test_title_within_goofish_budget_keeps_core_fields():
    title = (
        "2023-24 Panini Immaculate Harry Kane 爱咪咪 英格兰 热刺 拜仁 凯恩 "
        "签字 完美签 物料 亲穿 镜面 99编"
    )
    identity = parse_identity_from_auction_title(title)
    title_out = build_title(identity, fallback="x")
    assert goofish_len(title_out) <= 60
    assert "/99" in title_out
    assert "89/99" not in title_out
    assert "凯恩" in title_out
    # Extras may be dropped under the 60 budget; still parse into identity.
    assert "完美签" in identity.extras or "亲穿" in identity.extras or "镜面" in identity.extras


def test_savinho_title_sample_fields():
    title = (
        "2025 Topps Merlin 梅林 Savinho 萨维尼奥 巴西 曼城 签字 "
        "patch球皮切割 物料 银折 大比例SSP"
    )
    identity = parse_identity_from_auction_title(title)
    assert identity.brand == "Topps"
    assert "Savinho" in identity.players or identity.player_query == "Savinho"
    assert "萨维尼奥" in identity.players
    assert "巴西" in identity.nationalities
    assert "曼城" in identity.teams
    assert "大比例SSP" in identity.extras or "patch球皮切割" in identity.extras
    title_out = build_title(identity, fallback="154446334")
    assert goofish_len(title_out) <= 60
    assert "Savinho" in title_out
    assert "萨维尼奥" in title_out

