"""Full policy evaluation. Run with --load, --evaluate, or both."""
from datetime import date
from pathlib import Path
import sys
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import precision_recall_fscore_support
from langchain_core.documents import Document
from document_chunker import DocumentChunker

output = Path(".eval-results")
output.mkdir(exist_ok=True)
root = Path(__file__).resolve().parent
ids = {"Scope":"SCOPE", "Gross Revenue":"GROSS_REV", "Net Revenue":"NET_REV",
       "Expected settlement":"SETTLEMENT", "Bank amount":"BANK",
       "Settlement deadline":"DEADLINE", "Amount status":"AMOUNT",
       "Timeliness status":"TIMING", "Catalog":"CATALOG", "Evidence":"EVIDENCE"}
doc = Document(page_content=(root/"full_policy_eval.md").read_text(), metadata={
    "policy_id":"LAUNDRY_RECON_EVAL", "document_version":"V3",
    "document_name":"Laundry V3 evaluation", "source_file":"full_policy_eval.md",
    "document_type":"business_policy", "evaluation_snapshot":"2026-11-20"})
chunker = DocumentChunker(ids, chunk_size=80, chunk_overlap=0)
parts = chunker.chunk(doc)
assert set(parts.parents) == set(ids.values())
cases = pd.read_csv(root/"full_policy_questions.csv", keep_default_na=False)
questions = cases.question.tolist()
gold = [set(s.split("|")) if s else set() for s in cases.expected]
assert all(g <= set(parts.parents) for g in gold)
print(len(parts.parents), "parents,", len(parts.children), "chunks,", len(cases), "questions")

def report(label, scores, definition_ids):
    rows = []
    for i, values in enumerate(scores):
        for name, value in zip(definition_ids, values, strict=True):
            rows.append((i+1, name, float(value), name in gold[i]))
    df = pd.DataFrame(rows, columns=["q","definition","score","relevant"])
    df = df.groupby(["q","definition","relevant"], as_index=False).score.max()
    assert len(df) == len(cases)*len(ids)
    df = df.sort_values(["q","score","definition"], ascending=[True,False,True])
    df.to_csv(output/f"full_{label}_scores.csv", index=False)
    print(label, len(df), "pairs")
    for k in (1,3):
        top = df.groupby("q").head(k)
        print("k", k, "questions with a hit", top[top.relevant].q.nunique(),
              "/", sum(map(bool,gold)), "relevant sections", top.relevant.sum(),
              "/", df.relevant.sum())
    print(df.groupby("q").head(1).to_string(index=False))
    print("threshold precision recall F1 unanswered questions with false hits")
    for t in ([.70] if label=="gemini" else []):
        pred = df.score >= t
        p,r,f,_ = precision_recall_fscore_support(df.relevant,pred,average="binary",zero_division=0)
        bad = sum(not g and (pred & (df.q==i)).any() for i,g in enumerate(gold,1))
        print(t, round(p,3), round(r,3), round(f,3), int(bad))

def run():
    import json
    from hashlib import sha256
    from google import genai
    from sqlalchemy import text
    from database import engine
    from document_ingestion_service import DocumentIngestionService
    from embedding_service import EmbeddingService
    from document_repository import PostgreSQLDocumentRepository
    from policy_ingestion_service import PolicyIngestionService

    if engine.url.database != "ai_dq_test":
        raise RuntimeError("Use ai_dq_test only")
    with engine.connect() as conn:
        if conn.scalar(text("select current_database()")) != "ai_dq_test":
            raise RuntimeError("Wrong database")
    repo = PostgreSQLDocumentRepository(engine)
    model = "gemini-embedding-2"
    pid = doc.metadata["policy_id"]
    version = doc.metadata["document_version"]
    day = date(2026,11,20)
    with genai.Client() as client:
        svc = EmbeddingService(client=client, model=model, dimensions=768)
        if "--load" in sys.argv:
            service = PolicyIngestionService(DocumentIngestionService(chunker,svc),repo)
            print("Stored or reused", service.ingest(doc))
        saved = repo.get_policy_version(pid,version)
        if saved is None or saved.content_hash != sha256(doc.page_content.encode()).hexdigest():
            raise RuntimeError("Missing or mismatched evaluation document")
        uid = saved.policy_version_id
        def verify():
            with engine.connect() as conn:
                rows = conn.execute(text("""
                    SELECT pv.approval_status, p.definition_id, c.chunk_id,
                           c.embedding_input_hash,c.embedding_model,vector_dims(c.embedding)
                    FROM dq.policy_versions pv
                    JOIN dq.document_parents p USING(policy_version_id)
                    JOIN dq.document_chunks c USING(parent_id)
                    WHERE pv.policy_version_id=:uid
                """),dict(uid=uid)).all()
            expected = {(c.metadata["definition_id"],c.metadata["chunk_id"],
                         c.metadata["embedding_input_hash"], model,768) for c in parts.children}
            actual = {(p,str(cid),h,m,d) for _,p,cid,h,m,d in rows}
            if expected != actual:
                raise RuntimeError("Stored chunk IDs, hashes, model or dimensions differ")
            print(pid,version,rows[0][0],len({r[1] for r in rows}),"parents",len(rows),"chunks")
            return rows[0][0]
        status = verify()
        if status == "draft" and "--approve-fixture" in sys.argv:
            repo.approve_policy(uid,date(2026,1,1))
            status = verify()
        if "--evaluate" not in sys.argv:
            return
        if status != "approved":
            raise RuntimeError("Evaluation requires an approved fixture")
        scores = []
        for i,q in enumerate(questions,1):
            key = sha256((model+"|768|"+q).encode()).hexdigest()
            cache = output/(key+".json")
            if not cache.exists():
                cache.write_text(json.dumps(svc.embed(q)))
            with engine.connect() as conn:
                found = dict(conn.execute(text("""
                    SELECT p.definition_id, max(1 - (c.embedding <=> CAST(:v AS vector)))
                    FROM dq.document_chunks c JOIN dq.document_parents p USING(parent_id)
                    JOIN dq.policy_versions pv USING(policy_version_id)
                    WHERE pv.policy_version_id=:uid AND pv.approval_status='approved'
                      AND pv.effective_from <= :day AND (pv.effective_to IS NULL OR pv.effective_to >= :day)
                      AND c.embedding_model=:model
                    GROUP BY p.definition_id
                """),dict(uid=uid,day=day,model=model,v=cache.read_text())).all())
            if set(found) != set(ids.values()):
                raise RuntimeError("Unexpected eligible sections")
            scores.append([found[name] for name in ids.values()])
            print("Scored",i,"of",len(questions))
        report("gemini",scores,ids.values())

if __name__ == "__main__":
    if "--load" in sys.argv or "--evaluate" in sys.argv:
        run()
    else:
        texts = [c.page_content for c in parts.children]
        tf = TfidfVectorizer(stop_words="english").fit(texts)
        report("tfidf",(tf.transform(questions) @ tf.transform(texts).T).toarray(),
               [c.metadata["definition_id"] for c in parts.children])
