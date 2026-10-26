"""Version-one provider wire contract; evidence coordinates use source page space."""
from typing import Literal, Protocol, BinaryIO
from pydantic import BaseModel, ConfigDict, Field, model_validator

HEADERS = ('invoice_number','invoice_date','vendor_name','supplier_gstin','buyer_name','buyer_gstin',
    'document_type','po_reference','currency','subtotal','discount','freight','other_charges','taxable_value',
    'cgst','sgst','igst','cess','rounding','tax','total','payment_terms','due_date','bank_details',
    'hsn_sac','irn','place_of_supply')
LINES = ('description','item_reference','hsn_sac','quantity','unit','unit_price','discount','taxable_value',
    'tax_rate','tax','total','po_reference')
Status = Literal['EXTRACTED','MISSING','UNREADABLE','AMBIGUOUS','CONFLICTING','NEEDS_REVIEW']


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, allow_inf_nan=False)


class Evidence(Strict):
    page: int = Field(ge=1, le=20)
    box: tuple[float,float,float,float]
    text: str = Field(min_length=1,max_length=400)
    element: str = Field(min_length=1,max_length=80,pattern=r'^[a-zA-Z0-9:._-]+$')

    @model_validator(mode='after')
    def bounds(self):
        x,y,r,b=self.box
        if not (0<=x<r<=1 and 0<=y<b<=1):raise ValueError('EVIDENCE_BOUNDS')
        return self


class Candidate(Strict):
    name: str
    line: int | None = Field(default=None,ge=1,le=200)
    status: Status
    raw: str | None = Field(default=None,max_length=400)
    value: str | None = Field(default=None,max_length=400)
    confidence: float | None = Field(default=None,ge=0,le=1)
    evidence: tuple[Evidence,...] = Field(default=(),max_length=4)

    @model_validator(mode='after')
    def coherence(self):
        if self.name not in (HEADERS if self.line is None else LINES):raise ValueError('FIELD_NAME')
        if self.status=='EXTRACTED' and (not self.raw or not self.value or not self.evidence):raise ValueError('FIELD_EVIDENCE')
        if self.status!='EXTRACTED' and self.value is not None:raise ValueError('FIELD_UNCERTAINTY')
        if self.status in ('AMBIGUOUS','CONFLICTING') and not self.evidence:raise ValueError('FIELD_EVIDENCE')
        return self


class Page(Strict):
    number: int = Field(ge=1,le=20)
    method: Literal['DIGITAL_TEXT','OCR']
    rotation: Literal[0,90,180,270] = 0
    skew: float = Field(default=0,ge=-8,le=8)
    problem: Literal['NONE','PARTIALLY_UNREADABLE','UNREADABLE'] = 'NONE'


class Understanding(Strict):
    pipeline_version: Literal[1] = 1
    classification: Literal['INVOICE','SUPPORTING_DOCUMENT','OTHER','UNKNOWN']
    outcome: Literal['CANDIDATES','NEEDS_REVIEW','UNREADABLE','TECHNICAL_ERROR','LEASE_EXPIRED','BLOCKED']
    code: Literal['CANDIDATES_READY','DOCUMENT_REVIEW_REQUIRED','INSUFFICIENT_DOCUMENT_QUALITY',
        'MULTIPLE_DOCUMENTS','RESOURCE_LIMIT','PROVIDER_TIMEOUT','PROVIDER_UNAVAILABLE',
        'PROVIDER_RATE_LIMIT','PROVIDER_RESPONSE_INVALID','PROVIDER_ERROR','STORAGE_INTEGRITY',
        'STORAGE_UNAVAILABLE','LEASE_EXPIRED','SECURITY_NOT_RELEASED','UNSUPPORTED_DOCUMENT']
    provider: str = Field(min_length=1,max_length=80,pattern=r'^[A-Za-z0-9._:+-]+$')
    pages: tuple[Page,...] = Field(default=(),max_length=20)
    fields: tuple[Candidate,...] = Field(default=(),max_length=2427)

    @model_validator(mode='after')
    def coherence(self):
        if self.classification!='INVOICE' and self.fields:raise ValueError('NON_INVOICE_FIELDS')
        if self.outcome not in ('CANDIDATES','NEEDS_REVIEW') and self.fields:raise ValueError('FAILED_FIELDS')
        if len({(f.name,f.line) for f in self.fields})!=len(self.fields):raise ValueError('DUPLICATE_FIELD')
        if [p.number for p in self.pages]!=list(range(1,len(self.pages)+1)):raise ValueError('PAGE_ORDER')
        if any(e.page>len(self.pages) for f in self.fields for e in f.evidence):raise ValueError('EVIDENCE_PAGE')
        if self.classification=='INVOICE' and self.outcome in ('CANDIDATES','NEEDS_REVIEW') and self.code not in ('MULTIPLE_DOCUMENTS','RESOURCE_LIMIT'):
            if {f.name for f in self.fields if f.line is None}!=set(HEADERS):raise ValueError('PARTIAL_HEADERS')
            rows={f.line for f in self.fields if f.line is not None}
            if rows!=set(range(1,len(rows)+1)):raise ValueError('LINE_ORDER')
            for row in rows:
                if {f.name for f in self.fields if f.line==row}!=set(LINES):raise ValueError('PARTIAL_LINE')
        if len(self.model_dump_json().encode())>512*1024:raise ValueError('RESULT_SIZE')
        return self


class Provider(Protocol):
    def understand(self, source: BinaryIO, *, content_type: str) -> Understanding: ...


def failure(code, *, outcome='TECHNICAL_ERROR'):
    return Understanding(classification='UNKNOWN',outcome=outcome,code=code,provider='SYSTEM')
