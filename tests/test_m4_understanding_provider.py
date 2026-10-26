from io import BytesIO
import os
import pytest
from PIL import Image,ImageFilter
from pydantic import ValidationError
from app.understanding.contract import Candidate,Evidence,Page,Understanding
from app.understanding.extraction import TextLine,extract
from app.understanding.normalization import normalize
from app.understanding.local import LocalProvider,LocalSettings
from tests.understanding_documents import TEXT,pdf,image,raster


@pytest.mark.parametrize('name,raw,value,status',[
 ('total','1,23,456.70','123456.70','EXTRACTED'),('total','12,34',None,'AMBIGUOUS'),
 ('total','\u20b9 2,000.50','2000.50','EXTRACTED'),('currency','\u20b9','INR','EXTRACTED'),
 ('invoice_date','03/04/2026',None,'AMBIGUOUS'),('invoice_date','25/10/2026','2026-10-25','EXTRACTED'),
 ('invoice_date','2026-02-30',None,'AMBIGUOUS'),('supplier_gstin','24abcde1234f1z5','24ABCDE1234F1Z5','EXTRACTED'),
 ('supplier_gstin','invalid',None,'NEEDS_REVIEW'),('vendor_name','  A\u00a0  B  ','A B','EXTRACTED')])
def test_normalization(name,raw,value,status):assert normalize(name,raw)==(value,status)


def lines(values=TEXT,page=1):
    return [TextLine(page,t,(.05,.02+i*.05,.95,.06+i*.05)) for i,t in enumerate(values)]


@pytest.mark.parametrize('text,kind',[('Delivery Note','SUPPORTING_DOCUMENT'),('Meeting Agenda','OTHER'),('Illegible notes','UNKNOWN')])
def test_classification_without_financial_fields(text,kind):
    r=extract(lines([text+' Example company']),[Page(number=1,method='OCR')],provider='FAKE')
    assert r.classification==kind and not r.fields


def test_candidates_normalization_conflict_missing_and_multiple_invoices():
    result=extract(lines((*TEXT,'Total: 300.00')),[Page(number=1,method='DIGITAL_TEXT')],provider='FAKE')
    assert next(f for f in result.fields if f.name=='total' and f.line is None).status=='CONFLICTING'
    assert next(f for f in result.fields if f.name=='due_date').status=='MISSING'
    assert all(f.evidence for f in result.fields if f.status=='EXTRACTED')
    result=extract(lines(TEXT)+lines(('TAX INVOICE','Invoice Number: INV-456'),2),
        [Page(number=1,method='OCR'),Page(number=2,method='OCR')],provider='FAKE')
    assert result.code=='MULTIPLE_DOCUMENTS' and not result.fields


@pytest.mark.parametrize('changes',[{'box':(-.1,0,1,1)},{'box':(0,0,2,1)},{'page':0},{'text':''},{'element':'http://bad'}])
def test_evidence_bounds(changes):
    raw=dict(page=1,box=(0,0,1,1),text='Amount 200',element='p1:line2');raw.update(changes)
    with pytest.raises(ValidationError):Evidence(**raw)


@pytest.fixture(scope='module')
def provider():
    # Required real integration, never a silent skip/fake fallback. Operators
    # configure native Tesseract or the explicitly isolated WSL test adapter.
    return LocalProvider(LocalSettings())


def check_invoice(r,*,method=None):
    assert r.classification=='INVOICE',r
    assert r.outcome in ('CANDIDATES','NEEDS_REVIEW'),r
    number=next(f for f in r.fields if f.name=='invoice_number')
    assert number.value=='INV-123',number
    assert any(f.line==1 and f.name=='description' and f.evidence for f in r.fields),r
    for name,expected in [('quantity','2'),('unit_price','100'),('total','200')]:
        field=next(f for f in r.fields if f.line==1 and f.name==name)
        assert field.raw==expected
        assert (field.status=='EXTRACTED' and field.value==expected) or (field.status=='NEEDS_REVIEW' and field.value is None)
    assert all(e.page<=len(r.pages) for f in r.fields for e in f.evidence)
    if method:assert r.pages[0].method==method


def test_real_digital_pdf(provider):check_invoice(provider.understand(BytesIO(pdf()),content_type='application/pdf'),method='DIGITAL_TEXT')


@pytest.mark.parametrize('mime,format',[('image/png','PNG'),('image/jpeg','JPEG')])
def test_real_image_photo(provider,mime,format):check_invoice(provider.understand(BytesIO(raster(format=format)),content_type=mime),method='OCR')


@pytest.mark.parametrize('rotation',[90,180,270])
def test_real_rotation(provider,rotation):
    r=provider.understand(BytesIO(raster(image().rotate(rotation,expand=True))),content_type='image/png')
    check_invoice(r);assert r.pages[0].rotation in (90,180,270)


