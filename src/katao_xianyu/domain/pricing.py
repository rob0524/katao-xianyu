from __future__ import annotations


def suggest_price_fen(
    cost_fen: int,
    *,
    markup_ratio: float = 1.5,
    markup_fen: int = 0,
) -> int:
    """Suggest listing price in fen. Never below cost."""
    if cost_fen <= 0:
        return max(1, markup_fen)
    priced = int(round(cost_fen * markup_ratio)) + max(0, markup_fen)
    return max(cost_fen, priced, 1)


def floor_price_fen(hammer_fen: int, extra_fen: int = 0) -> int:
    """Cost floor in fen. Default is the hammer price plus an optional extra."""
    return max(0, int(hammer_fen) + max(0, int(extra_fen)))


def resolve_floor_fen(*, hammer_fen: int, cost_fen: int, extra_fen: int = 0) -> int:
    """Use a manually stored floor when it differs from the hammer; else hammer + extra."""
    hammer = max(0, int(hammer_fen))
    stored = max(0, int(cost_fen))
    if stored > 0 and hammer > 0 and stored != hammer:
        return stored
    base = hammer if hammer > 0 else stored
    return floor_price_fen(base, extra_fen)


def next_price_fen(current_fen: int, *, discount: float = 0.9, floor_fen: int) -> int:
    """One discount step, rounded to fen, never below the floor."""
    stepped = int(round(int(current_fen) * discount))
    return max(stepped, int(floor_fen))


def price_after_steps(
    current_fen: int,
    steps: int,
    *,
    discount: float = 0.9,
    floor_fen: int,
) -> int:
    """Apply `steps` discounts, then clamp to the floor once."""
    target = int(current_fen)
    for _ in range(max(0, int(steps))):
        target = int(round(target * discount))
    return max(target, int(floor_fen))
