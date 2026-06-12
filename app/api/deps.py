import uuid

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from app.db import get_db
from app.extraction.llm import LlmClient
from app.models import Company


def get_llm() -> LlmClient:
    return LlmClient()


def get_company(company_id: uuid.UUID, db: Session = Depends(get_db)) -> Company:
    company = db.get(Company, company_id)
    if company is None:
        raise HTTPException(status_code=404, detail="company not found")
    return company
