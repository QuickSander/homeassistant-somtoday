"""Typed data models and parsers for the SomToday integration.

This module contains no Home Assistant imports. The authentication layer and
its tests only rely on these plain dataclasses.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol, runtime_checkable

from .const import (
    CONF_ACCOUNT_ID,
    CONF_API_URL,
    CONF_REFRESH_TOKEN,
    CONF_STUDENT_ID,
    CONF_STUDENT_NAME,
    DEFAULT_API_URL,
    SCOPE,
    TOKEN_REFRESH_MARGIN,
)


def utcnow() -> datetime:
    """Return the current time as a timezone-aware UTC datetime."""
    return datetime.now(UTC)


@runtime_checkable
class _HasData(Protocol):
    """Minimal config entry interface needed by :meth:`SomTodayTokens.from_entry`."""

    data: Mapping[str, Any]


def _as_str(value: Any) -> str | None:
    """Return ``value`` as a string, or ``None`` when it is empty."""
    if value is None:
        return None
    text = str(value)
    return text or None


def _first_link_id(payload: Mapping[str, Any]) -> Any:
    """Return the id of the first ``links`` entry, falling back to ``id``."""
    links = payload.get("links")
    if isinstance(links, Sequence) and not isinstance(links, (str, bytes)):
        for link in links:
            if isinstance(link, Mapping) and link.get("id") is not None:
                return link["id"]
    return payload.get("id")


@dataclass(frozen=True, slots=True)
class Account:
    """A SomToday account as returned by ``/rest/v1/account/me``."""

    id: str
    username: str | None = None

    @classmethod
    def from_api(cls, payload: Mapping[str, Any]) -> Account:
        """Build an :class:`Account` from a single ``account/me`` object."""
        account_id = _first_link_id(payload)
        if account_id is None:
            raise ValueError("Account entry is missing a usable id")
        return cls(id=str(account_id), username=_as_str(payload.get("username")))


def parse_account(payload: Any) -> Account:
    """Parse a ``/rest/v1/account/me`` payload into an :class:`Account`."""
    if not isinstance(payload, Mapping):
        raise TypeError("Unexpected account payload")
    return Account.from_api(payload)


def _coerce_student_id(value: Any) -> int:
    """Coerce a SomToday student identifier to an ``int``."""
    if isinstance(value, bool) or value is None:
        raise ValueError("Student entry is missing a usable id")
    if isinstance(value, int):
        return value
    try:
        return int(str(value))
    except (TypeError, ValueError) as err:
        raise ValueError("Student entry is missing a usable id") from err


@dataclass(frozen=True, slots=True)
class Student:
    """A student as returned by ``/rest/v1/leerlingen``."""

    id: int
    leerlingnummer: str | None = None
    roepnaam: str | None = None
    achternaam: str | None = None
    email: str | None = None
    mobiel_nummer: str | None = None
    geboortedatum: str | None = None
    geslacht: str | None = None
    pasfoto: str | None = None

    @property
    def display_name(self) -> str:
        """Return a human-readable name for the student."""
        parts = [part for part in (self.roepnaam, self.achternaam) if part]
        if parts:
            return " ".join(parts)
        return self.leerlingnummer or str(self.id)

    @staticmethod
    def _extract_id(payload: Mapping[str, Any]) -> Any:
        """Return the student id from ``links`` or the top-level ``id``."""
        links = payload.get("links")
        if isinstance(links, Sequence) and not isinstance(links, (str, bytes)):
            for link in links:
                if (
                    isinstance(link, Mapping)
                    and link.get("rel") == "self"
                    and link.get("id") is not None
                ):
                    return link["id"]
            for link in links:
                if isinstance(link, Mapping) and link.get("id") is not None:
                    return link["id"]
        return payload.get("id")

    @classmethod
    def from_api(cls, payload: Mapping[str, Any]) -> Student:
        """Build a :class:`Student` from a single ``leerlingen`` object."""
        student_id = _coerce_student_id(cls._extract_id(payload))

        additional = payload.get("additionalObjects") or {}
        pasfoto: str | None = None
        if isinstance(additional, Mapping):
            pasfoto_object = additional.get("pasfoto") or {}
            if isinstance(pasfoto_object, Mapping):
                pasfoto = _as_str(pasfoto_object.get("datauri"))

        return cls(
            id=student_id,
            leerlingnummer=_as_str(payload.get("leerlingnummer")),
            roepnaam=_as_str(payload.get("roepnaam")),
            achternaam=_as_str(payload.get("achternaam")),
            email=_as_str(payload.get("email")),
            mobiel_nummer=_as_str(payload.get("mobielNummer")),
            geboortedatum=_as_str(payload.get("geboortedatum")),
            geslacht=_as_str(payload.get("geslacht")),
            pasfoto=pasfoto,
        )


def parse_students(payload: Any) -> list[Student]:
    """Parse a ``/rest/v1/leerlingen`` payload into a list of students.

    Both the documented ``{"items": [...]}`` shape and a plain list are
    tolerated.
    """
    if isinstance(payload, Mapping):
        entries: Any = payload.get("items", [])
    elif isinstance(payload, Sequence) and not isinstance(payload, (str, bytes)):
        entries = payload
    else:
        raise TypeError("Unexpected student list payload")

    if not isinstance(entries, Sequence) or isinstance(entries, (str, bytes)):
        raise TypeError("Unexpected student list payload")

    students: list[Student] = []
    for entry in entries:
        if not isinstance(entry, Mapping):
            raise TypeError("Unexpected student entry in payload")
        students.append(Student.from_api(entry))
    return students


def _parse_datetime(value: Any) -> datetime | None:
    """Parse an ISO-8601 datetime, returning ``None`` when unusable."""
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _as_float(value: Any) -> float | None:
    """Coerce a SomToday numeric value to ``float``, or ``None``.

    SomToday returns grades as strings (``"7.9"``) via the JSON API, but some
    rows are not numeric at all (``"V"``, ``"O"``, ``""``). Those count as
    "no grade" rather than a parse error. A Dutch decimal comma is tolerated.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", ".")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _split_not_made(value: Any) -> tuple[Any, bool]:
    """Return a display value and whether the portal marked it as not made.

    The portal appends ``" !"`` (sometimes ``"!"`` without the space) to a
    result that was not made. The marker is stripped so the value stays numeric,
    but the signal is returned instead of being dropped.
    """
    if not isinstance(value, str):
        return value, False
    stripped = value.rstrip()
    if not stripped.endswith("!"):
        return value, False
    return stripped[:-1].rstrip(), True


