import pandas as pd

from sentence_transformers import CrossEncoder
from scripts.experiments.run_policy_eval import (
    parts,
    questions
)


# 1. Load existing Gemini retrieval results
df = pd.read_csv(
    ".eval-results/full_gemini_scores.csv"
)

# 2. Select evaluation question
question_id = 7
question = questions[question_id - 1]

# 3. Retrieve top three existing candidates
candidates = (
    df[df["q"] == question_id]
    .sort_values("score", ascending=False)
    .head(3)
    .copy()
)

print("\nQuestion:", question)

print("\nBefore reranking:")
print(candidates.to_string(index=False))


# 4. Prepare question-document pairs
pairs = []

for definition_id in candidates["definition"]:

    parent = parts.parents[definition_id]

    pairs.append([
        question,
        parent.page_content
    ])


# 5. Inspect the first input pair
print("\nFirst question-document pair:")
print(pairs[0])


# 6. Load cross-encoder model
model = CrossEncoder(
    "cross-encoder/ms-marco-MiniLM-L-6-v2",
    device="cpu"
)


# 7. Generate relevance scores
scores = model.predict(pairs)

print("\nCross-encoder scores:")
print(scores)


# 8. Attach scores to DataFrame
candidates["rerank_score"] = scores


# 9. Rerank candidates
reranked = candidates.sort_values(
    "rerank_score",
    ascending=False
)

print("\nAfter reranking:")
print(reranked.to_string(index=False))