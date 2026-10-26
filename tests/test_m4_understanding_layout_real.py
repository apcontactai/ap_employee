"""Exact F1-F4 provider regressions use genuine positioned PDFs, not mocks."""
from io import BytesIO
import pytest
from tests.test_m4_understanding_provider import provider
from tests.test_m4_understanding_layout import field
from tests.understanding_layout_documents import document,heading,header,item,invoice,token
from tests.understanding_layout_documents import sparse_invoice,SPARSE_CASES
from tests.understanding_layout_documents import boundary_invoice,BOUNDARY_CASES,phrase_invoice,HEADER_CASES


@pytest.mark.parametrize('narrow',[False,True])
@pytest.mark.parametrize('amount',['9.00','100.00','1,000.00','12,345.67'])
def test_real_f1_right_aligned_columns(provider,narrow,amount):
    data,_=invoice(rates=(amount,),narrow=narrow)
    r=provider.understand(BytesIO(data),content_type='application/pdf')
    assert r.pages[0].method=='DIGITAL_TEXT'
    assert field(r,'unit_price').value==amount.replace(',','')
    assert field(r,'total').value==amount.replace(',','')
    assert field(r,'description').value=='Office paper'


def test_real_exact_f1_distinct_rate_amount(provider):
    data,_=document([heading()+[header(),item(),[token('Grand Total: 2,000.00',40,520)]]])
    r=provider.understand(BytesIO(data),content_type='application/pdf')
    assert r.pages[0].method=='DIGITAL_TEXT'
    assert field(r,'description').value=='Office paper'
    assert field(r,'quantity').value=='2'
    assert field(r,'unit_price').value=='1000.00'
    assert field(r,'total').value=='2000.00'


def test_real_f1_overlapping_financial_cells_withheld(provider):
    rows=heading()+[header(),[token('Office paper',40,578),token('2',310,578),
        token('1,000.00',410,578,'right'),token('2,000.00',425,578,'right')],
        [token('Grand Total: 2,000.00',40,520)]]
    data,_=document([rows]);r=provider.understand(BytesIO(data),content_type='application/pdf')
    assert r.outcome=='NEEDS_REVIEW'
    assert all(f.value is None for f in r.fields if f.line and f.name in ('unit_price','total'))
    assert any(f.evidence for f in r.fields if f.line)


@pytest.mark.parametrize('title,reference',[
 ('TAX INVOICE - ORIGINAL','Purchase Order: PO-73'),('INVOICE','PO Number: PO-73'),
 ('GST TAX INVOICE','Delivery Note Reference: DN-73'),('TAX INVOICE','Contract Reference: C-73')])
def test_real_f2_invoice_with_reference(provider,title,reference):
    data,_=invoice(title=title,references=(reference,))
    r=provider.understand(BytesIO(data),content_type='application/pdf')
    assert r.classification=='INVOICE' and field(r,'unit_price').value=='1000.00'


@pytest.mark.parametrize('title',['PURCHASE ORDER','DELIVERY NOTE','GOODS RECEIPT','STATEMENT OF ACCOUNT'])
def test_real_f2_supporting_document_with_invoice_reference(provider,title):
    data,_=document([[[token(title,40,750)],[token('Invoice Reference: INV-123',40,720)],[token('Document Ref: D-73',40,690)]]])
    r=provider.understand(BytesIO(data),content_type='application/pdf')
    assert r.classification=='SUPPORTING_DOCUMENT' and not r.fields


@pytest.mark.parametrize('label,value',[('Discount','10.00'),('Round Off','-0.50'),('Freight','100.00'),('CGST','90.00'),('SGST','90.00'),('Subtotal','2,000.00'),('Amount Payable','2,000.00')])
def test_real_f3_summary_excluded(provider,label,value):
    data,_=invoice(summary=(label,value));r=provider.understand(BytesIO(data),content_type='application/pdf')
    assert {f.line for f in r.fields if f.line is not None}=={1}
    assert field(r,'description').value=='Office paper'


@pytest.mark.parametrize('description',['Discounted office chair','Freight service'])
def test_real_f3_structured_product_preserved(provider,description):
    data,_=document([heading()+[header(),item(desc=description),[token('Grand Total: 2,000.00',40,520)]]])
    r=provider.understand(BytesIO(data),content_type='application/pdf')
    assert field(r,'description').value==description and field(r,'total').value=='2000.00'