def _is_present(value: Any) -> bool:
    """Return whether an optional object is present and non-empty."""
    if isinstance(value, Mapping):
        return bool(value)
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        return bool(value)
    return value is not None and value is not False and value != ""


def _as_text(value: Any) -> str | None:
    """Return a display string from a scalar or a sequence of scalars.

    SomToday returns ``docentAfkortingen`` either as a single string or as a
    list of abbreviations depending on the appointment; both are tolerated.
    """
    if value is None:
        return None
    if isinstance(value, str):
        return value or None
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        parts = [_as_text(item) for item in value]
        joined = ", ".join(part for part in parts if part)
        return joined or None
    return _as_str(value)


def _extract_student_ids(payload: Mapping[str, Any]) -> frozenset[int]:
    """Return the student ids referenced by an appointment.

    The ids live in ``additionalObjects.leerlingen.items[].links[0].id`` and are
    absent for the common single-student shape.
    """
    additional = payload.get("additionalObjects")
    if not isinstance(additional, Mapping):
        return frozenset()
    leerlingen = additional.get("leerlingen")
    if not isinstance(leerlingen, Mapping):
        return frozenset()
    items = leerlingen.get("items")
    if not isinstance(items, Sequence) or isinstance(items, (str, bytes)):
        return frozenset()

    student_ids: set[int] = set()
    for item in items:
        if not isinstance(item, Mapping):
            continue
        try:
            student_ids.add(_coerce_student_id(_first_link_id(item)))
        except ValueError:
            continue
    return frozenset(student_ids)


