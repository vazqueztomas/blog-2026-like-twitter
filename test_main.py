from datetime import datetime

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def auth_client(client):
    # Register and login a user
    client.post("/register", data={"username": "testuser", "password": "password"})
    client.post("/login", data={"username": "testuser", "password": "password"})
    return client


def test_read_root_empty(client: TestClient) -> None:
    """Test that the landing page loads successfully with no posts."""
    response = client.get("/")
    assert response.status_code == 200
    assert "Global Feed" in response.text


def test_new_post_page_loads(auth_client: TestClient) -> None:
    """Test that the admin page loads with auth."""
    response = auth_client.get("/new-post")
    assert response.status_code == 200
    assert "Create New Post" in response.text


def test_new_post_page_unauthorized(client: TestClient) -> None:
    """Test that the admin page requires auth."""
    response = client.get("/new-post", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


def test_create_post(auth_client: TestClient) -> None:
    """Test creating a post via the form."""
    payload = {"title": "Test Title", "content": "Test Content", "tags": "python, test"}
    # Post data
    response = auth_client.post("/posts", data=payload, follow_redirects=False)

    # Check for redirect to home
    assert response.status_code == 303
    assert response.headers["location"] == "/"

    # Check if data persists in the landing page
    response_home = auth_client.get("/")
    assert "Test Title" in response_home.text
    assert "Test Content" in response_home.text
    assert "#python" in response_home.text


def test_create_post_too_long(auth_client: TestClient) -> None:
    """Test that posts exceeding 500 characters are rejected."""
    long_content = "a" * 501
    payload = {"title": "Long Post", "content": long_content}
    response = auth_client.post("/posts", data=payload)
    assert response.status_code == 400


def test_create_post_rich_text(auth_client: TestClient) -> None:
    """Test creating a post with HTML content (bold, images)."""
    html_content = '<p><strong>Bold Text</strong> and <img src="data:image/png;base64,..." alt="img"></p>'
    payload = {"title": "Rich Text Post", "content": html_content}

    auth_client.post("/posts", data=payload, follow_redirects=False)

    response_home = auth_client.get("/")
    # Ensure the HTML tags are preserved and not escaped (e.g. &lt;strong&gt;)
    assert "<strong>Bold Text</strong>" in response_home.text
    assert '<img src="data:image/png;base64,..."' in response_home.text


def test_create_post_sanitization(auth_client: TestClient) -> None:
    """Test that malicious scripts are stripped from posts."""
    malicious_content = 'Hello <script>alert("xss")</script> World'
    payload = {"title": "Hacker Post", "content": malicious_content}

    auth_client.post("/posts", data=payload, follow_redirects=False)

    response_home = auth_client.get("/")
    # The script tag should be removed or escaped
    assert "alert" not in response_home.text or "&lt;script&gt;" in response_home.text
    assert "<script>" not in response_home.text
    assert "Hello" in response_home.text


def test_filter_posts(auth_client: TestClient) -> None:
    """Test filtering posts by title and tag."""
    # Create two posts
    auth_client.post(
        "/posts",
        data={"title": "Python Guide", "content": "...", "tags": "coding"},
    )
    auth_client.post(
        "/posts",
        data={"title": "Travel Blog", "content": "...", "tags": "travel"},
    )

    # Filter by title
    response = auth_client.get("/?q=Python")
    assert "Python Guide" in response.text
    assert "Travel Blog" not in response.text

    # Filter by tag
    response = auth_client.get("/?tag=travel")
    assert "Travel Blog" in response.text
    assert "Python Guide" not in response.text

    # Filter by date (today)
    today = datetime.now().strftime("%Y-%m-%d")
    response = auth_client.get(f"/?date={today}")
    assert "Python Guide" in response.text
    assert "Travel Blog" in response.text


def test_search_users(client: TestClient) -> None:
    """Test searching for users."""
    # Register users
    client.post("/register", data={"username": "tom", "password": "password"})
    client.post("/register", data={"username": "tomas", "password": "password"})
    client.post("/register", data={"username": "jerry", "password": "password"})

    # Search for 'tom'
    response = client.get("/search-users?q=tom")
    assert response.status_code == 200
    assert "tom" in response.text
    assert "tomas" in response.text
    assert "jerry" not in response.text


def test_api_search_users(client: TestClient) -> None:
    """Test the JSON API for user search."""
    client.post("/register", data={"username": "tom", "password": "password"})

    response = client.get("/api/search-users?q=tom")
    assert response.status_code == 200
    data = response.json()
    assert len(data) > 0
    assert data[0]["username"] == "tom"


def test_followers_page(client: TestClient) -> None:
    """Test that followers page loads."""
    # Register two users
    client.post("/register", data={"username": "user1", "password": "password"})
    client.post("/register", data={"username": "user2", "password": "password"})

    # user2 follows user1
    # We need to login as user2 first? Or just hit the endpoint if we had a fixture.
    # For simplicity, just check the page loads for user1
    response = client.get("/u/user1/followers")
    assert response.status_code == 200
    assert "People following @user1" in response.text


def test_health_check(client: TestClient) -> None:
    """Test the health check endpoint."""
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
