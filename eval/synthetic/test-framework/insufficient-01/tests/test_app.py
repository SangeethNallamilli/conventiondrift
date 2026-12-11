import unittest


class Test1(unittest.TestCase):
    def test_1(self) -> None:
        self.assertTrue(True)


def test_1() -> None:
    assert True
