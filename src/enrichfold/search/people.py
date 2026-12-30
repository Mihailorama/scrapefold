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
_EMPHASIS = re.compile(r"\*+|(?<!\w)_+|_+(?!\w)")
_JOB = re.compile(r"([^:]+?)\s+(?:at|@)\s+(.+)")


def _profile_url(url: str) -> str:
    match = _PROFILE.fullmatch(url.strip())
    if not match:
        return ""
    slug = unquote(match[1]).lower()
    if slug == "dir" or not re.fullmatch(r"[\w-]+", slug):
        return ""
    return f"https://www.linkedin.com/in/{quote(slug)}"


def _profile(hit: SearchResult, url: str) -> PersonProfile:
    if lead := hit.raw_by_engine.get("leadocean"):
        return PersonProfile(**lead)
    title = _EMPHASIS.sub("", hit.title).strip()
    snippet = _EMPHASIS.sub("", hit.snippet).strip()
    title = re.sub(r"(?:^|[-\u2013\u2014|]\s*)LinkedIn$", "", title, flags=re.I)
    name, *details = re.split(r"\s+[-\u2013\u2014]\s+", title.strip(), maxsplit=2)
    headline = details[0] if details else ""
    company = details[1] if len(details) > 1 else ""

    if not name and (view := re.search(r"View (.+?)[\u2019']s profile\b", snippet, re.I)):
        name = view[1].strip()
    if not company:
        intro = re.split(r"[·•|\n]", snippet, maxsplit=1)[0].strip()
        if job := _JOB.fullmatch(headline):
            headline, company = job.groups()
        elif job := _JOB.fullmatch(intro):
            if not headline and not re.search(r"^As\b|\b(?:I|my|we|our)\b", job[1], re.I):
                headline = job[1]
            company = re.split(r"[,.]|\s+I\b", job[2], maxsplit=1)[0].strip()
    fields = {
        key.lower(): value.strip()
        for key, value in re.findall(r"\b(Location|Experience):\s*([^·•|\n]+)", snippet, re.I)
    }
    company = company or fields.get("experience", "")
    return PersonProfile(
        name=name.title() if name.islower() else name,
        headline=headline if len(headline) <= 120 else "",
        company=company if len(company) <= 120 else "",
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
    provider: PeopleSearchProvider | None = None,
) -> list[PersonProfile]:
    """Use a structured provider or search indexed LinkedIn profile URLs."""
    if provider is None and opts and opts.engines == ("leadocean",):
        from enrichfold.leadocean import LeadOceanClient

        # A structured lead can have no URL. Web fusion would drop it.
        provider = LeadOceanClient().search_people
    if provider is not None:
        return await provider(
            role=role, company=company, location=location, keywords=keywords, opts=opts
        )

    phrases = (value.replace('"', "").strip() for value in (role, company, location))
    terms = [f'"{phrase}"' for phrase in phrases if phrase]
    if keywords.strip():
        terms.append(keywords.strip())
    if not terms:
        raise ValueError("Provide a role, company, location or keywords")

    if opts and "leadocean" in (opts.engines or ()):
        fields = dict(role=role, company=company, location=location, keywords=keywords)
        opts = opts.with_updates(extra={**opts.extra, "leadocean_people": fields})

    profiles: dict[str, PersonProfile] = {}
    for hit in await search("site:linkedin.com/in " + " ".join(terms), opts):
        url = _profile_url(hit.url)
        if not url:
            continue
        if url not in profiles:
            profiles[url] = _profile(hit, url)
    return list(profiles.values())
