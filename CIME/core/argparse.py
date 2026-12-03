"""Helpers for CIME command-line arguments."""

from argparse import Action, ArgumentParser, Namespace
from typing import Optional, Type


def deprecate_action(message: str) -> Type[Action]:
    """Create an argument action that raises a deprecation warning.

    Args:
        message: Text appended to the warning.

    Returns:
        An argument action class for the deprecated option.
    """

    class ActionStoreDeprecated(Action):
        def __call__(
            self,
            parser: ArgumentParser,
            namespace: Namespace,
            values: object,
            option_string: Optional[str] = None,
        ) -> None:
            raise DeprecationWarning(f"{option_string} is deprecated{message}")

    return ActionStoreDeprecated
