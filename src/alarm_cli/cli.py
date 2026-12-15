import argparse


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="alarm",
        description="A clean, CLI-only alarm clock.",
    )
    parser.parse_args()
    print("alarm-cli ready")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())