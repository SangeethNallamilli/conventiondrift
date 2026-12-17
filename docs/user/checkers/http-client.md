# `http-client` checker

Compares calls made through four Python HTTP libraries: `requests`, `httpx`, `aiohttp` and `urllib.request`. Rule sentences name at least one of those libraries.

Examples: "Use httpx for HTTP calls."; "Use httpx, not requests."; "Never use requests."; "Prefer aiohttp over requests."

## What it detects

A call or client construction resolves through the imports at the top level of the same file, then is counted as one site for its library. Imports alone are not sites.

| Option | Calls and constructions counted |
|---|---|
| `requests` | `get`, `post`, `put`, `patch`, `delete`, `head`, `options`, `request`, `Session()`, `session()` |
| `httpx` | the same verbs plus `stream`, `Client()`, `AsyncClient()` |
| `aiohttp` | `ClientSession()`, `request()` |
| `urllib` | `urllib.request.urlopen()`, `urllib.request.urlretrieve()` |

Top-level `import`, `import ... as`, `from ... import ...` and `from ... import ... as ...` forms are followed, including imports inside a module-level `if`, `try`, `with`, loop or match.

## Limits

- Method calls on variables such as `session.get(...)` or `client.post(...)` are not seen; the client construction is the site.
- Star imports (`from requests import *`) and relative imports are not followed.
- Imports inside a function, class or lambda are not followed.
- `urllib3` and `http.client` are not counted, and names not in the table above such as `requests.codes` or `httpx.URL(...)` are not sites.
- A name rebound after its import is still read as the import. If two top-level imports bind the same name (for example a `try`/`except` import fallback), the last import is used.
- In a rule, `requests` is treated as the library only when it looks like one: backticked, followed by "library", "package", "module" or "lib", at a cue such as "use" or "not", or in a list that a cue anchors. Otherwise it is read as an ordinary noun, so "Always set a timeout on requests." names no library.

## How to silence it

- **Silence one rule:** use the inline marker or a config `ignore` entry by `file` and `line` or by `text`.
- **Rewrite an ambiguous sentence:** name the library explicitly, for example "Use `requests` for HTTP calls."
- **Exclude paths:** add a path or glob under `exclude` in `.conventiondrift.yml`, or use the Action's `exclude` input or the CLI `--exclude` flag.
- **Disable the checker:** set `checkers.http-client.enabled: false`.
