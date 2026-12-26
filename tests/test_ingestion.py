from src.ingestion import analyse_upload, sample_tables, validate


def test_sample_imports_end_to_end():
    clean, errors = validate(sample_tables())
    assert errors == []
    report, plan = analyse_upload(clean, 5000, 0.2, 90)
    assert len(report) == 5
    assert plan.empty or plan["cost_paise"].sum() <= 500000


def test_problems_are_reported_not_dropped():
    tables = sample_tables()
    tables["sales"] = tables["sales"].drop(index=5)
    tables["batches"].loc[0, "product_id"] = 99
    errors = " ".join(validate(tables)[1])
    assert "missing" in errors and "unknown product_id" in errors


def test_negative_quantity_and_missing_column():
    tables = sample_tables()
    tables["sales"].loc[0, "units_sold"] = -1
    tables["products"] = tables["products"].drop(columns="pack_size")
    errors = " ".join(validate(tables)[1])
    assert "units_sold" in errors and "pack_size" in errors
