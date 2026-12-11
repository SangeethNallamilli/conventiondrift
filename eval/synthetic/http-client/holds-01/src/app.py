import requests


def fetch(url: str) -> None:
    requests.get(url + "/1")
    requests.get(url + "/2")
    requests.get(url + "/3")
    requests.get(url + "/4")
    requests.get(url + "/5")
    requests.get(url + "/6")
