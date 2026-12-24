import json
from pathlib import Path

from katao_xianyu.infrastructure.live_json_source import LiveJsonWinSource


def test_live_json_enriches_nested_list_json(tmp_path: Path):
    results = tmp_path / "results" / "2026-11-01-DEMO-LIVE"
    results.mkdir(parents=True)
    (results / "live-summary.json").write_text(
        json.dumps(
            {
                "wins": [
                    {
                        "id": "42",
                        "title": "【拔脚代卖】不要用",
                        "final_price": "12.5",
                        "outcome": "won",
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    nested = tmp_path / "runs" / "wt" / "worktree" / "results" / "demo"
    nested.mkdir(parents=True)
    (nested / "list.json").write_text(
        json.dumps(
            {
                "items": [
                    {
                        "id": "42",
                        "image": "https://images.cardhobby.com/x.jpg",
                        "identity": {
                            "brand": "Topps",
                            "player_query": "Demo Player",
                            "year_raw": "2025",
                        },
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    source = LiveJsonWinSource(tmp_path / "results", tmp_path / "runs")
    wins = source.list_wins()
    assert len(wins) == 1
    assert wins[0].image_url.endswith("x.jpg")
    assert wins[0].identity.brand == "Topps"
    assert wins[0].identity.player_query == "Demo Player"


def test_get_win_only_fetches_target_item_image(tmp_path: Path):
    results = tmp_path / "results" / "2026-11-01-DEMO-LIVE"
    results.mkdir(parents=True)
    (results / "live-summary.json").write_text(
        json.dumps(
            {
                "wins": [
                    {"id": "42", "title": "2025 Topps Chrome 罗德里", "final_price": "100"},
                    {"id": "99", "title": "2025 Topps Chrome 恩佐", "final_price": "200"},
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    fetched: list[str] = []

    class _FakeItemPage:
        def fetch_main_image_url(self, item_id: str) -> str:
            fetched.append(item_id)
            return f"https://images.cardhobby.com/{item_id}.jpg"

    source = LiveJsonWinSource(
        tmp_path / "results",
        tmp_path / "runs",
        item_page=_FakeItemPage(),  # type: ignore[arg-type]
    )
    card = source.get_win("42")
    assert card is not None
    assert card.external_id == "42"
    assert fetched == ["42"]
