from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.security import get_password_hash
from app.api.deps import get_current_admin
from app.core.audit import diff, log_action, snapshot
from app.models import User
from app.schemas import UserResponse, UserCreate, UserUpdate

router = APIRouter(dependencies=[Depends(get_current_admin)])

USER_FIELDS = ["email", "full_name", "role", "is_active", "hashed_password"]

@router.get("/", response_model=List[UserResponse])
def get_users(
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin)
):
    users = db.query(User).order_by(User.id.desc()).all()
    return users

@router.post("/", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def create_user(
    request: UserCreate,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin)
):
    # Vérifier si l'utilisateur existe déjà
    existing_user = db.query(User).filter(User.email == request.email).first()
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Un utilisateur avec cet email existe déjà"
        )
    
    hashed_password = get_password_hash(request.password)
    db_user = User(
        email=request.email,
        hashed_password=hashed_password,
        full_name=request.full_name,
        role=request.role,
        is_active=request.is_active
    )
    db.add(db_user)
    db.flush()
    log_action(db, admin, "create", "user", db_user.id, db_user.full_name or db_user.email, commit=False)
    db.commit()
    db.refresh(db_user)
    return db_user

@router.patch("/{user_id}/status", response_model=UserResponse)
def update_user_status(
    user_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin)
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Utilisateur non trouvé"
        )
    
    if user.role == "admin":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Impossible de modifier ou bloquer un compte administrateur"
        )
    
    user.is_active = not user.is_active
    log_action(db, admin, "status", "user", user.id, user.full_name or user.email,
               {"is_active": [not user.is_active, user.is_active]}, commit=False)
    db.commit()
    db.refresh(user)
    return user

@router.put("/{user_id}", response_model=UserResponse)
def update_user(
    user_id: int,
    request: UserUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin)
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Utilisateur non trouvé"
        )
    
    if user.role == "admin":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Impossible de modifier un compte administrateur"
        )
    before = snapshot(user, USER_FIELDS)

    if request.email is not None and request.email != user.email:
        existing_user = db.query(User).filter(User.email == request.email).first()
        if existing_user:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Un utilisateur avec cet email existe déjà"
            )
        user.email = request.email
        
    if request.full_name is not None:
        user.full_name = request.full_name
        
    if request.role is not None:
        user.role = request.role
        
    if request.is_active is not None:
        user.is_active = request.is_active
        
    if request.password is not None:
        user.hashed_password = get_password_hash(request.password)

    log_action(db, admin, "update", "user", user.id, user.full_name or user.email,
               diff(before, snapshot(user, USER_FIELDS)), commit=False)
    db.commit()
    db.refresh(user)
    return user

@router.delete("/{user_id}")
def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin)
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Utilisateur non trouvé"
        )
    if user.role == "admin":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Impossible de supprimer un compte administrateur"
        )
    log_action(db, admin, "delete", "user", user.id, user.full_name or user.email, commit=False)
    db.delete(user)
    db.commit()
    return {"detail": "Utilisateur supprimé avec succès"}
