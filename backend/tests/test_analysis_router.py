from fastapi.testclient import TestClient

from backend.main import app

client = TestClient(app)

def test_export_pdf():
    # Make a POST request to /api/v1/abagent/export-pdf
    response = client.post(
        "/api/v1/abagent/export-pdf",
        json={"markdown": "# Test Report\n\nThis is a test report.\n\n| A | B |\n|---|---|\n| 1 | 2 |"}
    )
    
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"] == "attachment; filename=report.pdf"
    
    # Check that it returns PDF bytes (PDF magic number)
    assert response.content.startswith(b"%PDF-")
