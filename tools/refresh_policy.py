"""Schedule a fresh sync sooner after temporary iCloud request failures."""

TEMPORARY_FAILURE = 75
RETRY_DELAYS = (300, 900, 3600)


def next_refresh(interval: int, exit_code: int, failures: int) -> tuple[int | None, int]:
    if interval <= 0:
        return None, 0
    if exit_code != TEMPORARY_FAILURE:
        return interval, 0
    index = min(failures, len(RETRY_DELAYS) - 1)
    return min(interval, RETRY_DELAYS[index]), index + 1
