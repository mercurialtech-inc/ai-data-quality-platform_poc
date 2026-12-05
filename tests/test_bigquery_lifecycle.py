import pytest
from unittest.mock import patch

from fastapi import HTTPException, Request
from fastapi.testclient import TestClient

from api import app, get_bigquery_service
from bigquery_service import BigQueryService


def test_bigquery_disabled(monkeypatch):

    monkeypatch.delenv(
        "BIGQUERY_PROJECT_ID",
        raising=False
    )

    with patch("api.bigquery.Client") as mock_client:

        with TestClient(app) as client:

            response = client.get("/health")

            assert response.status_code == 200
            assert app.state.bigquery_service is None

            mock_client.assert_not_called()


def test_bigquery_startup_and_shutdown(monkeypatch):

    monkeypatch.setenv(
        "BIGQUERY_PROJECT_ID",
        "test-project"
    )

    with patch("api.bigquery.Client") as mock_client:

        with TestClient(app):

            mock_client.assert_called_once_with(
                project="test-project"
            )

            assert isinstance(
                app.state.bigquery_service,
                BigQueryService
            )

            mock_client.return_value.close.assert_not_called()

        mock_client.return_value.close.assert_called_once()

        assert app.state.bigquery_service is None


def test_bigquery_service_reuse(monkeypatch):

    monkeypatch.setenv(
        "BIGQUERY_PROJECT_ID",
        "test-project"
    )

    with patch("api.bigquery.Client"):

        with TestClient(app):

            request1 = Request({
                "type": "http",
                "app": app
            })

            request2 = Request({
                "type": "http",
                "app": app
            })

            service1 = get_bigquery_service(request1)
            service2 = get_bigquery_service(request2)

            assert service1 is service2
            assert service1 is app.state.bigquery_service


def test_bigquery_dependency_unavailable(monkeypatch):

    monkeypatch.delenv(
        "BIGQUERY_PROJECT_ID",
        raising=False
    )

    with TestClient(app):

        request = Request({
            "type": "http",
            "app": app
        })

        with pytest.raises(HTTPException) as exc:

            get_bigquery_service(request)

        assert exc.value.status_code == 503