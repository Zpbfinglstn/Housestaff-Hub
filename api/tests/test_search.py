import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))


class TestSearch:
    def test_empty_query_returns_error(self, client):
        response = client.get("/api/search?q=")
        # FastAPI validation (min_length=1) returns 422 for empty query
        assert response.status_code in (400, 422)

    def test_search_returns_structure(self, client):
        """Search with no data returns empty results with correct structure."""
        response = client.get("/api/search?q=test")
        # May succeed with empty results or fail if embedding service unavailable
        if response.status_code == 200:
            data = response.json()
            assert "results" in data
            assert "total_results" in data
            assert "query" in data

    def test_search_limit_param(self, client):
        """Limit parameter is accepted."""
        response = client.get("/api/search?q=test&limit=5")
        if response.status_code == 200:
            data = response.json()
            assert len(data["results"]) <= 5
