"""
NOVA Retry Decorator
Exponential backoff retry for any async function
"""
import asyncio
import functools
import random
from loguru import logger


def retry(max_retries: int = 3, backoff_base: float = 2.0, max_wait: float = 30.0,
          exceptions: tuple = (Exception,)):
    """
    Exponential backoff retry decorator for async functions.

    Usage:
        @retry(max_retries=3, backoff_base=2.0)
        async def my_api_call():
            ...
    """
    def decorator(func):
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            last_error: Exception = RuntimeError("No attempts made")
            for attempt in range(max_retries):
                try:
                    return await func(*args, **kwargs)
                except exceptions as e:
                    last_error = e
                    if attempt < max_retries - 1:
                        wait = min((backoff_base ** attempt) + random.uniform(0, 1), max_wait)
                        logger.warning(
                            f"[retry] {func.__name__} attempt {attempt + 1}/{max_retries} "
                            f"failed: {e}. Retrying in {wait:.1f}s"
                        )
                        await asyncio.sleep(wait)
                    else:
                        logger.error(f"[retry] {func.__name__} failed after {max_retries} attempts: {e}")
            raise last_error
        return wrapper
    return decorator
