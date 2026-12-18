"""finans-ingest CLI giriş noktası.

Connector'lar Faz 1'de eklenecek; şimdilik yalnızca iskelet.
"""

import argparse
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="finans-ingest", description="Veri çekme CLI")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="Kayıtlı connector'ları listele")
    args = parser.parse_args(argv)

    if args.command == "list":
        print("Henüz kayıtlı connector yok (Faz 1).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
