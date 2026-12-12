"""Loads the translated import/replacement wording for the configured Home Assistant language (async, cached by Home Assistant)."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers.translation import async_get_translations

from .const import DOMAIN
from .import_text import lang

_PREFIX = f"component.{DOMAIN}.exceptions."
_SUFFIX = ".message"


async def async_load_texts(hass: HomeAssistant, language: str | None) -> dict[str, str]:
    """Exception-category messages as ``{key: template}``.

    Backend flows have no per-user language, only ``hass.config.language``: Czech for any ``cs*`` language, English otherwise
    (the same rule as before). Home Assistant seeds a language with the English strings, so a key missing in Czech reads in English."""
    flat = await async_get_translations(hass, lang(language), "exceptions", {DOMAIN})
    return {k[len(_PREFIX) : -len(_SUFFIX)]: v for k, v in flat.items() if k.startswith(_PREFIX) and k.endswith(_SUFFIX)}
