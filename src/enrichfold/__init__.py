"""Provider-neutral, provenance-first entity enrichment."""

from .ads import AdyntelProvider, KeysSoProvider, advertiser_inn
from .company import EgrulProvider, KonturFocusProvider, RusprofileProvider, company_card
from .grounding import CitationCoverage, GroundingValidator, find_citations
from .identity import (
    DEFAULT_FREE_EMAIL_DOMAINS,
    DEFAULT_GENERIC_COMPANY_NAMES,
    CompanyIdentity,
    SiteIdentity,
    canonical_website_domain,
    company_email_domain,
    company_name_matches_domain,
    derive_company_identity,
    is_free_email_domain,
    is_generic_company_name,
)
from .keenable import KeenableProvider
from .leadocean import LeadOceanClient, LeadOceanPerson
from .models import (
    Claim,
    EnrichmentResult,
    Entity,
    Evidence,
    FieldResolution,
    ReconciliationResult,
    ResolvedAttribute,
)
from .monid import MonidClient, MonidProvider, MonidResponse
from .pipeline import DiscoveryProvider, EnrichmentPipeline, reconcile_claims
from .research import (
    EvidenceAssessment,
    EvidenceValidator,
    EvidenceVerdict,
    ProviderOutput,
    ProviderRun,
    ProviderSpec,
    ResearchBudget,
    ResearchEngine,
    ResearchProvider,
    ResearchResult,
)
from .scrapefold import ScrapefoldScrapeProvider
from .search.provider import WebSearchProvider
from .sproutsdata import SproutsDataProvider
from .treg import TregClient, TregProvider, TregResponse

__all__ = [
    "DEFAULT_FREE_EMAIL_DOMAINS",
    "DEFAULT_GENERIC_COMPANY_NAMES",
    "AdyntelProvider",
    "CitationCoverage",
    "Claim",
    "CompanyIdentity",
    "DiscoveryProvider",
    "EgrulProvider",
    "EnrichmentPipeline",
    "EnrichmentResult",
    "Entity",
    "Evidence",
    "EvidenceAssessment",
    "EvidenceValidator",
    "EvidenceVerdict",
    "FieldResolution",
    "GroundingValidator",
    "KeenableProvider",
    "KeysSoProvider",
    "KonturFocusProvider",
    "LeadOceanClient",
    "LeadOceanPerson",
    "MonidClient",
    "MonidProvider",
    "MonidResponse",
    "ProviderOutput",
    "ProviderRun",
    "ProviderSpec",
    "ReconciliationResult",
    "ResearchBudget",
    "ResearchEngine",
    "ResearchProvider",
    "ResearchResult",
    "ResolvedAttribute",
    "RusprofileProvider",
    "ScrapefoldScrapeProvider",
    "SiteIdentity",
    "SproutsDataProvider",
    "TregClient",
    "TregProvider",
    "TregResponse",
    "WebSearchProvider",
    "advertiser_inn",
    "canonical_website_domain",
    "company_card",
    "company_email_domain",
    "company_name_matches_domain",
    "derive_company_identity",
    "find_citations",
    "is_free_email_domain",
    "is_generic_company_name",
    "reconcile_claims",
]
