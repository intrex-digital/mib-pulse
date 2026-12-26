MAX_ATTEMPTS = 5
RETRY_BASE_SECONDS = 60
RETRY_MAX_SECONDS = 3_600
DELIVERY_LEASE_SECONDS = 600


def retry_delay(attempt_number: int) -> int:
    if attempt_number < 1:
        raise ValueError("Delivery attempt numbers start at one.")
    return min(RETRY_BASE_SECONDS * 2 ** (attempt_number - 1), RETRY_MAX_SECONDS)
