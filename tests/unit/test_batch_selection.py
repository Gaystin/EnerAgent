from pathlib import Path

from eneragent.batch import cases, tasks
from eneragent.batch.cases import _resolve_selected_idfs
from eneragent.batch.tasks import _slice_by_1based_range


FILES = [Path("1.idf"), Path("2.idf"), Path("10.idf")]


def test_case_selection_precedence() -> None:
    assert _resolve_selected_idfs(FILES, "2", None, False) == [Path("2.idf")]
    assert _resolve_selected_idfs(FILES, None, 1, False) == [Path("1.idf")]
    assert _resolve_selected_idfs(FILES, None, None, True) == FILES


def test_case_city_name_follows_weather_filename() -> None:
    assert cases.CITY_NAME == Path(cases.WEATHER_PATH).stem


def test_task_range_is_one_based_and_inclusive() -> None:
    assert _slice_by_1based_range(FILES, 2, 3) == [Path("2.idf"), Path("10.idf")]


def test_task_city_name_follows_weather_filename() -> None:
    assert tasks.CITY_NAME == Path(tasks.WEATHER_PATH).stem
