import base64
import os
from datetime import datetime
from typing import Optional

import bleach
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from passlib.context import CryptContext
from sqlalchemy import func, inspect, text
from sqlmodel import Session, SQLModel, col, select

from database import engine, get_session
from models import Follow, Post, User

app = FastAPI()

# Setup templates
# We use os.path to ensure it works both locally and in Vercel environments
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
templates = Jinja2Templates(directory=BASE_DIR)

# Auth Setup
pwd_context = CryptContext(schemes=["argon2"], deprecated="auto")


def create_db_and_tables():
    SQLModel.metadata.create_all(engine)


# Run DB creation on startup
@app.on_event("startup")
def on_startup():
    create_db_and_tables()
    # Automatic migration for profile_picture
    inspector = inspect(engine)
    if inspector.has_table("user"):
        columns = [c["name"] for c in inspector.get_columns("user")]
        if "profile_picture" not in columns:
            with Session(engine) as session:
                session.exec(
                    text("ALTER TABLE user ADD COLUMN profile_picture VARCHAR")
                )
                session.commit()


def get_current_user(
    request: Request, session: Session = Depends(get_session)
) -> Optional[User]:
    user_id = request.cookies.get("user_id")
    if not user_id:
        return None
    return session.get(User, int(user_id))


# --- Routes ---


@app.get("/", response_class=HTMLResponse)
async def read_root(
    request: Request,
    q: Optional[str] = None,
    tag: Optional[str] = None,
    session: Session = Depends(get_session),
    current_user: Optional[User] = Depends(get_current_user),
) -> HTMLResponse:
    """
    Landing page:
    - If logged in: Displays own posts + followed users' posts.
    - If guest: Displays all posts.
    """
    query = select(Post).order_by(Post.date.desc())

    # Filter logic
    if q:
        query = query.where(col(Post.title).ilike(f"%{q}%"))
    if tag:
        query = query.where(col(Post.tags).ilike(f"%{tag}%"))

    # Feed logic
    if current_user and not (q or tag):
        # Get IDs of users I follow
        statement = select(Follow.followed_id).where(
            Follow.follower_id == current_user.id
        )
        followed_ids = session.exec(statement).all()
        # Include my own ID
        allowed_ids = list(followed_ids) + [current_user.id]
        query = query.where(col(Post.author_id).in_(allowed_ids))

    posts = session.exec(query).all()

    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={"request": request, "posts": posts, "user": current_user},
    )


@app.get("/register", response_class=HTMLResponse)
def register_page(request: Request):
    return templates.TemplateResponse(request=request, name="register.html")


@app.post("/register")
def register(
    username: str = Form(...),
    password: str = Form(...),
    session: Session = Depends(get_session),
):
    # Check existing
    existing = session.exec(select(User).where(User.username == username)).first()
    if existing:
        raise HTTPException(status_code=400, detail="Username already taken")

    hashed_pw = pwd_context.hash(password)
    user = User(username=username, password_hash=hashed_pw)
    session.add(user)
    session.commit()
    return RedirectResponse(url="/login", status_code=303)


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return templates.TemplateResponse(request=request, name="login.html")


@app.post("/login")
def login(
    username: str = Form(...),
    password: str = Form(...),
    session: Session = Depends(get_session),
):
    user = session.exec(select(User).where(User.username == username)).first()
    if not user or not pwd_context.verify(password, user.password_hash):
        return templates.TemplateResponse(
            request=Request(scope={"type": "http"}),  # Dummy request for template
            name="login.html",
            context={"request": {}, "error": "Invalid credentials"},
        )

    response = RedirectResponse(url="/", status_code=303)
    # Set a simple cookie for session (In production, use signed cookies or JWT)
    response.set_cookie(key="user_id", value=str(user.id))
    return response


@app.get("/logout")
def logout():
    response = RedirectResponse(url="/", status_code=303)
    response.delete_cookie("user_id")
    return response


@app.get("/new-post", response_class=HTMLResponse)
async def new_post_page(
    request: Request, user: Optional[User] = Depends(get_current_user)
) -> HTMLResponse:
    if not user:
        return RedirectResponse(url="/login", status_code=303)
    return templates.TemplateResponse(
        request=request, name="admin.html", context={"user": user}
    )


