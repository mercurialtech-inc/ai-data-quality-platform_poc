evaluation_dataset = [
    {
        "question_id": "Q01",
        "question": "How is Gross Revenue calculated?",
        "expected_definitions": ["GROSS_REV"],
        "category": "direct"
    },
    {
        "question_id": "Q02",
        "question": "Should pending refunds reduce Net Revenue?",
        "expected_definitions": ["NET_REV"],
        "category": "direct"
    },
    {
        "question_id": "Q03",
        "question": "Are failed payments included in revenue?",
        "expected_definitions": ["GROSS_REV"],
        "category": "direct"
    },
    {
        "question_id": "Q04",
        "question": "How are processed refunds accounted for?",
        "expected_definitions": ["NET_REV"],
        "category": "direct"
    },
    {
        "question_id": "Q05",
        "question": "What is the difference between Gross and Net Revenue?",
        "expected_definitions": ["GROSS_REV", "NET_REV"],
        "category": "multi_definition"
    },
    {
        "question_id": "Q06",
        "question": "Do unsuccessful transactions contribute to earnings?",
        "expected_definitions": ["GROSS_REV"],
        "category": "paraphrase"
    },
    {
        "question_id": "Q07",
        "question": "What is the employee vacation policy?",
        "expected_definitions": [],
        "category": "unrelated"
    },
    {
        "question_id": "Q08",
        "question": "What is the corporate tax rate?",
        "expected_definitions": [],
        "category": "unrelated"
    },
    {
        "question_id": "Q09",
        "question": "What is the maximum refund amount allowed?",
        "expected_definitions": [],
        "category": "hard_negative"
    },
    {
        "question_id": "Q10",
        "question": "How many days does a refund take to process?",
        "expected_definitions": [],
        "category": "hard_negative"
    }
]