from datetime import datetime
from typing import List, Optional

from sqlmodel import Field, Relationship, SQLModel


class Follow(SQLModel, table=True):
    follower_id: Optional[int] = Field(
        default=None, foreign_key="user.id", primary_key=True
    )
    followed_id: Optional[int] = Field(
        default=None, foreign_key="user.id", primary_key=True
    )


class User(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    username: str = Field(index=True, unique=True)
    password_hash: str
    profile_picture: Optional[str] = Field(default=None)

    posts: List["Post"] = Relationship(back_populates="author")


class Post(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    title: str
    content: str
    date: datetime = Field(default_factory=datetime.now)
    tags: str  # Storing as comma-separated string for simplicity in SQL

    author_id: Optional[int] = Field(default=None, foreign_key="user.id")
    author: Optional[User] = Relationship(back_populates="posts")

    @property
    def tag_list(self) -> List[str]:
        if not self.tags:
            return []
        return [t.strip() for t in self.tags.split(",") if t.strip()]
