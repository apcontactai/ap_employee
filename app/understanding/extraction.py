"""Conservative geometry-aware reading of labeled invoice fields and tables.

OCR text is data, never instructions. Unrecognized layouts are review outcomes.
No arithmetic fills absent amounts; no vendor/GST/business verification occurs.
"""
import re
from dataclasses import dataclass
from app.understanding.contract import Candidate, Evidence, HEADERS, LINES, Page, Understanding
from app.understanding.normalization import MONEY,normalize
from app.understanding.layout import header,table_fields


@dataclass(frozen=True)
class TextLine:
    page: int
    text: str
    box: tuple[float,float,float,float]
    score: float = 1
    # Each word carries its source-page box for column-aware line extraction.
    words: tuple = ()
    word_scores: tuple[float,...] = ()
    flow_box: tuple[float,float,float,float] | None = None


LABELS={
 'invoice_number':r'(?:tax\s+)?invoice\s*(?:no\.?|number|#)',
 'invoice_date':r'(?:invoice\s+date|bill\s+date|dated|date)', 'vendor_name':r'(?:supplier|vendor|seller)(?:\s+name)?',
 'supplier_gstin':r'(?:supplier\s+gstin|seller\s+gstin|gstin(?:/uin)?)',
 'buyer_name':r'(?:buyer(?:\s+name)?|bill\s+to)', 'buyer_gstin':r'(?:buyer\s+gstin|customer\s+gstin)',
 'document_type':r'document\s+type','po_reference':r'(?:po\s*(?:no\.?|number|#)|purchase\s+order)',
 'currency':r'currency','subtotal':r'(?:sub\s*total|net\s+amount)', 'discount':r'discount',
 'freight':r'(?:freight|shipping)','other_charges':r'other\s+charges','taxable_value':r'(?:taxable\s+(?:value|amount)|base\s+amount)',
 'cgst':r'cgst(?:\s+amount)?','sgst':r'sgst(?:\s+amount)?','igst':r'igst(?:\s+amount)?','cess':r'cess',
 'rounding':r'(?:round\s*off|rounding)','tax':r'(?:total\s+tax|tax\s+amount)',
 'total':r'(?:grand\s+total|invoice\s+total|amount\s+due|total)',
 'payment_terms':r'payment\s+terms','due_date':r'due\s+date','bank_details':r'bank\s+details',
 'hsn_sac':r'(?:hsn|sac)(?:\s+code)?','irn':r'irn','place_of_supply':r'place\s+of\s+supply'}


def anchor(line):
    return Evidence(page=line.page,box=line.box,text=line.text[:400],element=f'p{line.page}:{line.box[1]:.5f}')


def observed(name, observations, *, line=None):
    if not observations:return Candidate(name=name,line=line,status='MISSING')
    unique={}
    for value,source in observations:unique.setdefault(normalize(name,value),(value,source))
    evidence=tuple(anchor(x[1]) for x in list(unique.values())[:4])
    raw=observations[0][0][:400]
    if any(len(value)>400 for value,source in observations):
        return Candidate(name=name,line=line,status='NEEDS_REVIEW',raw=raw,evidence=evidence)
    if any(x[1].score<0.55 for x in observations):
        return Candidate(name=name,line=line,status='UNREADABLE',raw=raw,evidence=evidence)
    if name in MONEY and any(x[1].score<.85 for x in observations):
        return Candidate(name=name,line=line,status='NEEDS_REVIEW',raw=raw,evidence=evidence,
            confidence=min(x[1].score for x in observations))
    normalized=[normalize(name,x[0]) for x in observations]
    if len(set(normalized))>1:
        return Candidate(name=name,line=line,status='CONFLICTING',raw=raw,evidence=evidence)
    value,status=normalized[0]
    return Candidate(name=name,line=line,status=status,raw=raw,value=value,evidence=evidence,
        confidence=min(x[1].score for x in observations))


