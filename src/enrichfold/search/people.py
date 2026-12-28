"""People search from indexed LinkedIn profiles (ENRICHFOLD-13)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import quote, unquote

from enrichfold.search.api import search
from enrichfold.search.options import SearchOptions
from enrichfold.search.types import SearchResult


@dataclass(frozen=True)
class PersonProfile:
    """An unverified lead. Missing details stay empty."""

    name: str
    headline: str
    company: str
    location: str
    profile_url: str
    engine: str
    snippet: str


class PeopleSearchProvider(Protocol):
    async def __call__(
        self,
        *,
        role: str = "",
        company: str = "",
        location: str = "",
        keywords: str = "",
        opts: SearchOptions | None = None,
    ) -> list[PersonProfile]: ...


_PROFILE = re.compile(
    r"(?:https?://)?(?:www\.|[a-z]{2}\.)?linkedin\.com/in/([^/?#\s]+)/?(?:[?#].*)?", re.I
)
_JOB = re.compile(r"([^:]+?) (?:at|@) (.+)")


def _profile(hit: SearchResult, url: str) -> PersonProfile:
    title = re.sub(r"(?:^|[-\u2013\u2014|]\s*)LinkedIn$", "", hit.title.strip(), flags=re.I)
    name, *details = re.split(r"\s+[-\u2013\u2014]\s+", title.strip(), maxsplit=2)
    headline = details[0] if details else ""
    company = details[1] if len(details) > 1 else ""

    if not name and (view := re.search(r"View (.+?)[\u2019']s profile\b", hit.snippet, re.I)):
        name = view[1]
    if not company:
        intro = re.split(r"[·•|\n]", hit.snippet, maxsplit=1)[0].strip()
        if job := _JOB.fullmatch(headline):
            headline, company = job.groups()
        elif job := _JOB.fullmatch(intro):
            headline = headline or job[1]
            company = job[2]
    fields = {
        key.lower(): value.strip()
        for key, value in re.findall(r"\b(Location|Experience):\s*([^·•|\n]+)", hit.snippet, re.I)
    }
    return PersonProfile(
        name=name,
        headline=headline,
        company=company or fields.get("experience", ""),
        location=fields.get("location", ""),
        profile_url=url,
        engine=hit.engines[0] if hit.engines else "",
        snippet=hit.snippet,
    )


async def search_people(
    *,
    role: str = "",
    company: str = "",
    location: str = "",
    keywords: str = "",
    opts: SearchOptions | None = None,
) -> list[PersonProfile]:
    """Search LinkedIn profile URLs through the configured web search engines."""
    phrases = (value.replace('"', "").strip() for value in (role, company, location))
    terms = [f'"{phrase}"' for phrase in phrases if phrase]
    if keywords.strip():
        terms.append(keywords.strip())
    if not terms:
        raise ValueError("Provide a role, company, location or keywords")

    profiles: dict[str, PersonProfile] = {}
    for hit in await search("site:linkedin.com/in " + " ".join(terms), opts):
        match = _PROFILE.fullmatch(hit.url.strip())
        if not match:
            continue
        slug = unquote(match[1]).lower()
        if slug == "dir" or not re.fullmatch(r"[\w-]+", slug):
            continue
        url = f"https://www.linkedin.com/in/{quote(slug)}"
        if url not in profiles:
            profiles[url] = _profile(hit, url)
    return list(profiles.values())
