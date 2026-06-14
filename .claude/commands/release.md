---
description: Cut a new CCD release — update docs, CHANGELOG, tag, and push
---

Help me cut a new CCD release. Follow these steps exactly:

## 1. Determine the version number

If the user provided a version (e.g. `/release v1.3.0`), use it. Otherwise ask.
Check `git tag --sort=-version:refname | head -3` to confirm what the previous version was.

## 2. Summarize what changed

Run `git log $(git describe --tags --abbrev=0)..HEAD --oneline` to see all commits since the last tag.
Group them into Added / Changed / Fixed / Documentation for the CHANGELOG.

## 3. Update CHANGELOG.md

Add a new top-level section in CHANGELOG.md:

```
## [vX.Y.Z] — YYYY-MM-DD

### Added
- ...

### Changed
- ...

### Fixed
- ...

### Documentation
- ...
```

Use today's date. Reference GitHub issue numbers where known (e.g. `closes #23`).

## 4. Update docs/roadmap.md

Find the section for this version and add a status footer:
`> **Status:** All items implemented in vX.Y.Z. GitHub issues #N–#M closed.`

## 5. Update docs/known-issues.md

Move any issues resolved in this release from "Active Issues" to the dated resolved table.
Format: `| YYYY-MM-DD | Issue description | Fix summary |`

## 6. Commit the docs

```bash
git add CHANGELOG.md docs/roadmap.md docs/known-issues.md
git commit -m "chore: bump CHANGELOG for vX.Y.Z"
```

## 7. Tag and push

```bash
git tag vX.Y.Z
git push origin vX.Y.Z
```

GitHub Actions will automatically create the GitHub Release with generated notes.

## 8. Confirm

Tell the user:
- What tag was pushed
- That GitHub Actions will build the Release automatically
- Link to the Actions tab if you know the repo URL

---

**Notes:**
- Never amend a tag that has already been pushed
- If CI is failing, fix it before tagging
- MAJOR bump only when DB schema or API has breaking changes requiring migration steps
