"""UpstreamError.upstream_code y AcademicAccessDenied (plan D5, D8, D13)."""

from app.errors import AcademicAccessDenied, UpstreamError


def test_upstream_error_carries_upstream_code():
    err = UpstreamError(
        "academic",
        "rechazado",
        code="UPSTREAM_REJECTED",
        upstream_status=400,
        upstream_code="BUSINESS_RULE_VIOLATION",
    )
    assert err.status == 502
    assert err.code == "UPSTREAM_REJECTED"
    assert err.upstream_status == 400
    assert err.upstream_code == "BUSINESS_RULE_VIOLATION"
    assert "upstream_code" not in err.extra


def test_upstream_code_defaults_to_none():
    assert UpstreamError("academic").upstream_code is None


def test_academic_access_denied():
    err = AcademicAccessDenied()
    assert isinstance(err, UpstreamError)
    assert err.status == 502
    assert err.code == "ACADEMIC_ACCESS_DENIED"
    assert err.upstream_status == 403
    assert err.module == "academic"
    assert "Gestión Académica" in err.detail


def test_academic_access_denied_keeps_upstream_code():
    assert AcademicAccessDenied(upstream_code="FORBIDDEN").upstream_code == "FORBIDDEN"