@pytest.mark.parametrize('text',['A4 80gsm office stock','10mm cable assembly','Model X200 replacement part','Paper 75 GSM white'])
def test_real_f4_alphanumeric_wrap(provider,text):
    data,_=invoice(wrap=text);r=provider.understand(BytesIO(data),content_type='application/pdf')
    d=field(r,'description')
    assert d.value=='Office paper '+text
    assert len(d.evidence)==2 and text in d.evidence[-1].text


def test_real_repeated_header_page_break_wrap_and_new_item(provider):
    first=heading()+[header(100),item(70)]
    second=[header(750),[token('A4 80gsm office stock',45,724)],item(690,desc='10mm cable assembly'),[token('Total: 4,000.00',40,650)]]
    data,_=document([first,second]);r=provider.understand(BytesIO(data),content_type='application/pdf')
    d=field(r,'description')
    assert d.value=='Office paper A4 80gsm office stock'
    assert {e.page for e in d.evidence}=={1,2}
    assert field(r,'description',2).value=='10mm cable assembly'
    assert field(r,'total',2).value=='2000.00'


@pytest.mark.parametrize('case',SPARSE_CASES)
def test_real_sparse_financial_slots_preserve_holes_and_description(provider,case):
    data,_,expected=sparse_invoice(case)
    r=provider.understand(BytesIO(data),content_type='application/pdf');n=expected['line']
    assert r.pages[0].method=='DIGITAL_TEXT' and r.outcome=='NEEDS_REVIEW'
    if expected['ambiguous']:
        assert field(r,'unit_price',n).value is None
        assert any('75' in e.text for f in r.fields if f.line==n for e in f.evidence)
    else:
        assert field(r,'description',n).value==expected['description']
        for name in ('quantity','unit_price','total'):
            f=field(r,name,n)
            assert f.value==expected[name],(name,f)
            if expected[name] is None:assert f.status in ('MISSING','NEEDS_REVIEW','AMBIGUOUS')
            else:assert f.status=='EXTRACTED' and f.evidence


@pytest.mark.parametrize('mode,font,label,scale',BOUNDARY_CASES)
def test_real_boundary_number_never_fills_quantity_from_sliver(provider,mode,font,label,scale):
    data,_=boundary_invoice(mode,font,label,scale)
    r=provider.understand(BytesIO(data),content_type='application/pdf')
    assert r.pages[0].method=='DIGITAL_TEXT'
    assert field(r,'unit_price').value=='1000.00' and field(r,'total').value=='2000.00'
    if mode=='inside':
        assert field(r,'quantity').value=='200' and field(r,'description').value=='Model'
    else:
        assert field(r,'quantity').value is None and r.outcome=='NEEDS_REVIEW'
        if mode in ('sliver','description','touch'):assert field(r,'description').value=='Model 200'
        assert any('200' in e.text for f in r.fields if f.line for e in f.evidence)


@pytest.mark.parametrize('phrase,name',HEADER_CASES)
def test_real_header_phrase_geometry_and_candidate(provider,phrase,name):
    import pypdfium2 as pdfium
    from app.understanding.runner import pdf_lines
    from app.understanding.layout import spatial_rows,header as table_header,union,calibrate
    data,_=phrase_invoice(phrase)
    document=pdfium.PdfDocument(data);page=document[0]
    try:lines=list(spatial_rows(pdf_lines(page,1)))
    finally:page.close();document.close()
    h=next(l for l in lines if table_header(l));layout=table_header(h)
    assert not layout.uncertain
    bounds=[box for text,box in h.words if text in set(phrase.split())]
    assert next(c.box for c in layout.columns if c.name==name)==union(bounds)
    original=list(layout.intervals)
    calibrate(layout,[l for l in lines if l.box[1]>h.box[3]])
    assert not layout.uncertain
    assert all(lo>=a and hi<=b for (lo,hi),(a,b) in zip(layout.intervals,original))
    for lo,hi in layout.intervals:
        assert lo<hi and not any(lo<box[2] and hi>box[0] for text,box in h.words)
    r=provider.understand(BytesIO(data),content_type='application/pdf')
    expected={'description':'Office paper','quantity':'2','unit_price':'1000.00','total':'2000.00',
        'tax':'2000.00','taxable_value':'2000.00','hsn_sac':'480256'}[name]
    assert field(r,name).value==expected
