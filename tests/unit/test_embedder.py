"""Unit and live tests for local embedding client (Phase 3)."""

from unittest.mock import MagicMock, patch
import httpx
import pytest

from backend.indexing.embedder import EmbedderError, get_embedding, get_embeddings


def test_embed_batch_mocked():
    fake_embeddings = [[0.1, 0.2, 0.3], [0.4, 0.5, 0.6]]
    mock_resp = MagicMock(spec=httpx.Response)
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"embeddings": fake_embeddings}

    with patch("httpx.Client.post", return_value=mock_resp):
        res = get_embeddings(["doc one", "doc two"])
        assert res == fake_embeddings


def test_embed_fallback_legacy_mocked():
    # Modern /api/embed returns 404, fallback calls legacy /api/embeddings per item
    mock_404 = MagicMock(spec=httpx.Response)
    mock_404.status_code = 404

    mock_legacy_1 = MagicMock(spec=httpx.Response)
    mock_legacy_1.status_code = 200
    mock_legacy_1.json.return_value = {"embedding": [1.0, 0.0]}

    mock_legacy_2 = MagicMock(spec=httpx.Response)
    mock_legacy_2.status_code = 200
    mock_legacy_2.json.return_value = {"embedding": [0.0, 1.0]}

    with patch(
        "httpx.Client.post", side_effect=[mock_404, mock_legacy_1, mock_legacy_2]
    ):
        res = get_embeddings(["first", "second"])
        assert res == [[1.0, 0.0], [0.0, 1.0]]


def test_embed_error_after_retries():
    with patch(
        "httpx.Client.post", side_effect=httpx.ConnectError("Connection refused")
    ):
        with pytest.raises(EmbedderError):
            get_embedding("test text")


@pytest.mark.llm
def test_embed_live_nomic():
    """Live integration test against local nomic-embed-text model."""
    vector = get_embedding("Local confidential document analysis", timeout=60.0)
    assert isinstance(vector, list)
    assert len(vector) == 768  # nomic-embed-text standard 768-dim
