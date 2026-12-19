"""Demo data: `make_demo.py [--files] [--preload] [--reset]` (run from backend/).

--files    write data/demo/ (PDFs, XLSX, voice notes on macOS, images, recorded.json)
--preload  rebuild the demo shop (Priya Medical Store) and run its forecast jobs
--reset    delete only the demo shop's data and rebuild it (same as --preload)
"""

import argparse
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # `python scripts/…` lacks backend/

from app import jobs  # noqa: E402
from app.db import init_db, write_session  # noqa: E402
from app.features import load_features  # noqa: E402
from app.features.demo.files import write_files  # noqa: E402
from app.features.demo.preload import counts, preload  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--files", action="store_true")
    parser.add_argument("--preload", action="store_true")
    parser.add_argument("--reset", action="store_true")
    args = parser.parse_args()
    if not (args.files or args.preload or args.reset):
        parser.error("pass --files, --preload and/or --reset")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)

    if args.files:
        started = time.perf_counter()
        paths = write_files()
        print(f"files: {len(paths)} written in {time.perf_counter() - started:.1f} s")
        for path in paths:
            print(f"  {path.name:28} {path.stat().st_size // 1024:>5} KB")
    if args.preload or args.reset:
        load_features()
        init_db()
        started = time.perf_counter()
        with write_session() as db:
            shop = preload(db, reset=True)
            db.commit()
            summary = counts(db, shop.id)
            db.commit()
        took = time.perf_counter() - started
        print(f"preload: shop {shop.id} {summary} in {took:.2f} s")
        started = time.perf_counter()
        ran = jobs.run_pending()
        print(f"jobs: {ran} run in {time.perf_counter() - started:.1f} s")


if __name__ == "__main__":
    main()