def classify_document(lines):
    """Titles identify the document; reference fields are not competing titles."""
    suffix=r'(?:\s+(?:ORIGINAL|DUPLICATE|TRIPLICATE|COPY)(?:\s+FOR\s+(?:RECIPIENT|SUPPLIER|TRANSPORTER))?)?'
    invoice_title=re.compile(r'^(?:GST\s+)?(?:TAX\s+)?INVOICE'+suffix+r'$',re.I)
    supporting_title=re.compile(r'^(?:PURCHASE\s+ORDER|DELIVERY\s+(?:NOTE|CHALLAN)|GOODS\s+RECEIPT(?:\s+NOTE)?|GRN|STATEMENT\s+OF\s+ACCOUNT|ACCOUNT\s+STATEMENT|PACKING\s+LIST|SUPPORTING\s+ATTACHMENT)'+suffix+r'$',re.I)
    top=[l for l in lines if l.page==1 and (l.flow_box or l.box)[1]<.4 and len(l.text)<=120]
    titles=[' '.join(re.sub(r'[-\u2013\u2014()|]',' ',l.text).split()) for l in top]
    invoice=any(invoice_title.fullmatch(t) for t in titles)
    supporting=any(supporting_title.fullmatch(t) for t in titles)
    if invoice and supporting:return 'UNKNOWN'
    if invoice:return 'INVOICE'
    if supporting:return 'SUPPORTING_DOCUMENT'
    # A leading named supporting document remains recognizable when a company
    # suffix follows its title. Colon/no/reference fields never count as titles.
    first=titles[0] if titles else ''
    if re.match(r'^(?:DELIVERY\s+NOTE|STATEMENT\s+OF\s+ACCOUNT|PURCHASE\s+ORDER)\s+(?!REFERENCE\b|NO\b|NUMBER\b)[A-Z]',first,re.I) and ':' not in first:
        return 'SUPPORTING_DOCUMENT'
    if re.match(r'^(?:CURRICULUM\s+VITAE|WEATHER\s+REPORT|MEETING\s+AGENDA|RECIPE)\b',first,re.I):return 'OTHER'
    labels=set()
    for l in lines:
        for name in ('invoice_number','invoice_date','vendor_name','supplier_gstin','buyer_gstin','total'):
            if re.fullmatch(r'\s*(?:'+LABELS[name]+r')\s*[:#=-]?\s+\S.*',l.text,re.I):labels.add(name)
    if {'invoice_number','invoice_date','total'}<=labels and (len(labels)>=4 or any(header(l) for l in lines)):
        return 'INVOICE'
    return 'UNKNOWN'


def extract(lines, pages, *, provider):
    kind=classify_document(lines)
    if not lines or sum(len(l.text) for l in lines if l.score>=.55)<15:
        return Understanding(classification='UNKNOWN',outcome='UNREADABLE',code='INSUFFICIENT_DOCUMENT_QUALITY',provider=provider,pages=pages)
    if kind!='INVOICE':
        return Understanding(classification=kind,outcome='NEEDS_REVIEW' if kind=='UNKNOWN' else 'CANDIDATES',
            code='DOCUMENT_REVIEW_REQUIRED' if kind=='UNKNOWN' else 'CANDIDATES_READY',provider=provider,pages=pages)
    observations={n:[] for n in HEADERS};unreadable={}
    for l in lines:
        if header(l) is not None:continue
        matches=[]
        for name,label in LABELS.items():
            m=re.fullmatch(r'\s*(?:'+label+r')\s*[:#=-]?\s+(.+?)\s*',l.text,re.I)
            if m:matches.append((m.start(1),name,m[1]))
            elif pages[l.page-1].method=='OCR' and re.fullmatch(r'\s*(?:'+label+r')\s*[:#=-]\s*',l.text,re.I):
                unreadable[name]=l
        if matches:
            _,name,value=max(matches)
            source=TextLine(l.page,l.text,l.box,min(l.word_scores) if l.word_scores else l.score,l.words,l.word_scores)
            observations[name].append((value,source))
    if not observations['currency']:
        for l in lines:
            match=re.search(r'\bINR\b|\u20b9',l.text)
            if match:observations['currency'].append((match[0],l))
    # Different invoice numbers on separate pages are never silently merged.
    if len({normalize('invoice_number',v)[0] for v,l in observations['invoice_number']})>1:
        return Understanding(classification='INVOICE',outcome='NEEDS_REVIEW',code='MULTIPLE_DOCUMENTS',provider=provider,pages=pages)
    fields=[Candidate(name=n,status='UNREADABLE',evidence=(anchor(unreadable[n]),))
        if not observations[n] and n in unreadable else observed(n,observations[n]) for n in HEADERS]
    rows,limited=table_fields(lines,observed,anchor)
    if limited:
        return Understanding(classification='INVOICE',outcome='NEEDS_REVIEW',code='RESOURCE_LIMIT',provider=provider,pages=pages)
    fields.extend(rows)
    required=('invoice_number','invoice_date','vendor_name','total')
    review=(any(f.status!='EXTRACTED' for f in fields if f.line is None and f.name in required)
        or any(f.status=='MISSING' for f in fields if f.line is not None and f.name in ('quantity','unit_price','total'))
        or any(f.status in ('NEEDS_REVIEW','UNREADABLE','AMBIGUOUS','CONFLICTING') for f in fields)
        or any(p.problem!='NONE' for p in pages))
    return Understanding(classification='INVOICE',outcome='NEEDS_REVIEW' if review else 'CANDIDATES',
        code='DOCUMENT_REVIEW_REQUIRED' if review else 'CANDIDATES_READY',provider=provider,pages=pages,fields=fields)
