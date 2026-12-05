from concurrent.futures import TimeoutError
from google.cloud import bigquery


client = bigquery.Client(
    project="gen-lang-client-0597630202",
    location="US"
)

job_config = bigquery.QueryJobConfig(
    maximum_bytes_billed=100_000_000,
    use_query_cache=False
)

sql = """
SELECT *
FROM `gen-lang-client-0597630202.laundry_reconciliation_v3.payments`
"""

query_job = client.query(sql, job_config=job_config)

rows = query_job.result(
    timeout=10,
    max_results=100
)

total_rows = rows.total_rows

records = [dict(row) for row in rows]

returned_rows = len(records)

print("Total rows:", total_rows)
print("Returned rows:", returned_rows)
print("Truncated:", total_rows > returned_rows)