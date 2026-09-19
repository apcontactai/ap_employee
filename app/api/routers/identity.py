from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.identity import HumanPrincipal, get_human_principal
from app.db.session import get_db
from app.schemas.identity import SelfContext
from app.services.self_context import LocalHumanIdentityUnavailableError, get_self_context

router = APIRouter(tags=["identity"])


@router.get("/me", response_model=SelfContext)
def get_me(
    principal: Annotated[HumanPrincipal, Depends(get_human_principal)],
    db: Session = Depends(get_db),
) -> SelfContext:
    try:
        return get_self_context(db, user_id=principal.user_id)
    except LocalHumanIdentityUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Authenticated identity is not authorized for this application.",
        ) from error