@dataclass(frozen=True, slots=True)
class Lesson:
    """A single appointment (lesson) from ``/rest/v1/afspraken``."""

    id: str | None
    subject: str | None
    subject_abbr: str | None
    teacher: str | None
    room: str | None
    start: datetime
    end: datetime
    title: str | None
    type: str | None
    student_ids: frozenset[int] = frozenset()

    @classmethod
    def from_api(cls, payload: Mapping[str, Any]) -> Lesson:
        """Build a :class:`Lesson` from a single ``afspraken`` object.

        Raises :class:`ValueError` when the appointment has no usable start or
        end time, so :func:`parse_lesson` can skip it.
        """
        start = _parse_datetime(payload.get("beginDatumTijd"))
        end = _parse_datetime(payload.get("eindDatumTijd"))
        if start is None or end is None:
            raise ValueError("Lesson is missing a usable start or end time")

        # The ``additional`` query parameters (vak, docentAfkortingen) are
        # returned nested under ``additionalObjects``. A flat payload is also
        # tolerated (older fixtures/proxies put the objects at the top level).
        additional = payload.get("additionalObjects")
        if not isinstance(additional, Mapping):
            additional = {}

        subject: str | None = None
        subject_abbr: str | None = None
        vak = additional.get("vak")
        if not isinstance(vak, Mapping):
            vak = payload.get("vak")
        if isinstance(vak, Mapping):
            subject = _as_str(vak.get("naam"))
            subject_abbr = _as_str(vak.get("afkorting"))

        teacher = _as_text(additional.get("docentAfkortingen"))
        if teacher is None:
            teacher = _as_text(payload.get("docentAfkortingen"))

        lesson_type: str | None = None
        afspraak_type = payload.get("afspraakType")
        if isinstance(afspraak_type, Mapping):
            lesson_type = _as_str(afspraak_type.get("naam"))

        return cls(
            id=_as_str(_first_link_id(payload)),
            subject=subject,
            subject_abbr=subject_abbr,
            teacher=teacher,
            room=_as_str(payload.get("locatie")),
            start=start,
            end=end,
            title=_as_str(payload.get("titel")),
            type=lesson_type,
            student_ids=_extract_student_ids(payload),
        )


def parse_lesson(payload: Any) -> Lesson | None:
    """Parse a single appointment, returning ``None`` when unparseable."""
    if not isinstance(payload, Mapping):
        return None
    try:
        return Lesson.from_api(payload)
    except (TypeError, ValueError):
        return None


def parse_lessons(payload: Any) -> list[Lesson]:
    """Parse an ``afspraken`` payload into a list of lessons.

    Both the documented ``{"items": [...]}`` shape and a plain list are
    tolerated. Individual appointments that cannot be parsed are skipped.
    """
    if isinstance(payload, Mapping):
        entries: Any = payload.get("items", [])
    elif isinstance(payload, Sequence) and not isinstance(payload, (str, bytes)):
        entries = payload
    else:
        raise TypeError("Unexpected lesson list payload")

    if not isinstance(entries, Sequence) or isinstance(entries, (str, bytes)):
        raise TypeError("Unexpected lesson list payload")

    lessons: list[Lesson] = []
    for entry in entries:
        lesson = parse_lesson(entry)
        if lesson is not None:
            lessons.append(lesson)
    return lessons


