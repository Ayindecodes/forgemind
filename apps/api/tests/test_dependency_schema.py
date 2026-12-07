"""Dependency fields stay readable for analyses stored before BE-13."""

from forgemind_api.schemas import DependencyOut, RepositoryAnalysisOut


def test_a_dependency_without_location_fields_still_validates() -> None:
    # Stored JSONB from before declared/path/line existed.
    dep = DependencyOut.model_validate(
        {
            "name": "hono",
            "version": "^4.0.0",
            "ecosystem": "npm",
            "vulnerable": False,
            "advisoryUrl": None,
        }
    )
    assert dep.declared is True
    assert dep.path is None
    assert dep.line is None


def test_an_analysis_with_legacy_dependencies_validates() -> None:
    analysis = RepositoryAnalysisOut.model_validate(
        {
            "repositoryId": "00000000-0000-4000-8000-000000000001",
            "commit": "a" * 40,
            "analyzedAt": "2026-11-01T12:00:00Z",
            "summary": "legacy",
            "frameworks": [],
            "entryPoints": [],
            "modules": [],
            "dependencies": [
                {
                    "name": "express",
                    "version": "^5.0.0",
                    "ecosystem": "npm",
                    "vulnerable": False,
                    "advisoryUrl": None,
                }
            ],
            "testCommands": [],
            "buildCommands": [],
            "documentation": [],
            "concerns": [],
        }
    )
    assert analysis.dependencies[0].path is None
    assert analysis.dependencies[0].declared is True
