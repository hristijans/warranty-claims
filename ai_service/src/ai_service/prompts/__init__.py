"""Versioned prompt files. A prompt's `id` is what audit events and traces refer to."""

import re
from dataclasses import dataclass
from pathlib import Path

_DIR = Path(__file__).parent
_ID = re.compile(r"^[a-z][a-z0-9_]*\.v[0-9]+$")

# A prompt variable may never be named like personal data; the allowed set is each file's header.
PERSONAL_DATA_WORDS = ("customer", "name", "phone", "email", "address", "contact", "owner")


class PromptError(Exception):
    pass


@dataclass(frozen=True)
class Prompt:
    id: str
    variables: tuple[str, ...]
    template: str

    def render(self, **values: str) -> str:
        if set(values) != set(self.variables):
            raise PromptError(f"{self.id} takes exactly {sorted(self.variables)}")
        return self.template.format(**values)


def load_prompt(prompt_id: str) -> Prompt:
    if not _ID.match(prompt_id):
        raise PromptError(f"invalid prompt id {prompt_id!r}")
    path = _DIR / f"{prompt_id}.md"
    if not path.is_file():
        raise PromptError(f"no prompt {prompt_id!r}")
    _, header, body = path.read_text(encoding="utf-8").split("---\n", 2)
    fields = dict(line.split(": ", 1) for line in header.strip().splitlines())
    if fields.get("id") != prompt_id:
        raise PromptError(f"{path.name} declares id {fields.get('id')!r}")
    variables = tuple(v.strip() for v in fields.get("variables", "").split(",") if v.strip())
    for variable in variables:
        if any(word in variable for word in PERSONAL_DATA_WORDS):
            raise PromptError(f"{prompt_id}: variable {variable!r} looks like personal data")
    return Prompt(id=prompt_id, variables=variables, template=body.strip())
