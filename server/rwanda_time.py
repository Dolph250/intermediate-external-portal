"""Rwanda time for everything the portal records or shows.

The servers run in Docker, whose clock is UTC, so without this an approval at 09:26 in Kigali
was stamped "07:26". Importing this module (first thing in each entry point) makes:
  - time.localtime / time.strftime / datetime.now() / datetime.fromtimestamp() give Rwanda time,
  - PostgreSQL sessions opened afterwards (psycopg2 reads PGTZ) show TIMESTAMPTZ values in Rwanda
    time and read times without a zone as Rwanda time.
Rwanda is CAT, UTC+2 all year (no daylight saving). "CAT-2" is the POSIX form, which works even
where the time-zone database is not installed (python:3.12-slim). Stored instants do not change:
TIMESTAMPTZ columns and epoch numbers mean the same moment, only how they are written changes.
"""
import os
import time

RWANDA_TZ = "Africa/Kigali"

os.environ["TZ"] = "CAT-2"
os.environ["PGTZ"] = RWANDA_TZ
if hasattr(time, "tzset"):      # not on Windows; a PC in Rwanda is on Rwanda time already
    time.tzset()
