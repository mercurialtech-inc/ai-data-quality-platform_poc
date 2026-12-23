from datetime import date
from google import genai
from sqlalchemy import text

from database import engine
from embedding_service import EmbeddingService


# 1. Initialize embedding service
client = genai.Client()

embedding_service = EmbeddingService(
    client=client,
    model="gemini-embedding-2",
    dimensions=768
)

# 2. Define user question
question = "What is the company's employee vacation policy?"

business_date = date(2026, 11, 20)

# 3. Generate question embedding
query_vector = embedding_service.embed(question)

print("Question:", question)
print("Dimensions:", len(query_vector))
print("First five values:", query_vector[:5])

# 4. Prepare similarity search
statement = text("""
    SELECT
        pv.document_version,
        dp.definition_name,
        dc.content,
        dc.embedding <=> CAST(:query_vector AS vector)
            AS cosine_distance,
        1 - (
            dc.embedding <=> CAST(:query_vector AS vector)
        ) AS cosine_similarity
    FROM dq.document_chunks dc
    JOIN dq.document_parents dp
        ON dc.parent_id = dp.parent_id
    JOIN dq.policy_versions pv
        ON dp.policy_version_id = pv.policy_version_id
    WHERE pv.approval_status = 'approved'
        AND pv.effective_from <= :business_date
        AND (
            pv.effective_to IS NULL
            OR pv.effective_to >= :business_date
        )
        AND dc.embedding_model = :embedding_model
        AND pv.policy_id = :policy_id
    ORDER BY cosine_distance ASC, dc.chunk_id
    LIMIT 5
""")

# 5. Execute query
with engine.connect() as connection:

    records = connection.execute(
        statement,
        {
            "query_vector": str(query_vector),
            "business_date": business_date,
            "embedding_model": embedding_service.model,
            "policy_id": "LAUNDRY_RECON_EVAL"
        }
    ).mappings().all()

# 6. Inspect results
for record in records:

    print("\n", "-" * 60)
    print("Definition:", record["definition_name"])
    print("Version:", record["document_version"])
    print("Distance:", record["cosine_distance"])
    print("Similarity:", record["cosine_similarity"])
    print("Content:", record["content"])