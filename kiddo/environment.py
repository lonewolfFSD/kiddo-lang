"""Lexical scoping environment for the KIDDO interpreter."""

from __future__ import annotations

from typing import Any, Optional

from kiddo.errors import KiddoNameError, suggest_identifier
from kiddo.tokens import KEYWORDS, SourceSpan


class Environment:
    """Stores variable bindings for module, function, and closure scopes."""

    def __init__(self, parent: Optional["Environment"] = None, is_root: bool = False) -> None:
        self.parent = parent
        self.is_root = is_root
        self.values: dict[str, Any] = {}

    def define(self, name: str, value: Any) -> None:
        """Bind or overwrite `name` directly in the current scope."""
        self.values[name] = value

    def assign(self, name: str, value: Any) -> None:
        """
        Assign `name`:
        - If `name` already exists in this scope, update it here.
        - If `name` exists in an enclosing *non-root* closure scope (e.g., nested helper
          function or `make_counter()` closure), update that closure binding seamlessly!
        - Otherwise create/update `name` in the current local scope (so local assignments
          inside functions never accidentally overwrite global variables).
        """
        if name in self.values:
            self.values[name] = value
            return

        env = self.parent
        while env is not None and not env.is_root:
            if name in env.values:
                env.values[name] = value
                return
            env = env.parent

        self.values[name] = value

    def get(self, name: str, span: Optional[SourceSpan] = None) -> Any:
        env: Optional[Environment] = self
        while env is not None:
            if name in env.values:
                return env.values[name]
            env = env.parent

        hint = suggest_identifier(name, self.all_names() | set(KEYWORDS.keys()))
        raise KiddoNameError(
            f"'{name}' is not defined yet.",
            span=span,
            hint=hint or f"Assign a value to '{name}' first (e.g., {name} = 0) before using it.",
        )

    def has_local(self, name: str) -> bool:
        return name in self.values

    def all_names(self) -> set[str]:
        names = set(self.values.keys())
        if self.parent is not None:
            names |= self.parent.all_names()
        return names
