"""Isolate LessonStore persistence during pytest so tests never pollute real data/lectures/."""
from pathlib import Path
import pytest

from backend.teaching import lesson_store as ls_mod


@pytest.fixture(autouse=True, scope="session")
def isolate_test_lecture_store(tmp_path_factory: pytest.TempPathFactory):
    test_dir = tmp_path_factory.mktemp("pytest_lectures")
    orig_dir = ls_mod.lesson_store._persist_dir
    orig_lessons = ls_mod.lesson_store._lessons
    orig_by_id = ls_mod.lesson_store._by_id
    ls_mod.lesson_store._persist_dir = test_dir
    ls_mod.lesson_store._lessons = {}
    ls_mod.lesson_store._by_id = {}
    try:
        yield
    finally:
        ls_mod.lesson_store._persist_dir = orig_dir
        ls_mod.lesson_store._lessons = orig_lessons
        ls_mod.lesson_store._by_id = orig_by_id
