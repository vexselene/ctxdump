from __future__ import annotations

import time

from ctxdump.jobs import Jobs


def test_job_runs_and_reports_progress_and_result():
    jobs = Jobs()

    def work(job):
        job.progress(2, 4, "halfway")
        return {"answer": 42}

    job = jobs.start("demo", work)
    assert job.wait(5)
    d = job.to_dict()
    assert d["status"] == "done" and d["result"] == {"answer": 42}
    assert (d["done"], d["total"], d["message"]) == (2, 4, "halfway")


def test_errors_are_captured_not_raised():
    jobs = Jobs()

    def boom(job):
        raise ValueError("bad input")

    job = jobs.start("demo", boom)
    assert job.wait(5)
    d = job.to_dict()
    assert d["status"] == "error" and d["error"] == "bad input"
    assert "result" not in d


def test_cancel_stops_a_running_job():
    jobs = Jobs()

    def spin(job):
        while True:
            job.check()
            time.sleep(0.01)

    job = jobs.start("demo", spin)
    assert jobs.cancel(job.id)
    assert job.wait(5)
    assert job.status == "cancelled"
    assert not jobs.cancel(job.id)           # already finished


def test_exclusive_start_cancels_the_previous_job_of_the_same_kind():
    jobs = Jobs()

    def spin(job):
        while True:
            job.check()
            time.sleep(0.01)

    first = jobs.start("analyze", spin)
    other = jobs.start("bundle", lambda job: "x")
    second = jobs.start("analyze", lambda job: "fresh")
    assert first.wait(5) and first.status == "cancelled"
    assert second.wait(5) and second.status == "done"
    assert other.wait(5) and other.status == "done"   # different kind, untouched


def test_a_superseded_job_never_reports_a_stale_result():
    jobs = Jobs()
    gate = []

    def slow(job):
        while not gate:
            time.sleep(0.01)
        return "stale"          # finishes normally even though it was cancelled

    first = jobs.start("analyze", slow)
    jobs.start("analyze", lambda job: "fresh")
    gate.append(1)
    assert first.wait(5)
    assert first.status == "cancelled"


def test_old_jobs_are_forgotten():
    jobs = Jobs(keep=3)
    made = [jobs.start("k", lambda job: 1, exclusive=False) for _ in range(6)]
    for j in made:
        j.wait(5)
    assert jobs.get(made[0].id) is None and jobs.get(made[-1].id) is not None