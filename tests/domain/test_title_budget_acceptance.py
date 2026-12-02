"""2026-12-02 acceptance: 5 real auction titles ≤60 goofish_len with correct players."""

from katao_xianyu.domain.auction_title_parse import parse_identity_from_auction_title
from katao_xianyu.domain.listing_copy import goofish_len, validate_listing_copy
from katao_xianyu.domain.models import WonCard
from katao_xianyu.domain.title import build_content, build_title

_CASES = [
    (
        "154530477",
        "2026 Topps knockout欧冠淘汰盒 Joao Neves 本菲卡 若奥 内维斯 大巴黎 签字 06/99编 收藏必备 瑕疵如图",
        ("内维斯",),
    ),
    (
        "154489806",
        "2023-24 Panini Impeccable 英超 小真金 Pedro Neto 佩德罗Hee-chan Hwang 黄喜灿 双人 双窗物料切割 球衣 50/99编 收藏必备 瑕疵如图",
        ("佩德罗", "黄喜灿"),
    ),
    (
        "154738527",
        "2026 Topps Chrome 欧冠 Jamal Musiala 穆夏拉 穆西亚拉 拜仁 德国 小鹿斑比 签字 镭射签 镭射折 收藏必备 瑕疵如图",
        ("穆夏拉",),
    ),
    (
        "154738649",
        "2016 Panini Prizm 法国欧洲杯PZ Ivan Perisic 佩里西奇 国际米兰 佩剑 克罗地亚 阿贾克斯 埃因霍温 热刺 签字 收藏必备 瑕疵如图",
        ("佩里西奇",),
    ),
    (
        "154790472",
        "2025 Topps Chrome 欧冠 Noah Darvich 达尔维奇 巴萨 巴塞罗那 RC新秀 签字 113/199编 青折 收藏必备 瑕疵如图",
        ("达尔维奇",),
    ),
]


def test_five_wall_titles_within_goofish_budget_and_named():
    for item_id, auction, must_have in _CASES:
        identity = parse_identity_from_auction_title(auction)
        title = build_title(identity, fallback=item_id)
        content = build_content(
            WonCard(
                external_id=item_id,
                source_task="ACCEPT",
                auction_title=auction,
                cost_yuan=1.0,
                image_url="",
                identity=identity,
            )
        )
        assert goofish_len(title) <= 60, (item_id, title, goofish_len(title))
        for name in must_have:
            assert name in title, (item_id, title, name)
        assert "法国欧洲杯" not in title or "佩里西奇" in title
        if item_id == "154738649":
            assert "佩里西奇" in title
            # Must not replace the player with the tournament phrase alone.
            assert title.strip() != "2016 Panini Prizm 法国欧洲杯 签字"
        validate_listing_copy(title, content)
        assert "【商品说明】" in content  # 08d59c9 content template retained
