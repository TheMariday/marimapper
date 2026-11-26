"""Which LEDs a range expression asks for."""

import time

import pytest

from marimapper.led import MAX_LED_ID
from marimapper.ui.ranges import (
    BadRange,
    EXAMPLES,
    bounds,
    describe,
    problem,
    parse,
    selection,
)


def test_the_examples_from_the_box():
    assert parse("0-600") == list(range(0, 601))
    assert parse("0,45,100-200") == [0, 45] + list(range(100, 201))
    assert parse("100-300,400-404,6") == (
        [6] + list(range(100, 301)) + list(range(400, 405))
    )


def test_both_ends_are_included():
    # 0-600 meaning 600 LEDs would surprise anyone who has counted a strip
    assert parse("0-2") == [0, 1, 2]
    assert len(parse("0-600")) == 601


def test_a_single_led():
    assert parse("7") == [7]


def test_a_range_of_one():
    assert parse("7-7") == [7]


def test_order_does_not_matter():
    assert parse("100-200,5") == parse("5,100-200")


def test_duplicates_and_overlaps_collapse():
    assert parse("5,5,5") == [5]
    assert parse("0-10,5-15") == list(range(0, 16))
    assert parse("0-10,3") == list(range(0, 11))


def test_whitespace_is_tolerated():
    assert parse(" 0 - 4 , 9 ") == [0, 1, 2, 3, 4, 9]
    assert parse("0-4,\t9") == [0, 1, 2, 3, 4, 9]


def test_empty_asks_for_nothing():
    assert parse("") == []
    assert parse("   ") == []
    assert parse(",,") == []


def test_trailing_comma_is_forgiven():
    assert parse("1,2,") == [1, 2]


@pytest.mark.parametrize(
    "text, complaint",
    [
        ("banana", "not a number"),
        ("1,banana", "not a number"),
        ("1-", "missing one end"),
        ("-5", "missing one end"),
        ("1-2-3", "too many dashes"),
        ("10-5", "counts backwards"),
    ],
)
def test_nonsense_is_refused_with_a_reason(text, complaint):
    with pytest.raises(BadRange, match=complaint):
        parse(text)


def test_a_backwards_range_says_how_to_write_it():
    with pytest.raises(BadRange, match="5-10"):
        parse("10-5")


def test_the_part_at_fault_is_named():
    with pytest.raises(BadRange, match="banana"):
        parse("0-10,banana,20")


# ------------------------------------------------------------- describing


def test_it_says_how_many_and_how_far():
    assert describe("0-600") == "_601 LEDs, 0 to 600_"


def test_one_led_is_named_not_counted():
    assert describe("7") == "_LED 7_"


def test_nothing_selected_says_so():
    assert describe("") == f"**No LEDs selected.** {EXAMPLES}"


def test_a_mistake_is_explained_rather_than_counted():
    assert "not a number" in describe("banana")


def test_a_mistake_comes_with_examples_of_what_works():
    """Bench step S2: say what can be typed, not just what's wrong."""
    assert describe("0-12a") == (
        f"**'0-12a' is not a number or a range of them.** {EXAMPLES}"
    )


# --------------------------------------------- past the end of the strip


def test_leds_the_backend_does_not_have_make_the_range_wrong():
    """Bench step S12: refused, rather than quietly scanning less."""
    assert (
        problem("0-9999", available=9600) == "LEDs only go up to 9599 on this backend"
    )
    assert describe("0-9999", available=9600) == (
        "**LEDs only go up to 9599 on this backend.**"
    )


def test_a_range_that_fits_has_no_problem():
    assert problem("0-127", available=128) == ""
    assert problem("0-127") == "", "no backend: only how it is written counts"


def test_a_backend_with_no_leds_says_so():
    assert problem("0-9", available=0) == "This backend reports no LEDs"


# ----------------------------------------------- half-typed, not yet wrong


