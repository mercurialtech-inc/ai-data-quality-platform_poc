from fastapi import FastAPI, HTTPException, Request, Depends
from schemas import RuleConfig, RulePreviewRequest,HealthResponse, RulePreviewResponse
from service import run_checks
from rules import DataQualityRule
from recommendation_models import RecommendationResponse, RecommendationRequest
from recommendation_service import generate_validated_recommendations
from request_context import request_id_var
import uuid
from logging_config import configure_logging
from database import engine
from business_definition_repository import PostgreSQLBusinessDefinitionRepository
from business_definition_service import BusinessDefinitionService
from business_definition_models import BusinessDefinition
import os
from contextlib import asynccontextmanager
from google.cloud import bigquery

from bigquery_service import BigQueryService
from bigquery_config import BigQueryExecutionConfig
from sql_validator import SQLValidator
from sql_validation_config import ALLOWED_TABLES, ALLOWED_FUNCTIONS

@asynccontextmanager
async def lifespan(app: FastAPI):

    app.state.bigquery_service = None

    project_id = os.getenv("BIGQUERY_PROJECT_ID")

    if not project_id:
        yield
        return

    client = bigquery.Client(project=project_id)

    try:
        validator = SQLValidator(
            ALLOWED_TABLES,
            ALLOWED_FUNCTIONS
        )

        config = BigQueryExecutionConfig()

        service = BigQueryService(
            client=client,
            validator=validator,
            config=config
        )

        app.state.bigquery_service = service

        yield

    finally:
        app.state.bigquery_service = None
        client.close()


app = FastAPI(lifespan=lifespan)

configure_logging()

@app.middleware("http")
async def define_context(request: Request, call_next):

    u_id = str(uuid.uuid4())
    request_id = request_id_var.set(u_id)

    try:
        response = await call_next(request)
        response.headers["X-Request-ID"] = u_id
    finally:

        request_id_var.reset(request_id)

    return response

@app.get("/health", response_model=HealthResponse)
def get_health():
    return {
    "status": "ok",
    "service": "data-quality-api"
}

@app.post("/rules/validate")
def validate_rule(rule: RuleConfig):
    return {
    "status": "valid",
    "field_name": rule.field_name,
    "rule_type": rule.rule_type
    }

@app.post("/rules/preview", response_model=RulePreviewResponse)
def rules_preview(preview_rule: RulePreviewRequest):

    rules = []
    for rule in preview_rule.rules:
        dq_rule = DataQualityRule(rule.field_name, rule.rule_type)
        rules.append(dq_rule)

    transactions = preview_rule.transactions

    if len(transactions) == 0:
        raise HTTPException(
            status_code=400,
            detail="Transactions can't be empty"
        )

    return run_checks(transactions, rules)

@app.post("/rules/recommend", response_model=RecommendationResponse)
def recommend_rules_endpoint(request: RecommendationRequest):
    try:
        return generate_validated_recommendations(request.kpi_id, request.business_context)
    except KeyError:
        raise HTTPException(
            status_code=404,
            detail=f"Key id {request.kpi_id} not found"
        )

def get_bigquery_service(request: Request) -> BigQueryService:

    service = getattr(
        request.app.state,
        "bigquery_service",
        None
    )

    if service is None:
        raise HTTPException(
            status_code=503,
            detail="BigQuery service is unavailable."
        )

    return service


def get_business_definition_service() -> BusinessDefinitionService:
    # Create a PostgreSQL repository using engine
    repo = PostgreSQLBusinessDefinitionRepository(engine)

    # Create a BusinessDefinitionService using that repository
    service = BusinessDefinitionService(repo)

    # Return the service
    return service

@app.get("/definitions/{definition_id}", response_model=BusinessDefinition)
def get_definition(
    definition_id: str,
    service: BusinessDefinitionService = Depends(get_business_definition_service)
):
    try:
        return service.require_approved(definition_id)

    except LookupError:
        raise HTTPException(
            status_code=404,
            detail=f"No approved definition found for {definition_id}"
        )