from time import perf_counter

import pandas as pd
from sentence_transformers import CrossEncoder

from scripts.experiments.run_policy_eval import (
    parts,
    questions
)


# --------------------------------------------------
# 1. Load existing Gemini retrieval results
# --------------------------------------------------

df = pd.read_csv(
    ".eval-results/full_gemini_scores.csv"
)

model = CrossEncoder(
    "cross-encoder/ms-marco-MiniLM-L-6-v2",
    device="cpu"
)

TOP_K = 3

evaluation_results = []
reranked_results = []


# --------------------------------------------------
# 2. Calculate reciprocal rank
# --------------------------------------------------

def reciprocal_rank(records):

    for rank, relevant in enumerate(
        records["relevant"], start=1
    ):
        if relevant:
            return 1 / rank

    return 0.0


# --------------------------------------------------
# 3. Warm up the model
# --------------------------------------------------

model.predict(
    [["Test question", "Test document"]],
    show_progress_bar=False
)


# --------------------------------------------------
# 4. Evaluate each question
# --------------------------------------------------

for question_id, group in df.groupby("q"):

    question = questions[question_id - 1]

    print(f"Processing Q{question_id:02d}")

    # Retrieve top three Gemini candidates
    candidates = (
        group.sort_values("score", ascending=False)
        .head(TOP_K)
        .copy()
    )

    candidates["original_rank"] = range(
        1, len(candidates) + 1
    )

    # Prepare question-document pairs
    pairs = []

    for definition_id in candidates["definition"]:

        parent = parts.parents[definition_id]

        pairs.append([
            question,
            parent.page_content
        ])

    # Measure cross-encoder inference time
    start_time = perf_counter()

    scores = model.predict(
        pairs,
        show_progress_bar=False
    )

    latency_ms = (
        perf_counter() - start_time
    ) * 1000

    candidates["rerank_score"] = scores

    # Reorder candidates
    reranked = (
        candidates.sort_values(
            "rerank_score",
            ascending=False
        )
        .copy()
    )

    reranked["new_rank"] = range(
        1, len(reranked) + 1
    )

    reranked_results.append(reranked)

    # Ground truth
    total_relevant = int(group["relevant"].sum())

    answerable = total_relevant > 0

    # Top-ranked records
    original_top = candidates.iloc[0]
    reranked_top = reranked.iloc[0]

    # Calculate reciprocal ranks
    original_rr = reciprocal_rank(candidates)
    reranked_rr = reciprocal_rank(reranked)

    # Determine ranking outcome
    if not answerable:
        outcome = "Unanswerable"

    elif reranked_rr > original_rr:
        outcome = "Improved"

    elif reranked_rr < original_rr:
        outcome = "Degraded"

    else:
        outcome = "Unchanged"

    evaluation_results.append({
        "question_id": question_id,
        "question": question,
        "answerable": answerable,
        "expected_count": total_relevant,
        "original_top": original_top["definition"],
        "reranked_top": reranked_top["definition"],
        "original_hit": int(original_top["relevant"]),
        "reranked_hit": int(reranked_top["relevant"]),
        "original_rr": original_rr,
        "reranked_rr": reranked_rr,
        "outcome": outcome,
        "latency_ms": latency_ms
    })


# --------------------------------------------------
# 5. Prepare final DataFrames
# --------------------------------------------------

results_df = pd.DataFrame(evaluation_results)

details_df = pd.concat(
    reranked_results,
    ignore_index=True
)

answerable_df = results_df[
    results_df["answerable"]
].copy()


# --------------------------------------------------
# 6. Calculate evaluation metrics
# --------------------------------------------------

total_relevant = answerable_df["expected_count"].sum()

metrics_df = pd.DataFrame({
    "metric": [
        "Hit Rate@1",
        "Recall@1 (micro)",
        "MRR@3"
    ],

    "gemini": [
        answerable_df["original_hit"].mean(),
        answerable_df["original_hit"].sum() / total_relevant,
        answerable_df["original_rr"].mean()
    ],

    "cross_encoder": [
        answerable_df["reranked_hit"].mean(),
        answerable_df["reranked_hit"].sum() / total_relevant,
        answerable_df["reranked_rr"].mean()
    ]
})

metrics_df["difference"] = (
    metrics_df["cross_encoder"]
    - metrics_df["gemini"]
)


# --------------------------------------------------
# 7. Display results
# --------------------------------------------------

print("\nQUESTION LEVEL COMPARISON\n")

print(
    results_df[
        [
            "question_id",
            "original_top",
            "reranked_top",
            "original_hit",
            "reranked_hit",
            "outcome"
        ]
    ].to_string(index=False)
)

print("\nMETRICS COMPARISON\n")

print(
    metrics_df.round(4).to_string(index=False)
)

print("\nRANKING OUTCOMES\n")

print(results_df["outcome"].value_counts())

print("\nINFERENCE LATENCY\n")

print(
    "Average latency (ms):",
    round(results_df["latency_ms"].mean(), 2)
)

print(
    "Median latency (ms):",
    round(results_df["latency_ms"].median(), 2)
)

print(
    "P95 latency (ms):",
    round(results_df["latency_ms"].quantile(0.95), 2)
)


# --------------------------------------------------
# 8. Save results
# --------------------------------------------------

results_df.to_csv(
    ".eval-results/cross_encoder_summary.csv",
    index=False
)

details_df.to_csv(
    ".eval-results/cross_encoder_details.csv",
    index=False
)

metrics_df.to_csv(
    ".eval-results/cross_encoder_metrics.csv",
    index=False
)