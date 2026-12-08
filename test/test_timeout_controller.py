from marimapper.timeout_controller import TimeoutController


def test_timeout_controller_with_not_enough_samples():
    default_timeout = 1.0
    tc = TimeoutController(default_timeout_sec=default_timeout)
    [tc.add_response_time(i) for i in range(9)]

    assert tc.timeout == default_timeout


def test_timeout_controller_basic():

    response_times = [0.2, 0.2, 0.2, 0.2, 0.2, 0.2, 0.2, 0.2, 0.2, 1.0]

    tc = TimeoutController(percentile=90, multiplier=1.0)

    [tc.add_response_time(timeout) for timeout in response_times]

    assert tc.timeout < 0.3


def test_timeout_controller_rolling_buffer():

    response_times = [1000, 0.2, 0.2, 0.2, 0.2, 0.2, 0.2, 0.2, 0.2, 0.2, 0.2]

    # no floor here: this is about which samples count, not how low it goes
    tc = TimeoutController(
        sample_size_max=len(response_times) - 1,
        percentile=90,
        multiplier=1.0,
        min_timeout_sec=0.0,
    )

    [tc.add_response_time(timeout) for timeout in response_times]

    assert tc.timeout == 0.2


def test_a_camera_that_answers_at_once_does_not_teach_a_timeout_below_the_floor():
    """Instant answers would otherwise shrink it below one frame."""
    from marimapper.timeout_controller import MIN_TIMEOUT_SECONDS

    tc = TimeoutController()
    for _ in range(20):
        tc.add_response_time(0.001)

    assert tc.timeout == MIN_TIMEOUT_SECONDS


def test_slow_answers_still_raise_it_above_the_floor():
    tc = TimeoutController(percentile=90, multiplier=1.5)
    for _ in range(20):
        tc.add_response_time(0.4)

    assert tc.timeout == 0.4 * 1.5


def test_the_starting_timeout_is_never_below_the_floor_either():
    assert (
        TimeoutController(default_timeout_sec=0.01, min_timeout_sec=0.25).timeout
        == 0.25
    )
