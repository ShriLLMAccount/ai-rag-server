# Storage, concurrency and disaster recovery

## First pass before prior reports

Read the database, migrations, route handlers for chat and documents, index service, context startup and operations modules at RC9. SQLite owns IDs, metadata, searchable text, vectors and histories. Uploads, workspaces and patch backups are distinct file trees. SQLite cannot transact changes to those trees. The critical invariants are that returned IDs remain usable, each live upload agrees with its stored hash, no deleted source is searchable, every reference in a surviving conversation resolves, and upgrades preserve a usable rollback point.

Plan independent checks through an authenticated in-process app and real disposable directories. Compare database content and files across restarts, path changes, interrupted operations and fresh restores. Interleave duplicate uploads at the decision point and reads at an index replacement boundary. Examine backup checks against pre-existing file damage as well as transport corruption. Test an upgrade retry after its first recovery point was written. Treat procedural success, data equivalence and physical durability as separate claims.
