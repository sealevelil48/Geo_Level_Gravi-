"""Field-ID -> DB-name translation order: B is ב first, BT only second."""
from types import SimpleNamespace

from core_logic.engine.point_normalizer import PointNormalizer as PN


def rec(name, num=None, ot=None):
    return SimpleNamespace(name=name, mispar_nekuda=num, ot_nekuda=ot,
                           mispar_nekuda_kfula=None, ot_nekuda_kfula=None)


def test_primary_candidates_have_hebrew_bet_not_bt():
    c = PN.generate_search_candidates("1111B")
    assert "1111ב" in c
    assert "1111BT" not in c          # BT is never a first-choice search


def test_fallback_is_bt_for_trailing_b():
    assert PN.fallback_candidates("1111B") == ["1111BT"]
    assert PN.fallback_candidates("1111/B") == ["1111BT"]
    assert PN.fallback_candidates("1111MPI") == []
    assert PN.fallback_candidates("PKT26") == []


def test_name_rank_orders_bet_before_bt_before_others():
    bet = rec("1111/ב", 1111, "ב")
    bt = rec("1111/BT", 1111, "BT")
    other = rec("11111/BT", 11111, "BT")
    ranks = [PN.name_rank("1111B", r) for r in (bet, bt, other)]
    assert ranks[0] < ranks[1] < ranks[2]


def test_sorting_candidates_puts_bet_first():
    recs = [rec("6607/BT", 6607, "BT"), rec("607/BT", 607, "BT"), rec("607/ב", 607, "ב")]
    recs.sort(key=lambda r: PN.name_rank("607B", r))
    assert recs[0].name == "607/ב"
    assert recs[1].name == "607/BT"
