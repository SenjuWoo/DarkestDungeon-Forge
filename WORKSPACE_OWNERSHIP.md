# Workspace ownership

- Project root: `.` (this file's directory; one owner shared by every agent).
- Active source: `.` until existing CURRENT/version metadata identifies a snapshot.
- Versioning: one source tree under Git at the project root, a tag per release (local Git works offline; GitHub only when publication is asked for). No version-copy folders; a project already in snapshot folders keeps only its active and previous folder.
- Repository: not yet under Git: run `git init` here before the first change; no remote until publication is asked for.
- Publication intent: local/private by default. A build or release candidate is not permission to publish.
- Explicit GitHub publication: public and MIT for original work by default, subject to rights/platform terms; preserve existing licences. Generic publication uses the appropriate destination (Nexus for Skyrim); do not create duplicate source hosting for mods needing no compilation.
- Existing-repository maintenance: preserve its remote/visibility and follow the requested update, documentation, push and release scope.
- Read-only inputs: installed products, game Data/staging/saves and supplied references.
- Release staging: separate runtime payload from source, ownership notes, STATE/PLAN/validation, changelogs, logs and backups. Keep required licences.
- Recovery: read STATE.md and version/build/run metadata before continuing; keep one last known-good artifact (the previous release) and prune older release archives, snapshots and backups (bundle `TOOLS/prune_backups.py`).


Read the existing evidence and update the active-source/version fields before substantive edits. Do not create another owner or move files merely to match a template.
