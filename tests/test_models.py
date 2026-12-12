"""Unit tests for the SomToday token, account and student models."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from custom_components.sometoday.const import (
    CONF_ACCOUNT_ID,
    CONF_API_URL,
    CONF_REFRESH_TOKEN,
    CONF_STUDENT_ID,
    CONF_STUDENT_NAME,
)
from custom_components.sometoday.models import (
    Account,
    Grade,
    Lesson,
    SomTodayTokens,
    Student,
    parse_account,
    parse_grade,
    parse_grade_averages,
    parse_grades,
    parse_lesson,
    parse_lessons,
    parse_students,
)


class _FakeEntry:
    """Minimal config entry stand-in exposing a ``data`` mapping."""

    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data


def _payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "access_token": "access",
        "refresh_token": "refresh",
        "somtoday_api_url": "https://api.somtoday.nl",
        "somtoday_tenant": "bonhoeffer",
        "token_type": "Bearer",
        "scope": "openid",
        "expires_in": 3600,
    }
    payload.update(overrides)
    return payload


def test_from_token_response_computes_expiry() -> None:
    """expires_at is derived from expires_in and the supplied clock."""
    now = datetime(2026, 9, 11, 12, 0, tzinfo=UTC)

    tokens = SomTodayTokens.from_token_response(_payload(), now=now)

    assert tokens.access_token == "access"
    assert tokens.refresh_token == "refresh"
    assert tokens.api_url == "https://api.somtoday.nl"
    assert tokens.tenant == "bonhoeffer"
    assert tokens.expires_at == now + timedelta(seconds=3600)
    assert tokens.token_type == "Bearer"
    assert tokens.scope == "openid"


def test_from_token_response_defaults_api_url() -> None:
    """A missing somtoday_api_url falls back to the default API URL."""
    tokens = SomTodayTokens.from_token_response(_payload(somtoday_api_url=None))

    assert tokens.api_url == "https://api.somtoday.nl"


def test_from_token_response_uses_fallbacks() -> None:
    """Fallbacks preserve the refresh token, API URL and tenant."""
    payload = {
        "access_token": "access",
        "expires_in": 3600,
    }

    tokens = SomTodayTokens.from_token_response(
        payload,
        fallback_refresh_token="oldrefresh",
        fallback_api_url="https://school.example/api",
        fallback_tenant="school",
    )

    assert tokens.refresh_token == "oldrefresh"
    assert tokens.api_url == "https://school.example/api"
    assert tokens.tenant == "school"


def test_from_token_response_missing_fields() -> None:
    """A payload without tokens is rejected."""
    with pytest.raises(ValueError):
        SomTodayTokens.from_token_response({"somtoday_api_url": "https://api"})


def test_from_token_response_missing_refresh_token() -> None:
    """A payload without a refresh token and no fallback is rejected."""
    with pytest.raises(ValueError):
        SomTodayTokens.from_token_response(
            {"access_token": "access", "expires_in": 3600}
        )


def test_from_token_response_invalid_expires_in() -> None:
    """A non-numeric expires_in is rejected."""
    with pytest.raises(ValueError):
        SomTodayTokens.from_token_response(_payload(expires_in="soon"))


def test_expiry_helpers() -> None:
    """is_expired and expires_soon reflect the configured margin."""
    expired = SomTodayTokens(
        access_token="a",
        refresh_token="r",
        api_url="https://api.somtoday.nl",
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )
    assert expired.is_expired is True
    assert expired.expires_soon() is True

    fresh = SomTodayTokens(
        access_token="a",
        refresh_token="r",
        api_url="https://api.somtoday.nl",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    assert fresh.is_expired is False
    assert fresh.expires_soon() is False


def test_from_entry_restores_metadata() -> None:
    """Restored tokens are expired and carry the persisted account metadata."""
    entry = _FakeEntry(
        {
            CONF_REFRESH_TOKEN: "stored-refresh",
            CONF_API_URL: "https://api.somtoday.nl",
            CONF_ACCOUNT_ID: "account-1",
            CONF_STUDENT_ID: 1234,
            CONF_STUDENT_NAME: "Eli Saado",
        }
    )

    tokens = SomTodayTokens.from_entry(entry)

    assert tokens.refresh_token == "stored-refresh"
    assert tokens.access_token == ""
    assert tokens.expires_soon() is True
    assert tokens.account_id == "account-1"
    assert tokens.student_id == 1234
    assert tokens.student_name == "Eli Saado"


def test_from_entry_defaults_api_url() -> None:
    """A missing api_url falls back to the default."""
    entry = _FakeEntry({CONF_REFRESH_TOKEN: "stored-refresh"})

    assert SomTodayTokens.from_entry(entry).api_url == "https://api.somtoday.nl"


def test_as_entry_data() -> None:
    """Only the refresh token and API URL are persisted without metadata."""
    tokens = SomTodayTokens(
        access_token="a",
        refresh_token="r",
        api_url="https://api.somtoday.nl",
        expires_at=datetime.now(UTC),
    )

    assert tokens.as_entry_data() == {
        CONF_REFRESH_TOKEN: "r",
        CONF_API_URL: "https://api.somtoday.nl",
    }


def test_as_entry_data_includes_metadata() -> None:
    """Account metadata is persisted alongside the token fields."""
    tokens = SomTodayTokens(
        access_token="a",
        refresh_token="r",
        api_url="https://api.somtoday.nl",
        expires_at=datetime.now(UTC),
        account_id="account-1",
        student_id=1234,
        student_name="Eli Saado",
    )

    assert tokens.as_entry_data() == {
        CONF_REFRESH_TOKEN: "r",
        CONF_API_URL: "https://api.somtoday.nl",
        CONF_ACCOUNT_ID: "account-1",
        CONF_STUDENT_ID: 1234,
        CONF_STUDENT_NAME: "Eli Saado",
    }


# ---------------------------------------------------------------------------
# Account / parse_account
# ---------------------------------------------------------------------------
def test_parse_account_documented_shape() -> None:
    """The account id comes from the first link and the username is kept."""
    account = parse_account(
        {
            "links": [{"id": "account-1", "rel": "self"}],
            "username": "eli@example.com",
        }
    )

    assert account.id == "account-1"
    assert account.username == "eli@example.com"


def test_parse_account_uses_first_link() -> None:
    """The first link carrying an id wins."""
    account = parse_account(
        {"links": [{"id": "first"}, {"id": "second", "rel": "self"}]}
    )

    assert account.id == "first"


def test_parse_account_falls_back_to_top_level_id() -> None:
    """Without links, the top-level id is used and coerced to a string."""
    assert Account.from_api({"id": 42}).id == "42"
    assert Account.from_api({"id": 42, "links": []}).id == "42"
    assert Account.from_api({"id": 42, "links": [{"rel": "self"}]}).id == "42"


def test_parse_account_without_username() -> None:
    """A missing username is normalised to None."""
    assert parse_account({"links": [{"id": "a"}]}).username is None
    assert parse_account({"links": [{"id": "a"}], "username": ""}).username is None


def test_parse_account_invalid() -> None:
    """Unexpected payloads raise TypeError or ValueError."""
    with pytest.raises(TypeError):
        parse_account("nope")
    with pytest.raises(TypeError):
        parse_account([{"id": "a"}])
    with pytest.raises(ValueError):
        parse_account({"links": []})


# ---------------------------------------------------------------------------
# Student / parse_students
# ---------------------------------------------------------------------------
STUDENT_PAYLOAD: dict[str, Any] = {
    "links": [{"id": 1234, "rel": "self", "href": "https://api/leerlingen/1234"}],
    "leerlingnummer": "450000",
    "roepnaam": "Eli",
    "achternaam": "Saado",
    "email": "eli@example.com",
    "mobielNummer": "0612345678",
    "geboortedatum": "2010-01-01",
    "geslacht": "MAN",
    "additionalObjects": {"pasfoto": {"datauri": "data:image/png;base64,AA"}},
}


def test_parse_students_documented_items_shape() -> None:
    """The documented ``{"items": [...]}`` payload maps every field."""
    students = parse_students({"items": [STUDENT_PAYLOAD]})

    assert len(students) == 1
    student = students[0]
    assert student.id == 1234
    assert student.leerlingnummer == "450000"
    assert student.roepnaam == "Eli"
    assert student.achternaam == "Saado"
    assert student.email == "eli@example.com"
    assert student.mobiel_nummer == "0612345678"
    assert student.geboortedatum == "2010-01-01"
    assert student.geslacht == "MAN"
    assert student.pasfoto == "data:image/png;base64,AA"
    assert student.display_name == "Eli Saado"


def test_parse_students_plain_list_shape() -> None:
    """A bare list of student objects is tolerated."""
    students = parse_students([STUDENT_PAYLOAD])

    assert [student.id for student in students] == [1234]


def test_parse_students_empty_items() -> None:
    """An empty item list yields no students."""
    assert parse_students({"items": []}) == []
    assert parse_students([]) == []


def test_student_id_prefers_self_link() -> None:
    """The ``rel == "self"`` link wins over an earlier non-self link."""
    payload = {
        "links": [
            {"id": 1, "rel": "other"},
            {"id": 2, "rel": "self"},
        ]
    }

    assert Student.from_api(payload).id == 2


def test_student_id_falls_back_to_any_link() -> None:
    """Without a self link, the first link carrying an id is used."""
    payload = {"links": [{"id": 7, "rel": "other"}]}

    assert Student.from_api(payload).id == 7


def test_student_id_falls_back_to_top_level_id() -> None:
    """Empty/unusable links fall back to the top-level ``id``."""
    assert Student.from_api({"id": 9, "links": []}).id == 9
    assert Student.from_api({"id": 9}).id == 9
    assert Student.from_api({"id": 9, "links": [{"rel": "self"}]}).id == 9
    assert Student.from_api({"id": 9, "links": "not-a-list"}).id == 9


def test_student_id_coerced_from_string() -> None:
    """A string link id is coerced to ``int``."""
    payload = {"links": [{"id": "1234", "rel": "self"}]}

    assert Student.from_api(payload).id == 1234


@pytest.mark.parametrize("bad_id", [None, True, False, "abc", {"x": 1}, []])
def test_student_invalid_id_raises(bad_id: Any) -> None:
    """A missing or non-numeric id raises ``ValueError``."""
    with pytest.raises(ValueError):
        Student.from_api({"id": bad_id})


def test_student_missing_id_raises() -> None:
    """An entry without any id raises ``ValueError``."""
    with pytest.raises(ValueError):
        Student.from_api({"roepnaam": "Eli"})


def test_student_display_name_fallback() -> None:
    """The display name falls back to the student number, then the id."""
    assert Student(id=5, leerlingnummer="450000").display_name == "450000"
    assert Student(id=5).display_name == "5"
    assert Student(id=5, roepnaam="Eli").display_name == "Eli"
    assert (
        Student.from_api({"id": 5, "roepnaam": "", "leerlingnummer": ""}).display_name
        == "5"
    )


def test_student_without_pasfoto() -> None:
    """Missing or malformed ``additionalObjects`` leave ``pasfoto`` unset."""
    assert Student.from_api({"id": 1}).pasfoto is None
    assert Student.from_api({"id": 1, "additionalObjects": ["x"]}).pasfoto is None
    assert (
        Student.from_api({"id": 1, "additionalObjects": {"pasfoto": "raw"}}).pasfoto
        is None
    )


def test_parse_students_invalid_payloads() -> None:
    """Unexpected payloads and entries raise ``TypeError``."""
    with pytest.raises(TypeError):
        parse_students("nope")
    with pytest.raises(TypeError):
        parse_students(42)
    with pytest.raises(TypeError):
        parse_students({"items": "nope"})
    with pytest.raises(TypeError):
        parse_students({"items": [1]})


# ---------------------------------------------------------------------------
# Lesson / parse_lessons
# ---------------------------------------------------------------------------
LESSON_PAYLOAD: dict[str, Any] = {
    "links": [{"id": 987, "rel": "self"}],
    "locatie": "B12",
    "beginDatumTijd": "2026-09-12T08:30:00+02:00",
    "eindDatumTijd": "2026-09-12T09:20:00+02:00",
    "titel": "Wiskunde",
    "afspraakType": {"naam": "LES"},
    # The ``additional`` objects are nested under ``additionalObjects`` in the
    # real SomToday payload (subject/teacher are requested via ``additional``).
    "additionalObjects": {
        "vak": {"naam": "Wiskunde", "afkorting": "WI"},
        "docentAfkortingen": ["JDO", "AB"],
        "leerlingen": {
            "items": [
                {"links": [{"id": 1234}]},
                {"links": [{"id": 5678}]},
            ]
        },
    },
}


def test_parse_lesson_documented_shape() -> None:
    """Every documented field is mapped and student ids are extracted."""
    lesson = parse_lesson(LESSON_PAYLOAD)

    assert lesson is not None
    assert lesson.id == "987"
    assert lesson.subject == "Wiskunde"
    assert lesson.subject_abbr == "WI"
    assert lesson.teacher == "JDO, AB"
    assert lesson.room == "B12"
    assert lesson.start == datetime.fromisoformat("2026-09-12T08:30:00+02:00")
    assert lesson.end == datetime.fromisoformat("2026-09-12T09:20:00+02:00")
    assert lesson.title == "Wiskunde"
    assert lesson.type == "LES"
    assert lesson.student_ids == frozenset({1234, 5678})


def test_parse_lesson_reads_subject_and_teacher_from_additional_objects() -> None:
    """Subject and teacher come from ``additionalObjects`` (the real shape)."""
    lesson = parse_lesson(LESSON_PAYLOAD)

    assert lesson is not None
    assert lesson.subject == "Wiskunde"
    assert lesson.subject_abbr == "WI"
    assert lesson.teacher == "JDO, AB"


def test_parse_lesson_flat_payload_fallback() -> None:
    """A flat payload with top-level ``vak``/``docentAfkortingen`` is tolerated."""
    lesson = parse_lesson(
        {
            "vak": {"naam": "Wiskunde", "afkorting": "WI"},
            "docentAfkortingen": "JDO",
            "beginDatumTijd": "2026-09-12T08:30:00+02:00",
            "eindDatumTijd": "2026-09-12T09:20:00+02:00",
        }
    )

    assert lesson is not None
    assert lesson.subject == "Wiskunde"
    assert lesson.subject_abbr == "WI"
    assert lesson.teacher == "JDO"


def test_parse_lesson_teacher_as_string() -> None:
    """A single teacher abbreviation is tolerated as a string."""
    lesson = parse_lesson(
        {
            **LESSON_PAYLOAD,
            "additionalObjects": {
                **LESSON_PAYLOAD["additionalObjects"],
                "docentAfkortingen": "JDO",
            },
        }
    )

    assert lesson is not None
    assert lesson.teacher == "JDO"


def test_parse_lesson_missing_optional_fields() -> None:
    """Missing optional fields become ``None`` and no students are assumed."""
    lesson = parse_lesson(
        {
            "beginDatumTijd": "2026-09-12T08:30:00+00:00",
            "eindDatumTijd": "2026-09-12T09:20:00+00:00",
        }
    )

    assert lesson is not None
    assert lesson.id is None
    assert lesson.subject is None
    assert lesson.subject_abbr is None
    assert lesson.teacher is None
    assert lesson.room is None
    assert lesson.title is None
    assert lesson.type is None
    assert lesson.student_ids == frozenset()


def test_parse_lesson_id_falls_back_to_top_level() -> None:
    """Without a usable link, the top-level id is used."""
    lesson = parse_lesson(
        {
            "id": 42,
            "beginDatumTijd": "2026-09-12T08:30:00+00:00",
            "eindDatumTijd": "2026-09-12T09:20:00+00:00",
        }
    )

    assert lesson is not None
    assert lesson.id == "42"


@pytest.mark.parametrize(
    "overrides",
    [
        {"beginDatumTijd": None},
        {"beginDatumTijd": "not-a-date"},
        {"eindDatumTijd": None},
        {"eindDatumTijd": "not-a-date"},
        {"beginDatumTijd": "2026-09-12T08:30:00+00:00", "eindDatumTijd": ""},
    ],
)
def test_parse_lesson_unparseable_dates_skipped(overrides: dict[str, Any]) -> None:
    """An appointment without a usable start/end is skipped, not raised."""
    payload = {**LESSON_PAYLOAD, **overrides}

    assert parse_lesson(payload) is None


def test_parse_lesson_non_mapping_returns_none() -> None:
    """A non-mapping entry is skipped."""
    assert parse_lesson("nope") is None
    assert parse_lesson(None) is None
    assert parse_lesson(42) is None


def test_parse_lesson_tolerates_odd_student_objects() -> None:
    """Malformed student entries are ignored, valid ids are kept."""
    payload = {
        **LESSON_PAYLOAD,
        "additionalObjects": {
            "leerlingen": {
                "items": [
                    {"links": [{"id": 1234}]},
                    {"links": [{"id": "bad"}]},
                    {"links": []},
                    "not-a-mapping",
                ]
            }
        },
    }

    lesson = parse_lesson(payload)

    assert lesson is not None
    assert lesson.student_ids == frozenset({1234})


def test_parse_lesson_malformed_additional_objects() -> None:
    """A non-mapping ``additionalObjects`` leaves the student set empty."""
    payload = {**LESSON_PAYLOAD, "additionalObjects": ["x"]}

    lesson = parse_lesson(payload)

    assert lesson is not None
    assert lesson.student_ids == frozenset()


def test_parse_lessons_items_shape() -> None:
    """The documented ``{"items": [...]}`` payload is parsed."""
    lessons = parse_lessons({"items": [LESSON_PAYLOAD]})

    assert len(lessons) == 1
    assert lessons[0].subject == "Wiskunde"


def test_parse_lessons_plain_list_shape() -> None:
    """A bare list of appointments is tolerated."""
    assert [lesson.id for lesson in parse_lessons([LESSON_PAYLOAD])] == ["987"]


def test_parse_lessons_skips_unparseable_entries() -> None:
    """Unparseable entries are skipped while valid ones are kept."""
    lessons = parse_lessons({"items": [LESSON_PAYLOAD, "nope", {"vak": {}}]})

    assert len(lessons) == 1
    assert lessons[0].id == "987"


def test_parse_lessons_empty() -> None:
    """Empty payloads yield no lessons."""
    assert parse_lessons({"items": []}) == []
    assert parse_lessons([]) == []


def test_parse_lessons_invalid_payloads() -> None:
    """A non-list top-level payload raises ``TypeError``."""
    with pytest.raises(TypeError):
        parse_lessons("nope")
    with pytest.raises(TypeError):
        parse_lessons(42)
    with pytest.raises(TypeError):
        parse_lessons({"items": "nope"})


def test_lesson_is_frozen_and_slotted() -> None:
    """The dataclass is immutable and carries the parsed values."""
    lesson = parse_lesson(LESSON_PAYLOAD)
    assert isinstance(lesson, Lesson)
    with pytest.raises(AttributeError):
        lesson.subject = "other"  # type: ignore[misc]


def test_parse_lesson_teacher_scalar_value() -> None:
    """A non-string, non-sequence teacher value is stringified."""
    lesson = parse_lesson(
        {
            "docentAfkortingen": 123,
            "beginDatumTijd": "2026-09-12T08:30:00+00:00",
            "eindDatumTijd": "2026-09-12T09:20:00+00:00",
        }
    )

    assert lesson is not None
    assert lesson.teacher == "123"


def test_parse_lesson_leerlingen_not_mapping() -> None:
    """A non-mapping leerlingen object leaves the student set empty."""
    payload = {**LESSON_PAYLOAD, "additionalObjects": {"leerlingen": "x"}}

    lesson = parse_lesson(payload)

    assert lesson is not None
    assert lesson.student_ids == frozenset()


def test_parse_lesson_leerlingen_items_not_sequence() -> None:
    """A non-sequence leerlingen items value leaves the student set empty."""
    payload = {
        **LESSON_PAYLOAD,
        "additionalObjects": {"leerlingen": {"items": "x"}},
    }

    lesson = parse_lesson(payload)

    assert lesson is not None
    assert lesson.student_ids == frozenset()


def test_parse_lesson_z_suffix_timezone() -> None:
    """An ISO-8601 ``Z`` suffix is parsed as UTC."""
    lesson = parse_lesson(
        {
            "beginDatumTijd": "2026-09-12T08:30:00Z",
            "eindDatumTijd": "2026-09-12T09:20:00Z",
        }
    )

    assert lesson is not None
    assert lesson.start == datetime(2026, 9, 12, 8, 30, tzinfo=UTC)
    assert lesson.end == datetime(2026, 9, 12, 9, 20, tzinfo=UTC)


def test_parse_lesson_offset_timezones_represent_same_instant() -> None:
    """A ``+02:00`` start and a ``Z`` end can denote the same instant."""
    lesson = parse_lesson(
        {
            "beginDatumTijd": "2026-09-12T10:30:00+02:00",
            "eindDatumTijd": "2026-09-12T08:30:00Z",
        }
    )

    assert lesson is not None
    assert lesson.start == lesson.end
    assert lesson.start.utcoffset() == timedelta(hours=2)


# ---------------------------------------------------------------------------
# Grade / parse_grades
# ---------------------------------------------------------------------------
GRADE_PAYLOAD: dict[str, Any] = {
    "links": [{"id": 987, "rel": "self"}],
    "resultaat": "7.9",
    "geldendResultaat": "7.9",
    "datumInvoer": "2019-09-10T13:41:11.805+02:00",
    "teltNietmee": False,
    "toetsNietGemaakt": False,
    "type": "Toetskolom",
    "vak": {"naam": "Wiskunde", "afkorting": "WI"},
}


def test_parse_grade_documented_shape() -> None:
    """Every documented field is mapped from the real payload."""
    grade = parse_grade(GRADE_PAYLOAD)

    assert grade is not None
    assert grade.id == "987"
    assert grade.result == 7.9
    assert grade.valid_result == 7.9
    assert grade.value == 7.9
    assert grade.date == datetime.fromisoformat("2019-09-10T13:41:11.805+02:00")
    assert grade.counts is True
    assert grade.type == "Toetskolom"
    assert grade.subject == "Wiskunde"
    assert grade.subject_abbr == "WI"
    assert grade.not_made is False
    assert grade.imported is False
    assert grade.is_average_column is False


# The current parent-portal/app shape: numeric ``cijfer`` plus a display value
# and the subject in ``additionalObjects.vaknaam``.
CURRENT_GRADE_PAYLOAD: dict[str, Any] = {
    "links": [{"id": 988, "rel": "self"}],
    "cijfer": 7.5,
    "formattedResultaat": "7,5",
    "datumInvoerEerstePoging": "2026-10-01T10:00:00+02:00",
    "type": "Toetskolom",
    "additionalObjects": {
        "vaknaam": "Wiskunde",
        "resultaatkolom": "P1-T1",
        "vakuuid": "vak-uuid",
        "lichtinguuid": "lichting-uuid",
    },
}


def test_parse_grade_current_dossier_shape() -> None:
    """The current dossier result shape (``cijfer``/``vaknaam``) is parsed."""
    grade = parse_grade(CURRENT_GRADE_PAYLOAD)

    assert grade is not None
    assert grade.id == "988"
    assert grade.result == 7.5
    assert grade.valid_result == 7.5
    assert grade.value == 7.5
    assert grade.subject == "Wiskunde"
    assert grade.subject_abbr is None
    assert grade.type == "Toetskolom"
    assert grade.counts is True
    assert grade.not_made is False
    assert grade.imported is False
    assert grade.date == datetime.fromisoformat("2026-10-01T10:00:00+02:00")


def test_parse_grade_formatted_result_is_a_fallback() -> None:
    """Without ``cijfer`` the formatted value (``"7,5 !"``) is used."""
    payload = {
        **CURRENT_GRADE_PAYLOAD,
        "cijfer": None,
        "formattedResultaat": "7,5 !",
    }

    grade = parse_grade(payload)

    assert grade is not None
    assert grade.value == 7.5
    # The display marker also flags the row as not made, independently of
    # ``bijzonderheid``.
    assert grade.not_made is True


def test_parse_grade_not_made_marker_without_space() -> None:
    """The ``"!"`` marker is tolerated with or without the space."""
    grade = parse_grade(
        {**CURRENT_GRADE_PAYLOAD, "cijfer": None, "formattedResultaat": "7,5!"}
    )

    assert grade is not None
    assert grade.value == 7.5
    assert grade.not_made is True


def test_parse_grade_marker_only_is_no_value() -> None:
    """A bare marker yields no value and flags the row as not made."""
    grade = parse_grade(
        {**CURRENT_GRADE_PAYLOAD, "cijfer": None, "formattedResultaat": " !"}
    )

    assert grade is not None
    assert grade.value is None
    assert grade.not_made is True


def test_parse_grade_imported_requires_a_present_object() -> None:
    """An empty ``resultaatAnderVakKolom`` does not mark a row imported."""
    empty = parse_grade({**CURRENT_GRADE_PAYLOAD, "resultaatAnderVakKolom": {}})
    empty_list = parse_grade({**CURRENT_GRADE_PAYLOAD, "resultaatAnderVakKolom": []})
    present = parse_grade(
        {**CURRENT_GRADE_PAYLOAD, "resultaatAnderVakKolom": {"vak": {"naam": "AK"}}}
    )
    present_list = parse_grade(
        {**CURRENT_GRADE_PAYLOAD, "resultaatAnderVakKolom": ["AK"]}
    )

    assert empty is not None and empty.imported is False
    assert empty_list is not None and empty_list.imported is False
    assert present is not None and present.imported is True
    assert present_list is not None and present_list.imported is True


def test_parse_grade_bijzonderheid_telt_niet_mee() -> None:
    """The current ``TeltNietMee`` marker excludes a row from the average."""
    grade = parse_grade({**CURRENT_GRADE_PAYLOAD, "bijzonderheid": "TeltNietMee"})

    assert grade is not None
    assert grade.counts is False
    assert grade.not_made is False


def test_parse_grade_bijzonderheid_niet_gemaakt() -> None:
    """The current ``NietGemaakt`` marker is surfaced as ``not_made``."""
    grade = parse_grade({**CURRENT_GRADE_PAYLOAD, "bijzonderheid": "NietGemaakt"})

    assert grade is not None
    assert grade.counts is True
    assert grade.not_made is True


def test_parse_grade_imported_result_is_flagged() -> None:
    """A result imported from another subject is flagged to avoid double counts."""
    grade = parse_grade(
        {**CURRENT_GRADE_PAYLOAD, "resultaatAnderVakKolom": {"vak": {"naam": "AK"}}}
    )

    assert grade is not None
    assert grade.imported is True


def test_parse_grade_imported_result_without_column_is_false() -> None:
    """A ``None`` import column does not mark an ordinary result as imported."""
    grade = parse_grade({**CURRENT_GRADE_PAYLOAD, "resultaatAnderVakKolom": None})

    assert grade is not None
    assert grade.imported is False


def test_parse_grade_bijzonderheid_is_case_insensitive() -> None:
    """The dossier markers are matched regardless of their casing."""
    not_counted = parse_grade(
        {**CURRENT_GRADE_PAYLOAD, "bijzonderheid": "teltnietmee"}
    )
    not_made = parse_grade(
        {**CURRENT_GRADE_PAYLOAD, "bijzonderheid": "nietgemaakt"}
    )

    assert not_counted is not None and not_counted.counts is False
    assert not_made is not None and not_made.not_made is True


def test_parse_grade_bijzonderheid_and_imported_are_independent() -> None:
    """A non-counting imported row keeps both flags instead of one overriding."""
    grade = parse_grade(
        {
            **CURRENT_GRADE_PAYLOAD,
            "bijzonderheid": "TeltNietMee",
            "resultaatAnderVakKolom": {"vak": {"naam": "AK"}},
        }
    )

    assert grade is not None
    assert grade.counts is False
    assert grade.imported is True
    assert grade.not_made is False


def test_parse_grade_reads_subject_from_nested_additional_objects() -> None:
    """A ``vak`` nested under ``additionalObjects`` is tolerated."""
    payload = {**GRADE_PAYLOAD, "vak": None}
    payload["additionalObjects"] = {
        "vak": {"naam": "Scheikunde", "afkorting": "schk"}
    }

    grade = parse_grade(payload)

    assert grade is not None
    assert grade.subject == "Scheikunde"
    assert grade.subject_abbr == "schk"


def test_grade_value_falls_back_to_result() -> None:
    """Without ``geldendResultaat`` the plain ``resultaat`` is used."""
    grade = parse_grade({**GRADE_PAYLOAD, "geldendResultaat": None})

    assert grade is not None
    assert grade.valid_result is None
    assert grade.value == 7.9


def test_grade_non_numeric_result_is_none() -> None:
    """A non-numeric grade (e.g. ``V``) must not crash and counts as no value."""
    grade = parse_grade({**GRADE_PAYLOAD, "resultaat": "V", "geldendResultaat": "V"})

    assert grade is not None
    assert grade.result is None
    assert grade.valid_result is None
    assert grade.value is None


def test_grade_numeric_result_is_accepted() -> None:
    """A numeric (non-string) ``resultaat`` is coerced to ``float``."""
    grade = parse_grade({**GRADE_PAYLOAD, "resultaat": 7, "geldendResultaat": 7.5})

    assert grade is not None
    assert grade.result == 7.0
    assert grade.value == 7.5


def test_grade_empty_string_result_is_none() -> None:
    """An empty grade string counts as no grade."""
    grade = parse_grade({**GRADE_PAYLOAD, "resultaat": "", "geldendResultaat": ""})

    assert grade is not None
    assert grade.result is None
    assert grade.value is None


def test_grade_decimal_comma_is_tolerated() -> None:
    """A Dutch decimal comma is normalised to a dot."""
    grade = parse_grade({**GRADE_PAYLOAD, "resultaat": "7,5", "geldendResultaat": "7,5"})

    assert grade is not None
    assert grade.value == 7.5


def test_grade_average_column_detection() -> None:
    """Computed average columns are flagged so they are not averaged again."""
    average = parse_grade({**GRADE_PAYLOAD, "type": "ToetssoortGemiddeldeKolom"})
    regular = parse_grade({**GRADE_PAYLOAD, "type": "Toetskolom"})

    assert average is not None and average.is_average_column is True
    assert regular is not None and regular.is_average_column is False


def test_grade_counts_reflects_telt_niet_mee() -> None:
    """``teltNietmee`` inverts into ``counts``."""
    grade = parse_grade({**GRADE_PAYLOAD, "teltNietmee": True})

    assert grade is not None
    assert grade.counts is False


def test_grade_not_made_flag() -> None:
    """``toetsNietGemaakt`` is surfaced so the sensors can skip the row."""
    grade = parse_grade({**GRADE_PAYLOAD, "toetsNietGemaakt": True})

    assert grade is not None
    assert grade.not_made is True


def test_parse_grade_missing_id_returns_none() -> None:
    """A row without a usable id is unparseable."""
    assert parse_grade({"resultaat": "7.9"}) is None


def test_parse_grade_non_mapping_returns_none() -> None:
    """A non-mapping row is skipped."""
    assert parse_grade("nope") is None


def test_parse_grade_missing_optional_fields() -> None:
    """A minimal row with only an id parses with empty optional values."""
    grade = parse_grade({"id": 1})

    assert grade is not None
    assert grade.id == "1"
    assert grade.value is None
    assert grade.date is None
    assert grade.subject is None
    assert grade.counts is True


def test_parse_grades_items_shape() -> None:
    """The documented ``{"items": [...]}`` payload is parsed."""
    grades = parse_grades({"items": [GRADE_PAYLOAD]})

    assert len(grades) == 1
    assert grades[0].subject == "Wiskunde"


def test_parse_grades_plain_list_shape() -> None:
    """A bare list of grades is tolerated."""
    assert [grade.id for grade in parse_grades([GRADE_PAYLOAD])] == ["987"]


def test_parse_grades_skips_unparseable_entries() -> None:
    """Unparseable entries are skipped while valid ones are kept."""
    grades = parse_grades({"items": [GRADE_PAYLOAD, "nope", {"resultaat": "8"}]})

    assert len(grades) == 1
    assert grades[0].id == "987"


def test_parse_grades_empty() -> None:
    """Empty payloads yield no grades."""
    assert parse_grades({"items": []}) == []
    assert parse_grades([]) == []


def test_parse_grades_invalid_payloads() -> None:
    """A non-list top-level payload raises ``TypeError``."""
    with pytest.raises(TypeError):
        parse_grades("nope")
    with pytest.raises(TypeError):
        parse_grades(42)
    with pytest.raises(TypeError):
        parse_grades({"items": "nope"})


def test_grade_is_frozen_and_slotted() -> None:
    """The dataclass is immutable and carries the parsed values."""
    grade = parse_grade(GRADE_PAYLOAD)
    assert isinstance(grade, Grade)
    with pytest.raises(AttributeError):
        grade.result = 1.0  # type: ignore[misc]


# ---------------------------------------------------------------------------
# parse_grade_averages (placement subject averages)
# ---------------------------------------------------------------------------
def test_parse_grade_averages_overall_and_subjects() -> None:
    """The weighted overall average and per-subject report averages are read."""
    payload = {
        "voortgangsdossierGemiddelde": 6.3,
        "gemiddelden": [
            {
                "vakkeuze": {"vak": {"naam": "Wiskunde", "afkorting": "WI"}},
                "voortgangsdossierResultaat": {"cijfer": 6.75},
            },
            {
                "vakkeuze": {"vak": {"naam": "Scheikunde", "afkorting": "SCH"}},
                "voortgangsdossierResultaat": {"formattedResultaat": "7,2"},
            },
        ],
    }

    overall, averages = parse_grade_averages(payload)

    assert overall == 6.3
    assert averages == {"Wiskunde": 6.8, "Scheikunde": 7.2}


def test_parse_grade_averages_skips_unusable_rows() -> None:
    """Rows without a subject or value are skipped."""
    payload = {
        "voortgangsdossierGemiddelde": "6,3",
        "gemiddelden": [
            "nope",
            {"vakkeuze": {"vak": {"naam": "Wiskunde"}}},
            {"voortgangsdossierResultaat": {"cijfer": 7.0}},
            {
                "vakkeuze": {"vak": {"afkorting": "AK"}},
                "voortgangsdossierResultaat": {"cijfer": 8.0},
            },
        ],
    }

    overall, averages = parse_grade_averages(payload)

    assert overall == 6.3
    assert averages == {"AK": 8.0}


def test_parse_grade_averages_missing_overall_is_none() -> None:
    """Without the overall field the sensor falls back to its own mean."""
    overall, averages = parse_grade_averages({"gemiddelden": []})

    assert overall is None
    assert averages == {}


def test_parse_grade_averages_invalid_payloads() -> None:
    """A non-object or malformed averages payload raises ``TypeError``."""
    with pytest.raises(TypeError):
        parse_grade_averages([])
    with pytest.raises(TypeError):
        parse_grade_averages({"gemiddelden": "nope"})
