from google import genai
from google.genai import types


class EmbeddingService:

    def __init__(self, client: genai.Client, model: str, dimensions: int):
        self.client = client
        self.model = model
        self.dimensions = dimensions

    def embed(self, txt: str) -> list[float]:

        if not isinstance(txt, str):
            raise TypeError("Embedding input must be a string.")

        if not txt.strip():
            raise ValueError("Embedding input cannot be empty or whitespace.")

        response = self.client.models.embed_content(
            model=self.model,
            contents=txt,
            config=types.EmbedContentConfig(
                output_dimensionality=self.dimensions
            )
        )

        if not response.embeddings:
            raise ValueError("Embedding API returned no embeddings.")

        if len(response.embeddings) != 1:
            raise ValueError("Expected exactly one embedding.")

        vector = response.embeddings[0].values

        if not vector:
            raise ValueError("Embedding API returned an empty vector.")

        if len(vector) != self.dimensions:
            raise ValueError(
                f"Expected {self.dimensions} dimensions, received {len(vector)}."
            )

        return vector