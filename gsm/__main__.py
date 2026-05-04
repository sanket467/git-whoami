"""Allow running ``python -m gsm`` to invoke the CLI."""

from .cli import main

raise SystemExit(main())
