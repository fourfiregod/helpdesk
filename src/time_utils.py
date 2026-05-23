from datetime import datetime, timezone, timedelta

TZ_LOCAL = timezone(timedelta(hours=8))

def get_local_time() -> datetime:
    return datetime.now(TZ_LOCAL)