@app.post("/posts")
async def create_post(
    title: str = Form(...),
    content: str = Form(...),
    tags: str = Form(""),
    user: Optional[User] = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> RedirectResponse:
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")

    # Check length of text content (stripping HTML)
    text_content = bleach.clean(content, tags=[], strip=True).strip()
    if len(text_content) > 500:
        raise HTTPException(
            status_code=400, detail="Post content exceeds 500 characters."
        )

    # Define allowed tags and attributes for the rich text editor
    allowed_tags = [
        "b",
        "i",
        "u",
        "em",
        "strong",
        "a",
        "p",
        "h1",
        "h2",
        "h3",
        "br",
        "img",
        "ul",
        "ol",
        "li",
        "span",
        "div",
        "blockquote",
        "pre",
    ]
    allowed_attrs = {
        "*": ["class", "style"],
        "a": ["href", "rel", "target"],
        "img": ["src", "alt", "width", "height", "style"],
    }
    allowed_protocols = ["http", "https", "mailto", "data"]

    clean_content = bleach.clean(
        content,
        tags=allowed_tags,
        attributes=allowed_attrs,
        protocols=allowed_protocols,
    )

    new_post = Post(
        title=title,
        content=clean_content,
        date=datetime.now(),
        tags=tags,
        author_id=user.id,
    )
    session.add(new_post)
    session.commit()

    return RedirectResponse(url="/", status_code=303)


@app.post("/profile/picture")
async def update_profile_picture(
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    if not current_user:
        return RedirectResponse(url="/login", status_code=303)

    contents = await file.read()
    # Simple validation: 2MB limit
    if len(contents) > 1024 * 1024 * 2:
        raise HTTPException(status_code=400, detail="Image too large")

    # Convert to base64
    encoded = base64.b64encode(contents).decode("utf-8")
    mime_type = file.content_type or "image/png"
    data_url = f"data:{mime_type};base64,{encoded}"

    current_user.profile_picture = data_url
    session.add(current_user)
    session.commit()

    return RedirectResponse(url=f"/u/{current_user.username}", status_code=303)


@app.get("/u/{username}", response_class=HTMLResponse)
def user_profile(
    request: Request,
    username: str,
    session: Session = Depends(get_session),
    current_user: Optional[User] = Depends(get_current_user),
):
    profile_user = session.exec(select(User).where(User.username == username)).first()
    if not profile_user:
        raise HTTPException(status_code=404, detail="User not found")

    posts = session.exec(
        select(Post).where(Post.author_id == profile_user.id).order_by(Post.date.desc())
    ).all()

    is_following = False
    if current_user:
        follow_check = session.exec(
            select(Follow).where(
                Follow.follower_id == current_user.id,
                Follow.followed_id == profile_user.id,
            )
        ).first()
        if follow_check:
            is_following = True

    followers_count = session.exec(
        select(func.count()).where(Follow.followed_id == profile_user.id)
    ).one()
    following_count = session.exec(
        select(func.count()).where(Follow.follower_id == profile_user.id)
    ).one()

    return templates.TemplateResponse(
        request=request,
        name="profile.html",
        context={
            "request": request,
            "profile_user": profile_user,
            "posts": posts,
            "user": current_user,
            "is_following": is_following,
            "followers_count": followers_count,
            "following_count": following_count,
        },
    )


@app.post("/u/{username}/follow")
def follow_user(
    username: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    if not current_user:
        return RedirectResponse(url="/login", status_code=303)

    target_user = session.exec(select(User).where(User.username == username)).first()
    if target_user and target_user.id != current_user.id:
        existing = session.exec(
            select(Follow).where(
                Follow.follower_id == current_user.id,
                Follow.followed_id == target_user.id,
            )
        ).first()
        if existing:
            session.delete(existing)  # Unfollow
        else:
            session.add(
                Follow(follower_id=current_user.id, followed_id=target_user.id)
            )  # Follow
        session.commit()

    return RedirectResponse(url=f"/u/{username}", status_code=303)


@app.get("/u/{username}/followers", response_class=HTMLResponse)
def user_followers(
    request: Request,
    username: str,
    session: Session = Depends(get_session),
    current_user: Optional[User] = Depends(get_current_user),
):
    profile_user = session.exec(select(User).where(User.username == username)).first()
    if not profile_user:
        raise HTTPException(status_code=404, detail="User not found")

    statement = (
        select(User)
        .join(Follow, User.id == Follow.follower_id)
        .where(Follow.followed_id == profile_user.id)
    )
    users = session.exec(statement).all()

    return templates.TemplateResponse(
        request=request,
        name="user_list.html",
        context={
            "request": request,
            "users": users,
            "title": f"People following @{username}",
            "user": current_user,
        },
    )


@app.get("/u/{username}/following", response_class=HTMLResponse)
def user_following(
    request: Request,
    username: str,
    session: Session = Depends(get_session),
    current_user: Optional[User] = Depends(get_current_user),
):
    profile_user = session.exec(select(User).where(User.username == username)).first()
    if not profile_user:
        raise HTTPException(status_code=404, detail="User not found")

    statement = (
        select(User)
        .join(Follow, User.id == Follow.followed_id)
        .where(Follow.follower_id == profile_user.id)
    )
    users = session.exec(statement).all()

    return templates.TemplateResponse(
        request=request,
        name="user_list.html",
        context={
            "request": request,
            "users": users,
            "title": f"People @{username} follows",
            "user": current_user,
        },
    )


@app.get("/search-users", response_class=HTMLResponse)
def search_users(
    request: Request,
    q: Optional[str] = None,
    session: Session = Depends(get_session),
    current_user: Optional[User] = Depends(get_current_user),
):
    users = []
    if q:
        # Case-insensitive partial match search
        users = session.exec(
            select(User).where(col(User.username).ilike(f"%{q}%"))
        ).all()

    return templates.TemplateResponse(
        request=request,
        name="search_users.html",
        context={"request": request, "users": users, "q": q, "user": current_user},
    )


@app.get("/api/search-users")
def api_search_users(
    q: str,
    session: Session = Depends(get_session),
):
    if not q:
        return []
    users = session.exec(
        select(User).where(col(User.username).ilike(f"%{q}%")).limit(5)
    ).all()
    return [{"username": u.username} for u in users]


@app.get("/health")
async def health_check() -> dict[str, str]:
    """
    Simple health check for monitoring.
    """
    return {"status": "ok"}