@dataclass(frozen=True, slots=True)
class Grade:
    """A single result row from a grade endpoint."""

    id: str | None
    result: float | None
    valid_result: float | None
    date: datetime | None
    counts: bool
    type: str | None
    subject: str | None
    subject_abbr: str | None
    not_made: bool = False
    imported: bool = False

    @property
    def value(self) -> float | None:
        """Return the grade that counts (``geldendResultaat`` or ``resultaat``)."""
        if self.valid_result is not None:
            return self.valid_result
        return self.result

    @property
    def is_average_column(self) -> bool:
        """Return whether this row is a computed average column.

        SomToday returns its own averages (``ToetssoortGemiddeldeKolom``,
        ``PeriodeGemiddeldeKolom``, ...) as ordinary rows. They must be
        excluded when the integration computes its own average per subject, or
        averages would be averaged.
        """
        return bool(self.type) and self.type.endswith("GemiddeldeKolom")

    @classmethod
    def from_api(cls, payload: Mapping[str, Any]) -> Grade:
        """Build a :class:`Grade` from a single result object.

        Both the legacy ``huidigVoorLeerling`` shape (``geldendResultaat``,
        ``teltNietmee``) and the current dossier shape (``cijfer``,
        ``formattedResultaat``, ``bijzonderheid``) are accepted. The subject
        lives in the top-level ``vak`` relation or in
        ``additionalObjects.vaknaam``. Raises :class:`ValueError` when the row
        has no usable id.
        """
        grade_id = _first_link_id(payload)
        if grade_id is None:
            raise ValueError("Grade entry is missing a usable id")

        additional = payload.get("additionalObjects")
        if not isinstance(additional, Mapping):
            additional = {}

        subject: str | None = None
        subject_abbr: str | None = None
        vak = payload.get("vak")
        if not isinstance(vak, Mapping):
            vak = additional.get("vak")
        if isinstance(vak, Mapping):
            subject = _as_str(vak.get("naam"))
            subject_abbr = _as_str(vak.get("afkorting"))
        if subject is None:
            subject = _as_str(additional.get("vaknaam"))

        # ``cijfer`` is the current shape; ``geldendResultaat``/``resultaat``
        # are the legacy columns. ``formattedResultaat`` is the display value
        # (``"7,5"``) and is only used when no numeric field is present.
        formatted_raw, formatted_not_made = _split_not_made(
            payload.get("formattedResultaat")
        )
        formatted = _as_float(formatted_raw)
        result = _as_float(payload.get("resultaat"))
        if result is None:
            result = formatted
        valid_result = _as_float(payload.get("geldendResultaat"))
        if valid_result is None:
            valid_result = _as_float(payload.get("cijfer"))
        if valid_result is None:
            valid_result = formatted

        bijzonderheid = _as_str(payload.get("bijzonderheid"))
        if bijzonderheid is not None:
            marker = bijzonderheid.lower()
            counts = marker != "teltnietmee"
            not_made = marker == "nietgemaakt"
        else:
            counts = not bool(payload.get("teltNietmee", False))
            not_made = bool(payload.get("toetsNietGemaakt", False))
        # The display marker is a second, independent signal: a row without the
        # ``bijzonderheid`` field can still be flagged through ``formatted``.
        not_made = not_made or formatted_not_made

        return cls(
            id=_as_str(grade_id),
            result=result,
            valid_result=valid_result,
            date=(
                _parse_datetime(payload.get("datumInvoer"))
                or _parse_datetime(payload.get("datumInvoerEerstePoging"))
                or _parse_datetime(payload.get("datumInvoerHerkansing1"))
            ),
            counts=counts,
            type=_as_str(payload.get("type")),
            subject=subject,
            subject_abbr=subject_abbr,
            not_made=not_made,
            # A result imported from another subject (for example an SE grade)
            # would otherwise be counted twice when both dossiers are read.
            imported=_is_present(payload.get("resultaatAnderVakKolom")),
        )


def parse_grade(payload: Any) -> Grade | None:
    """Parse a single grade row, returning ``None`` when unparseable."""
    if not isinstance(payload, Mapping):
        return None
    try:
        return Grade.from_api(payload)
    except (TypeError, ValueError):
        return None


def parse_grades(payload: Any) -> list[Grade]:
    """Parse a ``resultaten`` payload into a list of grades.

    Both the documented ``{"items": [...]}`` shape and a plain list are
    tolerated. Individual rows that cannot be parsed are skipped, so one
    malformed grade never discards the whole list.
    """
    if isinstance(payload, Mapping):
        entries: Any = payload.get("items", [])
    elif isinstance(payload, Sequence) and not isinstance(payload, (str, bytes)):
        entries = payload
    else:
        raise TypeError("Unexpected grade list payload")

    if not isinstance(entries, Sequence) or isinstance(entries, (str, bytes)):
        raise TypeError("Unexpected grade list payload")

    grades: list[Grade] = []
    for entry in entries:
        grade = parse_grade(entry)
        if grade is not None:
            grades.append(grade)
    return grades


def parse_grade_averages(payload: Any) -> tuple[float | None, dict[str, float]]:
    """Parse the placement subject averages.

    Returns the overall ``voortgangsdossierGemiddelde`` — the weighted number
    SomToday shows on the grades overview — and the report average per subject.
    ``formattedResultaat`` is used when the numeric ``cijfer`` is absent.
    Unparseable rows are skipped; a bad top-level payload raises ``TypeError``.
    """
    if not isinstance(payload, Mapping):
        raise TypeError("Unexpected grade averages payload")

    entries = payload.get("gemiddelden", [])
    if not isinstance(entries, Sequence) or isinstance(entries, (str, bytes)):
        raise TypeError("Unexpected grade averages payload")

    averages: dict[str, float] = {}
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        subject: str | None = None
        vakkeuze = entry.get("vakkeuze")
        if isinstance(vakkeuze, Mapping):
            vak = vakkeuze.get("vak")
            if isinstance(vak, Mapping):
                subject = _as_str(vak.get("naam")) or _as_str(vak.get("afkorting"))
        result = entry.get("voortgangsdossierResultaat")
        value: float | None = None
        if isinstance(result, Mapping):
            value = _as_float(result.get("cijfer"))
            if value is None:
                formatted, _ = _split_not_made(result.get("formattedResultaat"))
                value = _as_float(formatted)
        if subject is None or value is None:
            continue
        averages[subject] = round(value, 1)

    return _as_float(payload.get("voortgangsdossierGemiddelde")), averages


