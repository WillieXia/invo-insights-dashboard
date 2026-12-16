from scripts.gen_ts_types import TARGET, render


def test_generated_frontend_types_are_up_to_date():
    assert TARGET.read_text(encoding="utf-8") == render(), "run: python backend/scripts/gen_ts_types.py"


def test_every_api_route_declares_a_response_model(client):
    paths = client.get("/openapi.json").json()["paths"]
    for path, methods in paths.items():
        schema = methods["get"]["responses"]["200"]["content"]["application/json"]["schema"]
        assert schema, path
        assert schema != {}, path
