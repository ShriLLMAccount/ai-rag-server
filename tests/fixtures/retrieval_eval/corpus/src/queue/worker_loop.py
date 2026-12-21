"""Background job processing."""

import time

VISIBILITY_TIMEOUT_SECONDS = 90


def process_jobs(queue, handler, max_retries: int = 5) -> None:
    """Take jobs from the queue; a job that is not acknowledged within the visibility timeout reappears."""
    while True:
        job = queue.receive(visibility_timeout=VISIBILITY_TIMEOUT_SECONDS)
        if job is None:
            time.sleep(1)
            continue
        try:
            handler(job)
            queue.acknowledge(job)
        except Exception:
            if job.attempts >= max_retries:
                queue.move_to_dead_letter(job)
