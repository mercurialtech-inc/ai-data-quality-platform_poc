ALLOWED_FUNCTIONS = {
    # Aggregations
    "SUM", "COUNT", "AVG", "MIN", "MAX",

    # Mathematical
    "ABS", "ROUND", "CEIL", "FLOOR", "SQRT",

    # Conditional
    "COALESCE", "NULLIF", "IF", "CASE",

    # Date and time
    "DATE", "DATE_ADD", "DATE_SUB", "DATE_DIFF",
    "DATE_TRUNC", "CURRENT_DATE", "EXTRACT",

    # Window functions
    "ROW_NUMBER", "RANK", "DENSE_RANK",
    "LAG", "LEAD",

    # String manipulation
    "LOWER", "UPPER", "TRIM", "CONCAT",
    "LENGTH", "SUBSTRING", "REPLACE",

    # Type conversion
    "CAST", "TRY_CAST"
}


ALLOWED_TABLES = {
    "gen-lang-client-0597630202.laundry_reconciliation_v3.payments",
    "gen-lang-client-0597630202.laundry_reconciliation_v3.refunds",
    "gen-lang-client-0597630202.laundry_reconciliation_v3.reported_revenue",
    "gen-lang-client-0597630202.laundry_reconciliation_v3.payouts",
    "gen-lang-client-0597630202.laundry_reconciliation_v3.payout_components",
    "gen-lang-client-0597630202.laundry_reconciliation_v3.bank_entries"
}