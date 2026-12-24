# R2: npm audit triage for web/ (2026-12-24)

Commands run in `web/` after `npm ci`; no dependency or lockfile change (`git status` clean).

| Question | Answer |
|---|---|
| Package | `vite` 8.3.5 (direct devDependency, `^8.3.5`; vulnerable range 8.3.0 - 8.3.6) |
| Advisory | GHSA-p4f5-76q4-ffq7, "Vite: Network-exposed development server permits remote code execution", severity critical (CWE-116; npm reports no CVSS score) |
| Dev-only or shipped? | Dev-only. `npm audit --omit=dev` -> `found 0 vulnerabilities`. The flaw is in the dev server, not in the `vite build` output. |
| Dependency path | `explainer-video-web` -> `vite` (direct). `@vitejs/plugin-react@6.2.1` depends on the same deduped copy but is not itself flagged. No transitive vulnerable packages (`effects: []`). |
| Exposure here | `npm run dev` and `preview` bind `--host 127.0.0.1` (web/package.json), so the dev server is not network-exposed by default. |
| Non-breaking fix? | Yes. First patched release is 8.3.7; `npm audit fix --dry-run` resolves `vite@8.4.5` (within the existing `^8.3.5` range, no semver-major) plus 6 changed / 1 removed rolldown/oxc sub-packages. |
| Dependabot PR #69 | Covers it: "bump vite from 8.3.5 to 8.4.5 in /web" (changes `web/package.json` and `web/package-lock.json`). It is open. Merging it clears the advisory. |

## Key output
```
$ npm audit --omit=dev
found 0 vulnerabilities

$ npm audit
vite  8.3.0 - 8.3.6
Severity: critical
Vite: Network-exposed development server permits remote code execution - https://github.com/advisories/GHSA-p4f5-76q4-ffq7
fix available via `npm audit fix`
1 critical severity vulnerability

$ npm audit fix --dry-run   (placeDep: vite@8.4.5 REPLACE, want ^8.3.5)
```

## Recommendation
Review and merge Dependabot PR #69 (needs `npm run build` check on its branch). Nothing to fix in this issue.

## Not covered
Did not build or run the app on vite 8.4.5; that is PR #69's check.
