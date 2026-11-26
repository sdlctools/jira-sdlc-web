from pipeline.definitions import defs


def test_every_sync_job_is_scheduled_and_running_by_default():
    jobs = {j.name for j in defs.resolve_all_job_defs()}
    syncs = {"sync_git", "sync_jira", "sync_jira_full", "sync_conversations", "sync_instances"}
    assert syncs | {"sync_instances_project", "instance_op"} <= jobs
    schedules = {s.job_name: s for s in defs.schedules}
    assert set(schedules) == syncs
    assert all(s.default_status.value == "RUNNING" for s in schedules.values())
