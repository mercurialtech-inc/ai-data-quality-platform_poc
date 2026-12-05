from fastapi import Depends
from fastapi.testclient import TestClient

from api import app, get_bigquery_service
from bigquery_service import BigQueryService
from bigquery_models import BigQueryExecutionResult


@app.get("/_smoke/bigquery", response_model=BigQueryExecutionResult)
def smoke_test(
    service: BigQueryService = Depends(get_bigquery_service)
):
    sql = """
        SELECT COUNT(*) AS payment_count
        FROM `gen-lang-client-0597630202.laundry_reconciliation_v3.payments`
    """

    return service.execute(sql)


if __name__ == "__main__":

    with TestClient(app) as client:

        response = client.get("/_smoke/bigquery")

        print("HTTP status:", response.status_code)
        print("Request ID:", response.headers.get("X-Request-ID"))
        print("Response:", response.json())

        assert response.status_code == 200

        result = response.json()

        assert result["success"] is True
        assert result["records"] == [{"payment_count": 810}]
        assert result["truncated"] is False

    print("Smoke test passed.")