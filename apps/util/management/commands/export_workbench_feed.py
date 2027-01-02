"""
Write what the Council workbench may know about the shop to one JSON file:
events, products, and totals for orders, donations and refunds. No personal
data (see apps/util/workbench_feed.py). Changes nothing in the database.

Run hourly via cron:
    /path/to/venv/bin/python /path/to/manage.py export_workbench_feed /var/lib/shop-feed/shop.json
"""
import json
import os
import tempfile
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import connection, transaction

from apps.util.workbench_feed import build_feed


class Command(BaseCommand):
    help = "Write events, products and totals (no personal data) to a JSON file."

    def add_arguments(self, parser):
        parser.add_argument("path", help="The file to write. Its folder must exist.")

    def handle(self, *args, **options):
        path = Path(options["path"]).resolve()
        with transaction.atomic():
            if connection.vendor == "postgresql":
                with connection.cursor() as cursor:
                    cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            feed = build_feed()

        # Written beside it, then moved over it: a reader never sees half a file.
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(feed, f, ensure_ascii=False, indent=1)
            os.chmod(tmp, 0o640)
            os.replace(tmp, path)
        except BaseException:
            os.unlink(tmp)
            raise
        self.stdout.write(
            f"{len(feed['events'])} events, {len(feed['products'])} products -> {path}"
        )
