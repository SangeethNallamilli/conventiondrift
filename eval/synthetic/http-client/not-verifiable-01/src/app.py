import requests


def fetch(url: str) -> None:
    requests.get(url + "/1")
    requests.get(url + "/2")
