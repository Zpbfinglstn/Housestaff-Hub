import json
import logging
import re
import time
from urllib.parse import quote

logger = logging.getLogger(__name__)


class CrossrefService:
    """Resolve DOI metadata via the Crossref REST API (free, no API key needed)."""

    _base_url = "https://api.crossref.org/works"
    _max_bytes = 5 * 1024 * 1024
    _total_seconds = 20

    def resolve_doi(self, doi: str) -> dict | None:
        """
        Look up article metadata by DOI.
        Returns dict with keys: title, abstract, journal, authors, published_date
        Returns None if DOI is invalid or Crossref has no data.
        """
        import httpx

        doi = doi.strip()
        # Clean common URL patterns
        doi = re.sub(r"^https?://dx\.doi\.org/", "", doi)
        doi = re.sub(r"^https?://doi\.org/", "", doi)
        doi = doi.rstrip("/")

        if not doi.startswith("10."):
            return None

        # Quoted, so the DOI stays one path segment and cannot reach another
        # Crossref endpoint. Redirects are not followed (httpx default).
        url = f"{self._base_url}/{quote(doi, safe='')}"
        deadline = time.monotonic() + self._total_seconds
        try:
            with httpx.stream(
                "GET", url, headers={"Accept": "application/json"}, timeout=10
            ) as response:
                response.raise_for_status()
                body = bytearray()
                for chunk in response.iter_bytes():
                    body += chunk
                    if len(body) > self._max_bytes or time.monotonic() > deadline:
                        raise ValueError("answer too large or too slow")
            item = json.loads(body)["message"]
        except Exception as error:
            # What was typed stays out of the log.
            logger.warning("Crossref lookup failed: %s", type(error).__name__)
            return None

        # Extract title (Crossref returns a list)
        title_parts = item.get("title", [])
        title = " ".join(title_parts).strip() if title_parts else None

        # Extract abstract
        abstract = item.get("abstract", "") or ""
        # Remove HTML tags from abstract
        if abstract:
            abstract = re.sub(r"<[^>]+>", "", abstract).strip()

        # Extract journal
        journal = (
            item.get("container-title", [{}])
            and item.get("container-title", [{}])[0]
        ) if item.get("container-title") else None

        # Extract authors
        authors = []
        for author in item.get("author", []):
            name_parts = []
            if author.get("given"):
                name_parts.append(author["given"])
            if author.get("family"):
                name_parts.append(author["family"])
            if name_parts:
                authors.append(" ".join(name_parts))

        # Extract published date
        published_date = None
        published = item.get("published-print") or item.get("published-online") or item.get("published")
        if published and isinstance(published, dict):
            date_parts = published.get("date-parts", [[]])
            if date_parts and date_parts[0]:
                year = date_parts[0][0]
                month = date_parts[0][1] if len(date_parts[0]) > 1 else 1
                day = date_parts[0][2] if len(date_parts[0]) > 2 else 1
                published_date = f"{year}-{month:02d}-{day:02d}"

        return {
            "title": title,
            "abstract": abstract,
            "journal": journal,
            "authors": authors,
            "published_date": published_date,
            "doi": doi,
        }
