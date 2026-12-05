from pydantic import BaseModel, EmailStr, Field
from typing import Optional, List, Any
from datetime import datetime

# Token Schemas
class Token(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"

class TokenPayload(BaseModel):
    sub: Optional[str] = None
    exp: Optional[int] = None
    type: Optional[str] = None

# User Schemas
class UserBase(BaseModel):
    email: EmailStr
    full_name: Optional[str] = None
    role: str = Field("user", pattern="^(admin|user)$")
    is_active: bool = True

class UserCreate(UserBase):
    password: str = Field(..., min_length=6)

class UserUpdate(BaseModel):
    email: Optional[EmailStr] = None
    password: Optional[str] = Field(None, min_length=6)
    full_name: Optional[str] = None
    role: Optional[str] = Field(None, pattern="^(admin|user)$")
    is_active: Optional[bool] = None

class UserResponse(UserBase):
    id: int

    class Config:
        from_attributes = True

# Category Schemas
class CategoryBase(BaseModel):
    name: str
    description: Optional[str] = None

class CategoryCreate(CategoryBase):
    pass

class CategoryUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None

class SubcategoryBase(BaseModel):
    name: str = Field(..., min_length=1)

class SubcategoryBrief(BaseModel):
    id: int
    name: str

    class Config:
        from_attributes = True

class SubcategoryResponse(SubcategoryBrief):
    category_id: int
    product_count: int = 0

class CategoryBrief(CategoryBase):
    id: int

    class Config:
        from_attributes = True

class CategoryResponse(CategoryBrief):
    product_count: int = 0
    subcategories: List[SubcategoryResponse] = []

# Product Schemas
class ProductBase(BaseModel):
    name: str
    description: Optional[str] = None
    price: float = Field(..., ge=0)
    stock: int = Field(0, ge=0)
    image_url: Optional[str] = None
    category_id: Optional[int] = None
    subcategory_id: Optional[int] = None
    reference: Optional[str] = None
    price_2: Optional[float] = Field(None, ge=0)
    is_active: bool = True

class ProductCreate(ProductBase):
    pass

class ProductUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    price: Optional[float] = Field(None, ge=0)
    stock: Optional[int] = Field(None, ge=0)
    image_url: Optional[str] = None
    category_id: Optional[int] = None
    subcategory_id: Optional[int] = None
    reference: Optional[str] = None
    price_2: Optional[float] = Field(None, ge=0)
    is_active: Optional[bool] = None

class ProductResponse(ProductBase):
    id: int
    # Prix montré aux clients selon le réglage « Prix 1 / Prix 2 » (avec repli)
    display_price: float = 0
    category: Optional[CategoryBrief] = None
    subcategory: Optional[SubcategoryBrief] = None

    class Config:
        from_attributes = True

class PaginatedProducts(BaseModel):
    items: List[ProductResponse]
    total: int
    page: int
    size: int
    pages: int


# Project Schemas
class ProjectImageIn(BaseModel):
    image_url: str
    caption: Optional[str] = None

class ProjectImageResponse(ProjectImageIn):
    id: int
    position: int

    class Config:
        from_attributes = True

class ProjectBase(BaseModel):
    name: str = Field(..., min_length=1)
    client_name: Optional[str] = None
    location: Optional[str] = None
    description: Optional[str] = None
    is_published: bool = True

class ProjectCreate(ProjectBase):
    images: List[ProjectImageIn] = []

class ProjectUpdate(BaseModel):
    name: Optional[str] = None
    client_name: Optional[str] = None
    location: Optional[str] = None
    description: Optional[str] = None
    is_published: Optional[bool] = None
    images: Optional[List[ProjectImageIn]] = None  # si fourni : remplace le catalogue (ordre conservé)

class ProjectResponse(ProjectBase):
    id: int
    created_at: datetime
    images: List[ProjectImageResponse] = []

    class Config:
        from_attributes = True

# Gallery Schemas
class GalleryCategoryBase(BaseModel):
    name: str = Field(..., min_length=1)

class GalleryCategoryResponse(GalleryCategoryBase):
    id: int
    photo_count: int = 0

    class Config:
        from_attributes = True

class GalleryPhotoBase(BaseModel):
    image_url: str
    title: Optional[str] = None
    description: Optional[str] = None
    category_id: Optional[int] = None

class GalleryPhotoUpdate(BaseModel):
    image_url: Optional[str] = None
    title: Optional[str] = None
    description: Optional[str] = None
    category_id: Optional[int] = None

class GalleryPhotoResponse(GalleryPhotoBase):
    id: int
    created_at: datetime
    category: Optional[GalleryCategoryResponse] = None

    class Config:
        from_attributes = True

class PaginatedGalleryPhotos(BaseModel):
    items: List[GalleryPhotoResponse]
    total: int
    page: int
    size: int
    pages: int

class GalleryFeedProject(BaseModel):
    id: int
    name: str

class GalleryFeedItem(BaseModel):
    key: str
    image_url: str
    title: Optional[str] = None
    description: Optional[str] = None
    category: str
    project: Optional[GalleryFeedProject] = None

class GalleryFeedFilter(BaseModel):
    value: str
    label: str
    count: int

class GalleryFeed(BaseModel):
    items: List[GalleryFeedItem]
    total: int
    page: int
    size: int
    pages: int
    filters: List[GalleryFeedFilter]

# Audit Schemas
class AuditLogResponse(BaseModel):
    id: int
    user_id: Optional[int] = None
    user_name: str
    action: str
    entity_type: str
    entity_id: Optional[int] = None
    entity_label: Optional[str] = None
    changes: Optional[dict[str, Any]] = None
    created_at: datetime

    class Config:
        from_attributes = True

class PaginatedAuditLogs(BaseModel):
    items: List[AuditLogResponse]
    total: int
    page: int
    size: int
    pages: int


# Contact Schemas
class ContactMessageCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    email: EmailStr
    phone: Optional[str] = Field(None, max_length=40)
    city: Optional[str] = Field(None, max_length=120)
    kind: str = Field("contact", pattern="^(contact|devis)$")
    message: str = Field(..., min_length=2, max_length=5000)
    website: Optional[str] = None  # champ piège anti-robots

class ContactReplyCreate(BaseModel):
    body: str = Field(..., min_length=1, max_length=10000)

class ContactReadUpdate(BaseModel):
    is_read: bool

class ContactReplyResponse(BaseModel):
    id: int
    user_name: str
    body: str
    created_at: datetime

    class Config:
        from_attributes = True

class ContactMessageDetail(BaseModel):
    id: int
    name: str
    email: str
    phone: Optional[str] = None
    city: Optional[str] = None
    kind: str
    message: str
    is_read: bool
    read_at: Optional[datetime] = None
    created_at: datetime
    replies: List[ContactReplyResponse] = []

    class Config:
        from_attributes = True

class PaginatedContactMessages(BaseModel):
    items: List[ContactMessageDetail]
    total: int
    page: int
    size: int
    pages: int
    unread_count: int
