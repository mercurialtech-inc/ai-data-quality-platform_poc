from datetime import date
from pathlib import Path

import pandas as pd
from google import genai
from sqlalchemy import text
from sklearn.metrics import (
    precision_score,
    recall_score,
    f1_score,
    confusion_matrix
)

from database import engine
from embedding_service import EmbeddingService
from scripts.experiments.retrieval_evaluation_data import (
    evaluation_dataset
)


# --------------------------------------------------
# 1. Configuration
# --------------------------------------------------

BUSINESS_DATE = date(2026, 11, 20)
POLICY_ID = "LAUNDRY_RECON_EVAL"

THRESHOLDS = [
    0.60, 0.65, 0.70, 0.75,
    0.80, 0.85, 0.90
]

RESULTS_FILE = Path("retrieval_results.csv")


# --------------------------------------------------
# 2. Retrieve similarity scores
# --------------------------------------------------

def retrieve_chunks(question, embedding_service):

    query_vector = embedding_service.embed(question)

    statement = text("""
        SELECT DISTINCT ON (dp.parent_id)
            dp.definition_id,
            dp.definition_name,
            dc.chunk_id,
            dc.content,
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

            AND pv.document_version = 'V3'
            AND dp.definition_id IN ('GROSS_REV', 'NET_REV')
        ORDER BY dp.parent_id, cosine_similarity DESC, dc.chunk_id
    """)

    with engine.connect() as connection:

        records = connection.execute(
            statement,
            {
                "query_vector": str(query_vector),
                "business_date": BUSINESS_DATE,
                "embedding_model": embedding_service.model,
                "policy_id": POLICY_ID
            }
        ).mappings().all()

    return sorted(records, key=lambda row: row["cosine_similarity"], reverse=True)


# --------------------------------------------------
# 3. Collect evaluation results
# --------------------------------------------------

def collect_results(embedding_service):

    results = []

    for question in evaluation_dataset:

        print("Processing:", question["question_id"])

        records = retrieve_chunks(
            question["question"],
            embedding_service
        )

        # Check the expected evaluation corpus
        definition_ids = [
            record["definition_id"] for record in records
        ]

        if sorted(definition_ids) != ["GROSS_REV", "NET_REV"]:
            raise ValueError(
                f"Unexpected evaluation corpus: {definition_ids}"
            )

        for record in records:

            results.append({
                "question_id": question["question_id"],
                "question": question["question"],
                "category": question["category"],
                "definition_id": record["definition_id"],
                "similarity": record["cosine_similarity"],
                "expected_relevant": (
                    record["definition_id"]
                    in question["expected_definitions"]
                )
            })

    return pd.DataFrame(results)


# --------------------------------------------------
# 4. Evaluate different thresholds
# --------------------------------------------------

def evaluate_thresholds(df):

    metrics = []

    y_true = df["expected_relevant"]

    for threshold in THRESHOLDS:

        y_pred = df["similarity"] >= threshold

        tn, fp, fn, tp = confusion_matrix(
            y_true,
            y_pred,
            labels=[False, True]
        ).ravel()

        metrics.append({
            "threshold": threshold,
            "TP": tp,
            "FP": fp,
            "TN": tn,
            "FN": fn,
            "precision": precision_score(
                y_true, y_pred, zero_division=0
            ),
            "recall": recall_score(
                y_true, y_pred, zero_division=0
            ),
            "f1_score": f1_score(
                y_true, y_pred, zero_division=0
            )
        })

    return pd.DataFrame(metrics)


# --------------------------------------------------
# 5. Execute experiment
# --------------------------------------------------

if __name__ == "__main__":

    if RESULTS_FILE.exists():

        print("Using previously generated results")

        df = pd.read_csv(RESULTS_FILE)

    else:

        client = genai.Client()

        embedding_service = EmbeddingService(
            client=client,
            model="gemini-embedding-2",
            dimensions=768
        )

        df = collect_results(embedding_service)

        df.to_csv(RESULTS_FILE, index=False)

    print("\nRETRIEVAL RESULTS\n")

    print(
        df[
            [
                "question_id",
                "category",
                "definition_id",
                "similarity",
                "expected_relevant"
            ]
        ].to_string(index=False)
    )

    metrics_df = evaluate_thresholds(df)

    print("\nTHRESHOLD EVALUATION\n")

    print(
        metrics_df.round(4).to_string(index=False)
    )