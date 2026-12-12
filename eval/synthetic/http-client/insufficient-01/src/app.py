import requests
import urllib.request


def fetch(url: str) -> None:
    urllib.request.urlopen(url + "/1")
    requests.get(url + "/1")
