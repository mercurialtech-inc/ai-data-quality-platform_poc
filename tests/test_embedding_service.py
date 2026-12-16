from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from embedding_service import EmbeddingService


@pytest.fixture
def service():
    return EmbeddingService(
        client=Mock(),
        model="test-model",
        dimensions=3,
    )


# Successful embedding generation
def test_single_vector_and_request_configuration(service):

    api = service.client.models.embed_content

    api.return_value.embeddings = [
        SimpleNamespace(values=[0.1, -0.2, 0.3])
    ]

    assert service.embed("Net revenue") == [0.1, -0.2, 0.3]

    api.assert_called_once()

    args = api.call_args.kwargs

    assert args["model"] == "test-model"
    assert args["contents"] == "Net revenue"
    assert args["config"].output_dimensionality == 3


# Invalid input types
@pytest.mark.parametrize("value", [None, 42, ["text"]])
def test_reject_non_string_before_request(service, value):

    with pytest.raises(TypeError, match="string"):
        service.embed(value)

    service.client.models.embed_content.assert_not_called()


# Empty and whitespace inputs
@pytest.mark.parametrize("value", ["", "  \t\n"])
def test_reject_blank_before_request(service, value):

    with pytest.raises(ValueError, match="empty"):
        service.embed(value)

    service.client.models.embed_content.assert_not_called()


# Invalid API responses
@pytest.mark.parametrize(
    ("vectors", "error"),
    [
        (None, "no embeddings"),
        ([], "no embeddings"),
        ([[1.0] * 3, [2.0] * 3], "exactly one"),
        ([None], "empty vector"),
        ([[]], "empty vector"),
        ([[0.1, 0.2]], "Expected 3 dimensions, received 2"),
        ([[0.1] * 4], "Expected 3 dimensions, received 4"),
    ],
)
def test_reject_unusable_response(service, vectors, error):

    api = service.client.models.embed_content

    api.return_value.embeddings = (
        None
        if vectors is None
        else [SimpleNamespace(values=v) for v in vectors]
    )

    with pytest.raises(ValueError, match=error):
        service.embed("Refund policy")


# External API failure
def test_provider_error_propagates(service):

    service.client.models.embed_content.side_effect = TimeoutError(
        "provider timeout"
    )

    with pytest.raises(TimeoutError, match="provider timeout"):
        service.embed("Net revenue")