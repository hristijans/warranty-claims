"""Errors of the model layer. Each one fails the call hard; none carries a partial result."""


class ModelError(Exception):
    """Base of every model-layer failure."""


class ModelConfigError(ModelError):
    """The task is unknown, or its model or budget is not configured."""


class ModelOutputInvalid(ModelError):
    """Output never matched the schema within the retry limit."""


class BudgetExceeded(ModelError):
    """The task's monthly token budget is used up."""


class AuditUnavailable(ModelError):
    """The call could not be audited, so no result is released."""


class ModelCallFailed(ModelError):
    """The provider raised (outage, timeout); callers decide how to degrade."""
