# Offline OSV fixture

A tiny advisory database for tests. Layout matches what production keeps under
`FORGEMIND_OSV_DIR`:

```
dated                 # ISO date of the snapshot
npm/*.json            # or npm/all.zip
PyPI/…
```

`GHSA-35jh-r3h4-6jhm` covers lodash before 4.17.21. Pair with the lockfile
fixtures under `../lockfiles/{vulnerable,fixed}`.

`Go/GO-NOOP-1.json` and `PyPI/PYPI-NOOP-1.json` exist so scans that need those
ecosystems present are complete (not “unchecked”) in unit tests; they match
no real packages.
