from app.core.frontier import (
    ColdCells,
    EmptyCells,
    PriorityFrontier,
    TermStats,
    YieldMonitor,
    cell_priority,
    has_full_results,
    new_id_ratio,
    should_subdivide,
)
from app.services.search_strategy import Cell, CellQuery


def _cards(n, prefix="p"):
    return [{"place_id": f"{prefix}{i}"} for i in range(n)]


def test_saturated_cell_with_all_new_is_subdivided():
    assert should_subdivide(_cards(40), False, False, 0, set()) is True


def test_capped_cell_with_enough_cards_and_new_is_subdivided():
    assert should_subdivide(_cards(25), False, True, 1, set()) is True


def test_capped_cell_with_few_cards_is_not_subdivided():
    assert should_subdivide(_cards(10), False, True, 1, set()) is False
    assert has_full_results(_cards(10), True) is False
    assert has_full_results(_cards(25), True) is True
    assert has_full_results(_cards(40), False) is True


def test_exhausted_cell_is_never_subdivided():
    assert should_subdivide(_cards(40), True, True, 0, set()) is False


def test_max_depth_stops_subdivision():
    assert should_subdivide(_cards(40), False, True, 4, set()) is False
    assert should_subdivide(_cards(40), False, True, 3, set()) is True


def test_known_cards_do_not_trigger_subdivision():
    cards = _cards(40)
    seen = {card["place_id"] for card in cards}
    assert should_subdivide(cards, False, True, 0, seen) is False


def test_min_new_ratio_boundary():
    cards = _cards(40)
    seen = {card["place_id"] for card in cards[6:]}
    assert new_id_ratio(cards, seen) == 6 / 40
    assert should_subdivide(cards, False, True, 0, seen) is True
    seen_more = {card["place_id"] for card in cards[5:]}
    assert new_id_ratio(cards, seen_more) == 5 / 40
    assert should_subdivide(cards, False, True, 0, seen_more) is False


def test_empty_or_keyless_cards_do_not_subdivide():
    assert should_subdivide([], False, True, 0, set()) is False
    assert should_subdivide([{"nome": "sem id"}], False, True, 0, set()) is False


def test_url_is_used_when_place_id_missing():
    cards = [{"url": f"u{i}"} for i in range(40)]
    assert should_subdivide(cards, False, False, 0, set()) is True


def test_yield_monitor_requires_min_queries_and_full_window():
    monitor = YieldMonitor(window=3, min_ratio=0.1, min_queries=3)
    monitor.record(0, 10)
    monitor.record(0, 10)
    assert monitor.should_stop() is False
    monitor.record(0, 10)
    assert monitor.should_stop() is True


def test_yield_monitor_keeps_running_with_new_results():
    monitor = YieldMonitor(window=2, min_ratio=0.1, min_queries=2)
    monitor.record(5, 10)
    monitor.record(1, 10)
    assert monitor.ratio() == 0.3
    assert monitor.should_stop() is False


def test_yield_monitor_empty_window():
    monitor = YieldMonitor()
    assert monitor.ratio() == 0.0
    assert monitor.should_stop() is False


def test_priority_frontier_orders_by_score_and_dedupes():
    frontier = PriorityFrontier()
    c1 = Cell(-22.74, -45.59, 15.0, 0)
    c2 = Cell(-22.80, -45.65, 15.0, 0)
    q_low = CellQuery("pousada", c1, "u1")
    q_high = CellQuery("hotel", c2, "u2")
    q_dup = CellQuery("Pousada", c1, "u1b")

    assert frontier.push(q_low, 0.2) is True
    assert frontier.push(q_high, 0.9) is True
    assert frontier.push(q_dup, 1.0) is False
    assert len(frontier) == 2

    assert frontier.pop() == q_high
    assert frontier.pop() == q_low
    assert cell_priority(0.8, 0, 0.0, 30.0) > cell_priority(0.2, 1, 20.0, 30.0)
    assert cell_priority(0.0, 0, 30.0, 30.0, phase=1) > cell_priority(
        1.0, 0, 0.0, 30.0, phase=2
    )


def test_term_stats_marks_dead_terms():
    stats = TermStats()
    for _ in range(5):
        stats.record("vista", 0, 10)
    assert stats.is_dead("vista") is False
    stats.record("vista", 0, 10)
    assert stats.is_dead("Vista") is True
    assert stats.is_dead("pousada") is False

    stats.mark_noisy("pousada com piscina")
    assert stats.is_dead("Pousada com Piscina") is True


