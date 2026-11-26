import numpy as np

# The shortest a look for one LED may be. Learned from quick answers, the
# timeout would shrink below one frame, and one slow or stale frame would be a
# missed LED. About seven frames at 30fps; only a hidden LED pays for it.
MIN_TIMEOUT_SECONDS = 0.25


class TimeoutController:

    def __init__(
        self,
        sample_size_min=10,
        sample_size_max=20,
        default_timeout_sec=1.0,
        percentile=90,
        multiplier=1.5,
        min_timeout_sec=MIN_TIMEOUT_SECONDS,
    ):
        self._response_times = []
        self._sample_size_min = sample_size_min
        self._sample_size_max = sample_size_max
        self._percentile = percentile
        self._multiplier = multiplier
        self._min_timeout = min_timeout_sec
        self.timeout = max(default_timeout_sec, min_timeout_sec)

    def add_response_time(self, response_time):
        self._response_times.append(response_time)
        self._response_times = self._response_times[-self._sample_size_max :]

        self.update_timeout()

    def update_timeout(self):
        if len(self._response_times) >= self._sample_size_min:
            learned = (
                np.percentile(self._response_times, self._percentile) * self._multiplier
            )
            self.timeout = max(float(learned), self._min_timeout)
