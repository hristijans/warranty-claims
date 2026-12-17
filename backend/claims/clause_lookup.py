"""The clauses of a policy version, stored or derived from its text."""

from ninja import Schema

from policies import clauses as logic
from policies.models import AttemptStatus, Clause, PolicyUpload, UploadAttempt


class QuotedClauseOut(Schema):
    id: str
    label: str
    page: int
    text: str


def _attempt(upload: PolicyUpload) -> UploadAttempt | None:
    found: UploadAttempt | None = (
        upload.attempts.filter(status=AttemptStatus.SUCCEEDED).order_by("-number").first()
    )
    return found if found is not None and found.text_file else None


def clause_list(upload: PolicyUpload) -> tuple[list[QuotedClauseOut], dict[tuple[int, int], str]]:
    """Clauses in order, and a map from (start, end) character span to clause id."""
    attempt = _attempt(upload)
    clauses: list[QuotedClauseOut] = []
    spans: dict[tuple[int, int], str] = {}
    if attempt is not None:
        with attempt.text_file.open("rb") as handle:
            text = handle.read().decode("utf-8")
        stored = list(Clause.objects.filter(attempt=attempt).order_by("char_start"))
        if stored:
            ordered = [(str(c.pk), c.label, c.char_start, c.char_end) for c in stored]
        else:  # clauses are normally created when an admin opens the source; derive them if not
            ordered = [
                (f"s{s.start}", i + 1, s.start, s.end)
                for i, s in enumerate(logic.initial_spans(text))
            ]
        for clause_id, label, start, end in ordered:
            clauses.append(
                QuotedClauseOut(
                    id=clause_id,
                    label=f"C{label}",
                    page=logic.page_of(attempt.page_offsets, start),
                    text=text[start:end],
                )
            )
            spans[(start, end)] = clause_id
    return clauses, spans
