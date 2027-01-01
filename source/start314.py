"""Fixed local entry point for the Windows source launchers (-P -s -S)."""

import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from runtime314 import require_target

    require_target(strict_jit=False)
    import fleet

    fleet.main()
