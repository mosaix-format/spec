"""Safe writes live in the library (`mosaix.safe_io`, #27); this module re-exports them so the
server and its tests keep one name for them."""
from __future__ import annotations

import os  # noqa: F401  (tests patch `safe_io.os.replace`)

from ._lib import ensure_library

ensure_library()

from mosaix.safe_io import (  # noqa: E402,F401
    JOURNAL_FILE, LOCK_FILE, LOCK_TIMEOUT, STATE_DIR, ConflictError, Transaction, VaultLock,
    atomic_write, file_version, recover, state_dir, version_of,
)
