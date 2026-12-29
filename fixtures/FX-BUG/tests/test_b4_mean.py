from b4_mean import mean


def test_mean_of_one_and_two():
    assert mean([1, 2]) == 1.5


def test_mean_of_three_values():
    assert mean([2, 4, 9]) == 5.0
