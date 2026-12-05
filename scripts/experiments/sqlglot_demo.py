from sqlglot import parse_one, exp

sql = """
SELECT
    SUM(amount) as amt,
    COUNT(*) as cnt,
    COALESCE(amount, 0) as non_zero_amt,
    custom_function(amount) as custom_
FROM project.dataset.payments
"""

tree = parse_one(sql, read="bigquery")

for function in tree.find_all(exp.Func):
    print("Type:", type(function).__name__)
    print("Name:", function.sql_name())
    print("Expression:", function)
    print("Actual name:", function.name)
    print("----------------")