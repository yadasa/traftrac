from traftrac.video import frame_seconds


class Capture:
    def __init__(self, seconds):
        self.seconds = seconds

    def get(self, _key):
        return self.seconds * 1000


def test_variable_frame_timestamps_are_used_and_bad_end_timestamps_do_not_go_back():
    assert frame_seconds(Capture(1.9), 25, 25, 1.5) == 1.9
    assert frame_seconds(Capture(0), 25, 25, 1.5) > 1.5
    assert frame_seconds(Capture(float("nan")), 25, 25, 1.5) > 1.5
