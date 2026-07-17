"""Enable `python -m pdpd` as an entrypoint equivalent to the `pdpd` console script."""

from pdpd.cli.main import main

if __name__ == "__main__":
    raise SystemExit(main())
