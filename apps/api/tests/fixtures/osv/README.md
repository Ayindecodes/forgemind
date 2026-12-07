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
