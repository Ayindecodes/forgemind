"""Dismiss bodies reject a timezone-naive until before it reaches compare."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from forgemind_api.schemas import DismissFindingIn


def test_until_must_include_a_timezone() -> None:
    with pytest.raises(ValidationError):
        DismissFindingIn.model_validate(
            {"reason": "accepted", "until": "2030-01-01T12:00:00"}
        )


def test_an_aware_until_is_accepted() -> None:
    body = DismissFindingIn.model_validate(
        {"reason": "accepted", "until": "2030-01-01T12:00:00Z"}
    )
    assert body.until == datetime(2030, 1, 1, 12, tzinfo=UTC)
    assert body.reason == "accepted"
