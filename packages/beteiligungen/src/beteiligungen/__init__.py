"""Municipal organisations and holdings application package.

Loads statutory holdings overviews through a pure sandboxed reader, matches
printed names against the instance's ``organisations.toml``, releases
organisations, relations, yearly facts and checks into ``published.*``, and
freezes read-API answers validated against ``spec/api/beteiligungen.openapi.yaml``.

Knows no municipality and no organisation; depends only on ``malenter`` and
``haushaltsrecht``.
"""

from __future__ import annotations

__all__: list[str] = []
