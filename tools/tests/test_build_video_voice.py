from build_video_voice import place

SCRIPT = {"lead": 0.4, "gap": 0.5, "tail": 0.6}


def test_anchored_clause_starts_on_its_event_and_tail_holds() -> None:
    clauses = [{"atd": 0.3}, {"atd": 4.0}]
    scale, dur, spans = place(clauses, [2.0, 5.0], design=6.0, script=SCRIPT)
    assert scale == 1.0
    assert spans[1][0] == 4.0
    assert dur == 9.6  # held past design length, animation not stretched


def test_long_clause_stretches_animation_until_next_anchor_fits() -> None:
    clauses = [{"atd": 0.0}, {"atd": 2.0}]
    scale, _, spans = place(clauses, [3.5, 1.0], design=6.0, script=SCRIPT)
    assert scale > 1.0
    assert spans[1][0] >= spans[0][1] + SCRIPT["gap"] - 0.25


def test_target_compresses_animation_to_fixed_length() -> None:
    scale, dur, _ = place([{"atd": 0.0}], [2.0], design=8.0, script=SCRIPT, target=4.0)
    assert (scale, dur) == (0.5, 4.0)
