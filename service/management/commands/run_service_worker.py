"""The background worker: queues due jobs and runs them, one at a time, until stopped.

    python manage.py run_service_worker            # forever (the `worker` container)
    python manage.py run_service_worker --once     # one pass, then exit
On SIGTERM it finishes the job in hand before exiting.
"""
import signal
import time

from django.core.management.base import BaseCommand

from service import jobs, scheduler


class Command(BaseCommand):
    help = "Queue due service jobs and run them."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="One pass, then exit")
        parser.add_argument("--sleep", type=int, default=60, help="Seconds between passes (default 60)")

    def handle(self, *args, once=False, sleep=60, **options):
        self.stopping = False
        signal.signal(signal.SIGTERM, self._stop)
        while not self.stopping:
            stale = jobs.fail_stale()
            if stale:
                self.stderr.write(f"Marked {stale} interrupted job(s) as failed.")
            for job in scheduler.enqueue_due():
                self.stdout.write(f"Queued {job}")
            while not self.stopping and (job := jobs.claim_next()) is not None:
                job = jobs.run(job)
                self.stdout.write(f"{job.kind} {job.period_key} for organisation {job.organisation_id}: "
                                  f"{job.status}{' - ' + job.error if job.error else ''}")
            if once:
                break
            for _ in range(max(1, sleep)):
                if self.stopping:
                    break
                time.sleep(1)

    def _stop(self, *_):
        self.stopping = True