def test_cold_cells_skips_derived_and_empty_cell_terms():
    cold = ColdCells()
    cold.mark_cold("c1", "pousada")
    assert cold.is_cold("c1", "pousada", ["pousada", "hotel"]) is True
    assert cold.is_cold("c1", "pousada romântica", ["pousada", "hotel"]) is True
    assert cold.is_cold("c1", "hotel", ["pousada", "hotel"]) is False
    assert cold.is_cold("c1", "vista", ["pousada", "hotel"]) is False

    cold.mark_cold("c1", "hotel")
    assert cold.is_cold("c1", "vista", ["pousada", "hotel"]) is True
    assert cold.is_cold("c2", "pousada", ["pousada", "hotel"]) is False


def test_cell_priority_sweeps_cells_per_term_before_next_term():
    first_term_edge = cell_priority(1.0, 0, 30.0, 30.0, phase=1, term_rank=0.0)
    second_term_center = cell_priority(1.0, 0, 0.0, 30.0, phase=1, term_rank=0.9)
    assert first_term_edge > second_term_center


def test_term_stats_ranks_by_new_leads_per_search():
    stats = TermStats(stop_window=3)
    stats.record("ruim", 0, 10)
    stats.record("ruim", 0, 10)
    stats.record("bom", 4, 10)
    stats.record("medio", 1, 10)
    assert stats.new_per_query("bom") == 4.0
    assert stats.ranked_terms(["ruim", "medio", "bom"]) == [
        "bom",
        "medio",
        "ruim",
    ]
    # Termo ainda não medido herda a média e não é penalizado.
    ranked = stats.ranked_terms(["ruim", "medio", "bom", "novo"])
    assert ranked[-1] == "ruim"
    assert "novo" in ranked[:3]


def test_term_stats_stops_after_k_cells_without_new_leads():
    stats = TermStats(stop_window=3)
    stats.record("vista", 0, 10)
    stats.record("vista", 0, 0)
    assert stats.should_stop_recent("vista") is False
    stats.record("vista", 0, 8)
    assert stats.should_stop_recent("vista") is True
    stats.mark_stopped("vista")
    assert stats.is_stopped("Vista") is True
    assert stats.is_dead("vista") is True


def test_term_stats_keeps_term_when_recent_window_has_new():
    stats = TermStats(stop_window=3)
    stats.record("hotel", 0, 10)
    stats.record("hotel", 0, 10)
    stats.record("hotel", 2, 10)
    assert stats.should_stop_recent("hotel") is False


def test_priority_frontier_reorders_and_drops_terms():
    c1 = Cell(-22.74, -45.59, 15.0, 0)
    c2 = Cell(-22.80, -45.65, 15.0, 0)
    q_a = CellQuery("a", c1, "ua")
    q_b = CellQuery("b", c2, "ub")

    frontier = PriorityFrontier()
    frontier.push(q_a, 0.1)
    frontier.push(q_b, 0.9)
    assert frontier.pop() == q_b
    moved = frontier.reorder(
        lambda query: 1.0 if query.term == "a" else 0.0
    )
    assert moved == 1

    frontier = PriorityFrontier()
    frontier.push(q_a, 0.1)
    frontier.push(q_b, 0.9)
    moved = frontier.reorder(
        lambda query: 1.0 if query.term == "a" else 0.0
    )
    assert moved == 2
    assert frontier.pop() == q_a

    frontier = PriorityFrontier()
    frontier.push(q_a, 0.1)
    frontier.push(q_b, 0.9)
    removed = frontier.drop(lambda query: query.term == "a")
    assert removed == 1
    assert frontier.pop() == q_b


def test_empty_cells_skips_after_top_terms_return_zero():
    cells = EmptyCells(top_terms=2)
    key = (-22.7395, -45.5910, 15.0)
    cells.record_zero(key, "pousada")
    ranked = ["pousada", "hotel", "vista"]
    assert cells.should_skip(key, "hotel", ranked) is False
    cells.record_zero("-22.7395,-45.5910,15.00", "hotel")
    assert cells.should_skip(key, "vista", ranked) is True
    assert cells.maybe_mark_empty(key, ranked) is True
    assert cells.is_empty(key) is True
    assert cells.maybe_mark_empty(key, ranked) is False


def test_empty_cells_accepts_cached_string_key():
    cells = EmptyCells(top_terms=2)
    cells.mark_empty("-22.7395,-45.5910,15.00")
    assert cells.is_empty((-22.7395, -45.591, 15.0)) is True
    assert cells.should_skip((-22.7395, -45.591, 15.0), "pousada", []) is True
