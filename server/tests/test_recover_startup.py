"""Workflow recovery runs when the server starts, not when app.main is imported.

A helper script or test that imports app.main against a live data dir used to mark the
live run's running nodes failed (服务重启时节点还在运行); found in the avatar integration run.
"""
import json
import os

from fastapi.testclient import TestClient


def _put_running_run(runs_dir, rid="20261104-000000-recov1"):
    d = runs_dir / rid
    d.mkdir(parents=True, exist_ok=True)
    run = {"id": rid, "status": "running",
           "workflow": {"nodes": [{"id": "a", "type": "input.text"}], "edges": []},
           "nodes": {"a": {"status": "running"}}, "events": []}
    (d / "run.json").write_text(json.dumps(run))
    return d / "run.json"


def test_import_does_not_recover_but_startup_does():
    from app import main
    from app.workflows import engine
    p = _put_running_run(engine.RUNS)
    try:
        import importlib
        importlib.reload(main)  # what a second importer does
        assert json.loads(p.read_text())["nodes"]["a"]["status"] == "running"
        with TestClient(main.app):  # runs the startup hook, like uvicorn
            pass
        node = json.loads(p.read_text())["nodes"]["a"]
        assert node["status"] == "failed" and "重启" in node["error"]
    finally:
        p.unlink(missing_ok=True)
        os.rmdir(p.parent)


def test_explainer_jobs_recovered_at_startup_not_import():
    """pipeline.recover() (jobs left queued / running / waiting_review by a dead process) also
    runs only from the startup hook: importing app.main leaves a live job alone."""
    import importlib
    import shutil

    from app import main, pipeline
    jid = "20261204-000000-recovj"
    d = pipeline.job_dir(jid)
    d.mkdir(parents=True, exist_ok=True)
    job = {"id": jid, "topic": "t", "status": "running", "renderer": "html",
           "steps": [{"key": "capture", "status": "running"}, {"key": "compose", "status": "pending"}]}
    (d / "job.json").write_text(json.dumps(job))
    try:
        importlib.reload(main)
        assert pipeline.read_job(jid)["status"] == "running"
        with TestClient(main.app):
            pass
        j = pipeline.read_job(jid)
        assert j["status"] == "failed" and "重启" in j["error"]
        assert [s["status"] for s in j["steps"]] == ["failed", "pending"]
    finally:
        shutil.rmtree(d, ignore_errors=True)