def test_a_selection_is_what_the_text_asks_for():
    from marimapper.ui.ranges import selection

    assert selection("0-100,200-300") == parse("0-100,200-300")


def test_a_half_typed_range_selects_nothing_rather_than_raising():
    from marimapper.ui.ranges import selection

    assert selection("0-") == []
    assert selection("banana") == []


# ------------------------------------ writing a set of LEDs back out as a range


def test_a_run_is_written_as_a_span():
    from marimapper.ui.ranges import to_text

    assert to_text([0, 1, 2, 3]) == "0-3"


def test_a_lone_led_is_written_on_its_own():
    from marimapper.ui.ranges import to_text

    assert to_text([7]) == "7"
    assert to_text([2, 5, 9]) == "2,5,9"


def test_runs_and_singles_mix():
    from marimapper.ui.ranges import to_text

    assert to_text([0, 1, 2, 10, 20, 21]) == "0-2,10,20-21"


def test_nothing_is_written_as_nothing():
    from marimapper.ui.ranges import to_text

    assert to_text([]) == ""


def test_what_comes_out_asks_for_what_went_in():
    from marimapper.ui.ranges import to_text

    for leds in ([0], [0, 1], [5, 3, 1], list(range(600)), [0, 2, 4, 100, 101, 102]):
        assert parse(to_text(leds)) == sorted(set(leds))


# ------------------------------------------------- how far a range may reach


def test_a_range_past_the_highest_led_there_is_is_refused():
    """A range is held as every id in it, so a mistyped zero is gigabytes."""
    with pytest.raises(BadRange, match="the most Marimapper will scan"):
        parse(f"0-{MAX_LED_ID + 1}")

    with pytest.raises(BadRange, match="the most Marimapper will scan"):
        parse(str(MAX_LED_ID + 1))


def test_the_highest_led_there_is_is_still_allowed():
    assert parse(str(MAX_LED_ID)) == [MAX_LED_ID]


def test_a_range_too_big_to_scan_is_swallowed_while_it_is_typed():
    """selection() runs from render, on every state change, so it must not
    build what parse() would refuse. One past the limit rather than the
    hundred billion that provoked this, so a regression fails rather than
    takes the machine with it."""
    assert selection(f"0-{MAX_LED_ID + 1}") == []


def test_a_strip_sized_range_is_unaffected():
    assert len(parse("0-600")) == 601


# ------------------------------------- how far a range reaches, done cheaply


def test_bounds_are_the_ends_of_what_was_asked_for():
    assert bounds("0-600") == (0, 600)
    assert bounds("100-300,400-404,6") == (6, 404)
    assert bounds("45") == (45, 45)


def test_bounds_of_nothing_are_nothing():
    assert bounds("") is None
    assert bounds("   ") is None


def test_bounds_of_something_that_is_not_a_range_are_nothing():
    """Drawn while it is being typed, like selection() beside it."""
    assert bounds("rubbish") is None
    assert bounds("0-") is None


def test_bounds_agree_with_the_range_itself():
    for text in ("0-600", "100-300,400-404,6", "45", "7-9,1-3"):
        leds = parse(text)
        assert bounds(text) == (leds[0], leds[-1]), text


def test_bounds_do_not_build_the_range():
    """The whole reason it exists: the signature asks for this every render."""
    started = time.time()

    assert bounds(f"0-{MAX_LED_ID}") == (0, MAX_LED_ID)

    assert time.time() - started < 0.05, "it built the range to measure it"


def test_a_range_past_the_backend_s_last_led_selects_nothing():
    """No strip is drawn for LEDs the backend doesn't have."""
    assert selection("0-9999", available=9600) == []
    assert selection("0-9", available=10) == list(range(10))
    assert selection("0-9999") == list(range(10000)), "nothing connected"


def test_the_ceiling_says_it_is_marimapper_s_not_the_hardware_s():
    said = problem("0-2000000")
    assert "1,000,000" in said and "Marimapper" in said