def test_real_scanned_multipage(provider):
    second=('Description                 Qty    Rate    Amount','Printer ink                  1      150     150','Grand Total: 350.00')
    first=TEXT[:-1]
    r=provider.understand(BytesIO(pdf((first,second),scanned=True)),content_type='application/pdf')
    check_invoice(r);assert len(r.pages)==2
    assert {e.page for f in r.fields if f.line for e in f.evidence}=={1,2}


@pytest.mark.parametrize('variant',['blur','low_resolution','partial_crop','unreadable'])
def test_real_poor_quality_no_invented_invoice_number(provider,variant):
    im=image()
    if variant=='blur':im=im.filter(ImageFilter.GaussianBlur(12))
    elif variant=='low_resolution':im=im.resize((140,110))
    elif variant=='partial_crop':im=im.crop((0,0,1400,300))
    else:im=Image.new('RGB',(400,300),'white')
    r=provider.understand(BytesIO(raster(im)),content_type='image/png')
    assert r.outcome in ('NEEDS_REVIEW','UNREADABLE'),r
    assert not any(f.name=='invoice_number' and f.value=='INV-123' for f in r.fields)


def test_local_resource_bound(provider):
    r=provider.understand(BytesIO(b'x'*(20*1024*1024+1)),content_type='image/png')
    assert r.code=='RESOURCE_LIMIT'


def test_supporting_document_invoice_reference_is_not_an_invoice():
    r=extract(lines(('Delivery Note','Invoice Number: INV-123','Delivered to Example Ltd')),
        [Page(number=1,method='DIGITAL_TEXT')],provider='TEST')
    assert r.classification=='SUPPORTING_DOCUMENT' and not r.fields


@pytest.mark.parametrize('fault',['partial_headers','partial_line','unknown_field','unknown_kind','oversize','invalid_confidence'])
def test_provider_contract_rejects_partial_or_unbounded_output(fault):
    result=extract(lines(),[Page(number=1,method='DIGITAL_TEXT')],provider='TEST').model_dump(mode='json')
    if fault=='partial_headers':result['fields']=result['fields'][1:]
    elif fault=='partial_line':result['fields'].append(dict(result['fields'][0],line=1,name='description'))
    elif fault=='unknown_field':result['fields'][0]['name']='approved_payment'
    elif fault=='unknown_kind':result['classification']='APPROVED_INVOICE'
    elif fault=='oversize':result['fields'][0]['raw']='x'*524289
    else:result['fields'][0]['confidence']=float('nan')
    with pytest.raises(ValidationError):Understanding.model_validate(result)


def test_line_columns_wrap_missing_cells_headers_and_totals():
    def line(text,y,words):return TextLine(1,text,(.05,y,.95,y+.02),words=tuple((word,(x,y,x+.05,y+.02)) for word,x in words))
    source=lines(TEXT[:7])
    source.extend([
        line('Description Qty Rate Amount',.5,[('Description',.05),('Qty',.55),('Rate',.7),('Amount',.85)]),
        line('Printer 2 100 200',.55,[('Printer',.05),('2',.55),('100',.7),('200',.85)]),
        TextLine(1,'cartridge for office',(.05,.575,.4,.59)),
        line('Description Qty Rate Amount',.65,[('Description',.05),('Qty',.55),('Rate',.7),('Amount',.85)]),
        line('Paper 50 50',.7,[('Paper',.05),('50',.7),('50',.85)]),
        TextLine(1,'Grand Total: 250.00',(.05,.8,.95,.85))])
    r=extract(source,[Page(number=1,method='DIGITAL_TEXT')],provider='TEST')
    assert max(f.line or 0 for f in r.fields)==2
    desc=next(f for f in r.fields if f.line==1 and f.name=='description')
    assert desc.value=='Printer cartridge for office' and len(desc.evidence)==2
    assert next(f for f in r.fields if f.line==2 and f.name=='quantity').status=='MISSING'
    assert all(f.status=='MISSING' for f in r.fields if f.line and f.name=='hsn_sac')


def test_real_skew_and_faint_scan(provider):
    from PIL import ImageEnhance
    im=ImageEnhance.Contrast(image().rotate(3,fillcolor='white')).enhance(.65)
    r=provider.understand(BytesIO(raster(im)),content_type='image/png')
    assert r.classification=='INVOICE' and r.pages[0].method=='OCR'
    assert next(f for f in r.fields if f.name=='invoice_number').value=='INV-123'
    for name,expected in [('quantity','2'),('unit_price','100'),('total','200')]:
        field=next(f for f in r.fields if f.line==1 and f.name==name)
        if field.status=='EXTRACTED':assert field.value==expected
        else:assert field.status in ('UNREADABLE','NEEDS_REVIEW') and field.value is None and field.evidence


@pytest.mark.parametrize('text,classification',[('Delivery Note - goods received','SUPPORTING_DOCUMENT'),
    ('Meeting Agenda for Example company','OTHER'),('Unrecognized document about a project','UNKNOWN')])
