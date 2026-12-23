from datetime import date
from uuid import uuid4

import pytest
from sqlalchemy import insert

from database import engine
from document_database_models import (
    DocumentChunkORM as Chunk,
    DocumentParentORM as Parent,
    PolicyVersionORM as Policy,
)
from retrieval_models import RetrievedParent
from retrieval_repository import (
    PostgreSQLRetrievalRepository as Repository,
)


DAY = date(2026, 6, 15)


# --------------------------------------------------
# 1. Deterministic vectors
# --------------------------------------------------

def vector(x, y):
    return [x, y] + [0.0] * 766


QUERY = vector(1, 0)


# --------------------------------------------------
# 2. Database fixtures
# --------------------------------------------------

@pytest.fixture
def db():

    if engine.url.database != "ai_dq_test":
        pytest.skip("Requires ai_dq_test")

    with engine.connect() as connection:

        transaction = connection.begin()

        try:
            yield connection
        finally:
            transaction.rollback()


@pytest.fixture
def model():
    return f"test-{uuid4()}"


# --------------------------------------------------
# 3. Test data creation
# --------------------------------------------------

@pytest.fixture
def seed(db, model):

    def add_policy(
        parents,
        *,
        status="approved",
        start=DAY,
        end=None,
    ):

        version_id = uuid4()

        db.execute(
            insert(Policy).values(
                policy_version_id=version_id,
                policy_id=f"TEST_{version_id}",
                document_version="V1",
                document_name="Test policy",
                document_type="business_policy",
                source_file="test.md",
                content_hash="test",
                approval_status=status,
                effective_from=start,
                effective_to=end,
            )
        )

        chunks = {}

        for name, vectors in parents.items():

            parent_id = uuid4()

            db.execute(
                insert(Parent).values(
                    parent_id=parent_id,
                    policy_version_id=version_id,
                    logical_definition_id=uuid4(),
                    definition_id=name,
                    definition_name=name,
                    content=f"Full definition of {name}",
                    content_hash="test",
                )
            )

            chunks[name] = []

            for index, embedding in enumerate(vectors, start=1):

                chunk_id = uuid4()

                chunks[name].append(chunk_id)

                db.execute(
                    insert(Chunk).values(
                        chunk_id=chunk_id,
                        parent_id=parent_id,
                        chunk_index=index,
                        content=f"Fragment {index}",
                        embedding=embedding,
                        embedding_model=model,
                        embedding_input_hash="test",
                        estimated_tokens=2,
                    )
                )

        return chunks

    return add_policy


# --------------------------------------------------
# 4. Parent ranking and retrieval
# --------------------------------------------------

def test_best_child_per_parent_before_limit(db, model, seed):

    ids = seed({
        "C": [vector(0, 1)],
        "B": [vector(4, 3)],
        "A": [
            vector(12, 5),
            QUERY,
            vector(15, 8),
        ],
        "D": [vector(-1, 0)],
    })

    results = Repository(
        db,
        model,
        top_k=3,
    ).retrieve(QUERY, DAY)

    assert [r.definition_id for r in results] == [
        "A", "B", "C"
    ]

    assert [
        r.similarity_score for r in results
    ] == pytest.approx([1, 0.8, 0])

    assert results[0].matched_chunk_id == ids["A"][1]

    assert results[0].parent_content == "Full definition of A"

    assert isinstance(results[0], RetrievedParent)

    assert results[0].source_file == "test.md"


# --------------------------------------------------
# 5. Approval status
# --------------------------------------------------

@pytest.mark.parametrize(
    "status",
    ["draft", "rejected"]
)
def test_unapproved(db, model, seed, status):

    seed(
        {"A": [QUERY]},
        status=status,
    )

    results = Repository(db, model).retrieve(QUERY, DAY)

    assert results == []


# --------------------------------------------------
# 6. Effective date validation
# --------------------------------------------------

@pytest.mark.parametrize(
    "day, expected",
    [
        (9, 0),
        (10, 1),
        (15, 1),
        (20, 1),
        (21, 0),
    ],
)
def test_effective_dates(db, model, seed, day, expected):

    seed(
        {"A": [QUERY]},
        start=date(2026, 6, 10),
        end=date(2026, 6, 20),
    )

    results = Repository(db, model).retrieve(
        QUERY,
        date(2026, 6, day),
    )

    assert len(results) == expected


# --------------------------------------------------
# 7. Embedding model compatibility
# --------------------------------------------------

def test_model_filter(db, model, seed):

    seed({"A": [QUERY]})

    results = Repository(
        db,
        model + "-other",
    ).retrieve(QUERY, DAY)

    assert results == []


# --------------------------------------------------
# 8. Deterministic tie-breaking and top_k
# --------------------------------------------------

def test_ties_and_custom_limit(db, model, seed):

    ids = seed({
        "A": [QUERY, QUERY],
        "B": [QUERY],
    })

    results = Repository(db, model).retrieve(QUERY, DAY)

    assert len(results) == 2

    assert results[0].parent_id < results[1].parent_id

    for row in results:

        assert row.matched_chunk_id == min(
            ids[row.definition_id]
        )

    limited_results = Repository(
        db,
        model,
        top_k=1,
    ).retrieve(QUERY, DAY)

    assert limited_results == results[:1]


# --------------------------------------------------
# 9. Invalid query embeddings
# --------------------------------------------------

@pytest.mark.parametrize(
    "embedding",
    [
        [1.0] * 767,
        [1.0] * 769,
        vector(0, 0),
        vector(float("nan"), 1),
        vector(float("inf"), 1),
    ],
)
def test_invalid_embedding(embedding):

    with pytest.raises(ValueError):

        Repository(engine, "test").retrieve(
            embedding,
            DAY,
        )


# --------------------------------------------------
# 10. Invalid repository configuration
# --------------------------------------------------

@pytest.mark.parametrize(
    "name, k",
    [
        (" ", 3),
        ("test", 0),
        ("test", -1),
    ],
)
def test_invalid_configuration(name, k):

    with pytest.raises(ValueError):

        Repository(
            engine,
            name,
            top_k=k,
        )