@dataclass(slots=True)
class SomTodayTokens:
    """OAuth2 tokens and derived metadata for a SomToday account."""

    access_token: str
    refresh_token: str
    api_url: str
    expires_at: datetime
    tenant: str | None = None
    token_type: str = "Bearer"
    scope: str = SCOPE
    id_token: str | None = None
    account_id: str | None = None
    student_id: int | None = None
    student_name: str | None = None

    @property
    def is_expired(self) -> bool:
        """Return ``True`` when the access token has expired."""
        return self.expires_at <= utcnow()

    def expires_soon(self, margin: int = TOKEN_REFRESH_MARGIN) -> bool:
        """Return ``True`` when the access token expires within ``margin`` seconds."""
        return self.expires_at - utcnow() <= timedelta(seconds=margin)

    @classmethod
    def from_token_response(
        cls,
        payload: Mapping[str, Any],
        *,
        now: datetime | None = None,
        fallback_refresh_token: str | None = None,
        fallback_api_url: str | None = None,
        fallback_tenant: str | None = None,
    ) -> SomTodayTokens:
        """Build tokens from the ``/oauth2/token`` JSON response.

        ``fallback_refresh_token`` preserves the previous refresh token when a
        refresh response omits it (no-op rotation). ``fallback_api_url`` and
        ``fallback_tenant`` preserve the values of a previous token when the
        token endpoint does not echo them.
        """
        try:
            access_token = str(payload["access_token"])
        except (KeyError, TypeError) as err:
            raise ValueError("Token response is missing required fields") from err

        refresh_token = payload.get("refresh_token")
        if not refresh_token:
            if not fallback_refresh_token:
                raise ValueError("Token response is missing required fields")
            refresh_token = fallback_refresh_token

        now = now or utcnow()
        try:
            expires_in = int(payload.get("expires_in", 3600))
        except (TypeError, ValueError) as err:
            raise ValueError("Token response has an invalid expires_in") from err

        return cls(
            access_token=access_token,
            refresh_token=str(refresh_token),
            api_url=str(
                payload.get("somtoday_api_url") or fallback_api_url or DEFAULT_API_URL
            ),
            expires_at=now + timedelta(seconds=expires_in),
            tenant=payload.get("somtoday_tenant") or fallback_tenant,
            token_type=str(payload.get("token_type") or "Bearer"),
            scope=str(payload.get("scope") or SCOPE),
            id_token=payload.get("id_token"),
        )

    @classmethod
    def from_entry(cls, entry: _HasData) -> SomTodayTokens:
        """Restore tokens and account metadata from a config entry.

        Only the refresh token, API URL and account metadata are persisted, so
        the access token is empty and ``expires_at`` is set to now. This forces
        :meth:`SomTodayAuth.async_ensure_valid` to refresh before the first
        request.
        """
        data = entry.data
        student_id = data.get(CONF_STUDENT_ID)
        return cls(
            access_token="",
            refresh_token=str(data[CONF_REFRESH_TOKEN]),
            api_url=str(data.get(CONF_API_URL) or DEFAULT_API_URL),
            expires_at=utcnow(),
            account_id=_as_str(data.get(CONF_ACCOUNT_ID)),
            student_id=int(student_id) if student_id is not None else None,
            student_name=_as_str(data.get(CONF_STUDENT_NAME)),
        )

    def as_entry_data(self) -> dict[str, Any]:
        """Return the fields that should be persisted in the config entry."""
        data: dict[str, Any] = {
            CONF_REFRESH_TOKEN: self.refresh_token,
            CONF_API_URL: self.api_url,
        }
        if self.account_id is not None:
            data[CONF_ACCOUNT_ID] = self.account_id
        if self.student_id is not None:
            data[CONF_STUDENT_ID] = self.student_id
        if self.student_name is not None:
            data[CONF_STUDENT_NAME] = self.student_name
        return data
