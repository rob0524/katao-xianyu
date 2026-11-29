import json
from pathlib import Path

from katao_xianyu.infrastructure.live_json_source import LiveJsonWinSource


class _FakeItemPage:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def fetch_main_image_url(self, item_id: str) -> str:
        self.calls.append(item_id)
        return f"https://images.cardhobby.com/{item_id}.jpg?imageView2/2/w/600"


def test_live_json_parses_title_when_list_json_missing(tmp_path: Path):
    results = tmp_path / "results" / "2026-11-27-BAJIAO57-LIVE"
    results.mkdir(parents=True)
    (results / "live-summary.json").write_text(
        json.dumps(
            {
                "wins": [
                    {
                        "id": "153912665",
                        "title": "2021 Panini Immaculate 爱咪咪 89/99编 物料 签字 罗德里",
                        "final_price": "292",
                        "outcome": "won",
                        "image": "",
                        "identity": {
                            "year": "",
                            "brand": "",
                            "series": "",
                            "player": [],
                        },
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    runs = tmp_path / "runs"
    runs.mkdir()
    fake = _FakeItemPage()
    source = LiveJsonWinSource(
        tmp_path / "results",
        runs,
        item_page=fake,  # type: ignore[arg-type]
        resolve_missing_images=True,
    )
    wins = source.list_wins()
    assert len(wins) == 1
    card = wins[0]
    assert card.identity.brand == "Panini"
    assert card.identity.year == "2021"
    assert "罗德里" in (card.identity.player_query, *card.identity.players)
    assert card.image_url.endswith("153912665.jpg?imageView2/2/w/600")
    assert fake.calls == ["153912665"]
