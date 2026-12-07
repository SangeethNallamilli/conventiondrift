"""The sites that contradict the rule in AGENTS.md beside this file.

`action-e2e` names that instruction file through `INPUT_PATHS`, which is what makes this
directory part of a run; a normal analysis never reads it (see `.conventiondrift.yml`).
"""

import urllib.request

urllib.request.urlopen("http://x")
urllib.request.urlopen("http://x")
urllib.request.urlopen("http://x")
urllib.request.urlopen("http://x")
urllib.request.urlopen("http://x")
urllib.request.urlopen("http://x")
