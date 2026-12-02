"""Decorators that fill a rendered page's head placeholders."""

from collections.abc import Callable
from functools import wraps


def filling(placeholder: str, head: Callable[[], str]) -> Callable[[Callable[..., str]], Callable[..., str]]:
    """A decorator that fills `placeholder` in the rendered page with `head()`.

    Head tags and inline style, outside any script, so filling them after a
    script hash has been taken changes nothing the CSP covers.
    """

    def decorate[**P](render: Callable[P, str]) -> Callable[P, str]:
        @wraps(render)
        def rendered(*args: P.args, **kwargs: P.kwargs) -> str:
            return render(*args, **kwargs).replace(placeholder, head())

        return rendered

    return decorate
