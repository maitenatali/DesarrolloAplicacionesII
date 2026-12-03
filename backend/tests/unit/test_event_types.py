"""AC-15: `teacher.course-result-published.v1` quedó retirado (CORE nunca lo catalogó; G7/G9 no lo consumen)."""

from pathlib import Path

import app.constants as constants
from app.constants import EVENT_TYPES


def test_course_result_event_is_retired():
    assert not hasattr(EVENT_TYPES, "course_result_published")
    assert not any("course-result" in v for v in vars(EVENT_TYPES).values())
    assert "course-result" not in Path(constants.__file__).read_text(encoding="utf-8")