def test_real_non_invoice_documents(provider,text,classification):
    r=provider.understand(BytesIO(pdf(((text,'Reference ABC-123'),))),content_type='application/pdf')
    assert r.classification==classification and not r.fields


def test_provider_cancellation_is_not_a_document_condition():
    from app.understanding.local import ProviderCancelled
    local=LocalProvider(LocalSettings(tesseract='/test/exe',tessdata='/test/data',wsl_distribution='test-only'))
    local.cancel()
    with pytest.raises(ProviderCancelled):local.understand(BytesIO(b'private content'),content_type='image/png')


def test_missing_and_unreadable_have_distinct_evidence():
    source=lines(tuple('Invoice Number:' if t.startswith('Invoice Number:') else t for t in TEXT))
    r=extract(source,[Page(number=1,method='OCR')],provider='TEST')
    number=next(f for f in r.fields if f.name=='invoice_number')
    assert number.status=='UNREADABLE' and number.evidence and number.value is None
    assert next(f for f in r.fields if f.name=='due_date').status=='MISSING'


@pytest.mark.parametrize('case',['url','numeric','missing'])
def test_worker_startup_redacts_configuration_before_engine_construction(case):
    import subprocess,sys
    from uuid import uuid4
    marker='synthetic-'+uuid4().hex
    env={k:v for k,v in os.environ.items() if not k.startswith(('WORKER_','DOCUMENT_UNDERSTANDING_','TEST_','MIGRATION_'))}
    env.update(APP_ENVIRONMENT='testing',DATABASE_URL='sqlite+pysqlite://')
    if case=='url':env['WORKER_DATABASE_URL']='invalid://'+marker+'@invalid'
    elif case=='numeric':env['WORKER_POLL_BASE_SECONDS']=marker
    script="import sqlalchemy,runpy,sys\ndef forbidden(*a,**k):\n sys.stderr.write('ENGINE_ATTEMPTED');raise RuntimeError()\nsqlalchemy.create_engine=forbidden\nrunpy.run_module('app.understanding_worker',run_name='__main__')"
    r=subprocess.run([sys.executable,'-c',script],env=env,capture_output=True,text=True,timeout=10)
    assert r.returncode!=0
    assert 'UNDERSTANDING_CONFIGURATION_INVALID' in r.stderr
    assert not any(value in r.stdout+r.stderr for value in (marker,'Traceback','ENGINE_ATTEMPTED','postgresql://','postgresql+psycopg://'))


def test_understanding_worker_has_no_financial_execution_calls():
    import ast
    from pathlib import Path
    tree=ast.parse(Path('app/understanding_worker.py').read_text())
    names={getattr(n.func,'id',getattr(n.func,'attr','')) for n in ast.walk(tree) if isinstance(n,ast.Call)}
    assert not names & {'run_employee_step','execute_registered_action','execute_claimed_employee_step','claim_next_job','promote_extraction_candidate'}


def test_real_pdf_crop_origin_preserves_viewport_evidence(provider):
    from pypdf import PdfReader,PdfWriter
    reader=PdfReader(BytesIO(pdf()));page=reader.pages[0]
    page.cropbox.lower_left=(20,20);page.cropbox.upper_right=(600,780)
    out=BytesIO();writer=PdfWriter();writer.add_page(page);writer.write(out)
    r=provider.understand(BytesIO(out.getvalue()),content_type='application/pdf')
    assert r.classification=='INVOICE' and r.pages[0].method=='OCR'
    field=next(f for f in r.fields if f.name=='invoice_number')
    assert field.raw=='INV-123' and field.evidence
    assert 0.02<field.evidence[0].box[0]<.06


def test_real_alternate_vendor_layout_hsn_and_printed_line_tax(provider):
    columns=lambda d,h,q,r,t,a:f'{d:<24}{h:<9}{q:<10}{r:<12}{t:<12}{a}'
    source=('TAX INVOICE','Seller Name: North Example Services','GSTIN/UIN: 24ABCDE1234F1Z5',
        'Bill To: Example Buyer Ltd','Invoice No. NX-37','Dated: 25/10/2026','Payment Terms: Net 30',
        columns('Particulars','HSN','Quantity','Rate','Tax','Amount'),
        columns('Professional fee','998311','3','1,000.00','540.00','3,540.00'),
        'Grand Total: INR 3,540.00')
    r=provider.understand(BytesIO(pdf((source,))),content_type='application/pdf')
    assert r.classification=='INVOICE'
    assert next(f for f in r.fields if f.name=='invoice_date').value=='2026-10-25'
    assert next(f for f in r.fields if f.name=='supplier_gstin').value=='24ABCDE1234F1Z5'
    assert next(f for f in r.fields if f.name=='currency').value=='INR'
    for name,value in [('hsn_sac','998311'),('quantity','3'),('unit_price','1000.00'),('tax','540.00'),('total','3540.00')]:
        field=next(f for f in r.fields if f.line==1 and f.name==name)
        assert field.value==value and field.evidence
