---
name: Production storage choice
description: User-selected database provider for production persistence.
---

Production persistence should use Replit-managed PostgreSQL, not an external PostgreSQL service.

The user approved replacing SQLite snapshot synchronization with direct PostgreSQL ledger storage for production, while preserving the SQLite Preview.

**Why:** The user selected Replit-managed PostgreSQL when asked which service production should use.

**How to apply:** Use that provider when designing production persistence.
