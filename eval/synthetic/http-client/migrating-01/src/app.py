import requests
import urllib.request


def fetch(url: str) -> None:
    urllib.request.urlopen(url + "/1")
    urllib.request.urlopen(url + "/2")
    urllib.request.urlopen(url + "/3")
    urllib.request.urlopen(url + "/4")
    urllib.request.urlopen(url + "/5")
    urllib.request.urlopen(url + "/6")
    requests.get(url + "/1")
    requests.get(url + "/2")
    requests.get(url + "/3")
    requests.get(url + "/4")
