"""Evaluation data (Epic 10). Eval-scoped tables: no product query reads them.

Expected Outcomes are fixed when a case is stored. A case that a run has used is never edited;
a change is a new version of the same key.
"""

from django.db import models
from django.utils import timezone

from catalog.models import BatteryType
from policies.models import Policy, PolicyVersion

EXPECTED = ("replace", "repair", "reject", "escalate")
TAGS = ("conditional", "boundary", "uncertain_expect_escalation")


class EvalCase(models.Model):
    policy = models.ForeignKey(Policy, on_delete=models.PROTECT, related_name="eval_cases")
    battery_types = models.ManyToManyField(BatteryType, related_name="eval_cases")
    key = models.CharField(max_length=64)  # stable across versions of the same case
    version = models.PositiveIntegerField(default=1)
    name = models.CharField(max_length=200)
    answers = models.JSONField()  # fact name -> raw value; converted by the fact's type at run time
    as_of = models.DateField()
    expected = models.CharField(max_length=10)
    tags = models.JSONField(default=list)
    note = models.CharField(max_length=300, blank=True, default="")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["policy", "key", "version"], name="eval_case_version")
        ]
        ordering = ["key", "version"]

    def __str__(self) -> str:
        return f"{self.key} v{self.version}"


class EvalRunType(models.TextChoices):
    ENGINE = "engine", "Engine"
    PIPELINE = "pipeline", "Pipeline"


class EvalRunStatus(models.TextChoices):
    RUNNING = "running", "Running"
    SUCCEEDED = "succeeded", "Succeeded"
    FAILED = "failed", "Failed"


class EvalRun(models.Model):
    run_type = models.CharField(max_length=10, choices=EvalRunType.choices)
    policy = models.ForeignKey(Policy, on_delete=models.PROTECT, related_name="eval_runs")
    # Engine runs score a product version; pipeline runs score their own eval-scoped draft.
    policy_version = models.ForeignKey(
        PolicyVersion, null=True, blank=True, on_delete=models.PROTECT, related_name="eval_runs"
    )
    status = models.CharField(
        max_length=10, choices=EvalRunStatus.choices, default=EvalRunStatus.RUNNING
    )
    failure_reason = models.CharField(max_length=300, blank=True, default="")
    engine_version = models.CharField(max_length=20)
    set_version = models.CharField(max_length=16, blank=True, default="")
    config = models.JSONField(default=dict)
    report = models.JSONField(default=dict)
    draft_stats = models.JSONField(default=dict)
    created_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        return f"EvalRun {self.pk}"


class EvalResult(models.Model):
    run = models.ForeignKey(EvalRun, on_delete=models.CASCADE, related_name="results")
    case = models.ForeignKey(EvalCase, on_delete=models.PROTECT, related_name="results")
    actual = models.CharField(max_length=12)  # replace, repair, reject, escalate or incomplete
    classification = models.CharField(max_length=20)
    detail = models.JSONField(default=dict)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "case"], name="eval_result_once_per_case")
        ]
        ordering = ["case__key", "case__version"]

    def __str__(self) -> str:
        return f"EvalResult {self.run_id}/{self.case_id}"
