"""The stations' pulls (JSW-46, stations N1): this hub's copies of each station's work, by cursor.

| job | launched by | what |
| -- | -- | -- |
| ``station_sync`` | the ``station_pulls`` sensor, for each station whose pull isn't stopped and has no run held | long-polls the station's outbox for ``JSW_STATION_PULL_S`` (``core.station_sync.pull``), then ends: the next tick launches it again |

One run per station at a time (``jsw/station``, ``dagster.yaml``), the stations side by side, beside the skill runs.
A stopped pull (its token, a version mismatch) isn't launched again until a re-pair or a clean check clears it: it
never retries in a loop. Each launch's key carries its time, so the sensor's run keys never repeat.
"""

import time

from dagster import (
    DagsterInstance,
    DefaultSensorStatus,
    OpExecutionContext,
    RunRequest,
    RunsFilter,
    SensorEvaluationContext,
    job,
    op,
    sensor,
)

from . import django_env
from .setup import HELD

STATION_TAG = "jsw/station"
STATION_SYNC_KEY = "station-sync-"


@op(config_schema={"station_id": int})
def pull_station(context: OpExecutionContext) -> dict:
    django_env.setup()
    from core.station_sync import pull

    result = pull(context.op_config["station_id"])
    context.log.info(str(result))
    return result


@job(tags={"jsw/kind": "station-sync"})
def station_sync():
    pull_station()


def station_sync_request(station_id: int, now: float) -> RunRequest:
    """A station's pull: one per station (``STATION_TAG``)."""
    return RunRequest(
        run_key=f"{STATION_SYNC_KEY}{station_id}-{int(now * 1000)}", job_name="station_sync",
        tags={STATION_TAG: str(station_id)},
        run_config={"ops": {"pull_station": {"config": {"station_id": station_id}}}},
    )


def held_stations(instance: DagsterInstance) -> set[int]:
    """The stations whose pull Dagster holds, not finished."""
    held = set()
    for run in instance.get_runs(filters=RunsFilter(job_name="station_sync", statuses=HELD)):
        value = run.tags.get(STATION_TAG, "")
        if value.isdigit():
            held.add(int(value))
    return held


@sensor(jobs=[station_sync], minimum_interval_seconds=10, default_status=DefaultSensorStatus.RUNNING)
def station_pulls(context: SensorEvaluationContext):
    django_env.setup()
    from django.db import close_old_connections

    from core.models import Station

    close_old_connections()
    try:
        held = held_stations(context.instance)
        now = time.time()
        for station_id in Station.objects.filter(pull_stopped="").order_by("id").values_list("id", flat=True):
            if station_id not in held:
                yield station_sync_request(station_id, now)
    finally:
        close_old_connections()
