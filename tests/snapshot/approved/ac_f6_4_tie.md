🧭 conventiondrift: this PR makes 1 agent rule stale

```
⚠️ AGENTS.md line 1: "Use requests for HTTP calls."
   Before this PR: 20 of 20 call sites used requests
   After this PR:  0 of 20 (removed in src/api.py)
   Agents treat this file as an instruction and will likely
   reintroduce requests in future changes.

   No single replacement: aiohttp and httpx are tied at 10 sites each.
```

1 rule changed status · 0 unchanged · details in the job summary
