"""Deterministic F1-F4 geometry/classification regressions, no I/O authority."""
import pytest
from app.understanding.contract import Page
from app.understanding.extraction import extract,TextLine
from tests.understanding_layout_documents import document,heading,header,item,invoice,token
from tests.understanding_layout_documents import sparse_invoice,SPARSE_CASES
from tests.understanding_layout_documents import boundary_invoice,BOUNDARY_CASES,phrase_invoice,HEADER_CASES


def read(lines):
    pages=[Page(number=n,method='DIGITAL_TEXT') for n in range(1,max(l.page for l in lines)+1)]
    return extract(lines,pages,provider='LAYOUT-TEST')


def field(result,name,line=1):return next(f for f in result.fields if f.line==line and f.name==name)


@pytest.mark.parametrize('narrow',[False,True])
@pytest.mark.parametrize('amount',['9.00','100.00','1,000.00','12,345.67'])
def test_right_aligned_numeric_columns(narrow,amount):
    _,lines=invoice(rates=(amount,),narrow=narrow);r=read(lines)
    expected=amount.replace(',','')
    assert field(r,'unit_price').value==expected
    assert field(r,'total').value==expected
    assert field(r,'quantity').value=='2'
    assert field(r,'description').value=='Office paper'


def test_different_widths_share_consistent_column_geometry():
    values=('9.00','100.00','1,000.00','12,345.67')
    _,lines=invoice(rates=values);r=read(lines)
    for n,value in enumerate(values,1):
        assert field(r,'unit_price',n).value==value.replace(',','')
        assert field(r,'total',n).value==value.replace(',','')


def test_exact_distinct_rate_and_amount_do_not_shift_into_description():
    _,lines=document([heading()+[header(),item(),[token('Grand Total: 2,000.00',40,520)]]])
    r=read(lines)
    assert field(r,'description').value=='Office paper'
    assert field(r,'quantity').value=='2'
    assert field(r,'unit_price').value=='1000.00'
    assert field(r,'total').value=='2000.00'


def test_overlapping_columns_withhold_financial_values_and_preserve_evidence():
    rows=heading()+[header(),[token('Office paper',40,578),token('2',310,578),
        token('1,000.00',410,578,'right'),token('2,000.00',425,578,'right')],
        [token('Grand Total: 2,000.00',40,520)]]
    _,lines=document([rows]);r=read(lines)
    assert r.outcome=='NEEDS_REVIEW'
    assert all(f.value is None for f in r.fields if f.line and f.name in ('unit_price','total'))
    assert any(f.status in ('AMBIGUOUS','NEEDS_REVIEW') and f.evidence for f in r.fields if f.line)


@pytest.mark.parametrize('title,reference',[
 ('TAX INVOICE - ORIGINAL','Purchase Order: PO-73'),('INVOICE','PO Number: PO-73'),
 ('GST TAX INVOICE','Delivery Note Reference: DN-73'),('TAX INVOICE','Contract Reference: C-73')])
def test_invoice_document_title_outweighs_embedded_reference(title,reference):
    _,lines=invoice(title=title,references=(reference,));r=read(lines)
    assert r.classification=='INVOICE' and r.fields
    assert field(r,'unit_price').value=='1000.00'


@pytest.mark.parametrize('title',['PURCHASE ORDER','DELIVERY NOTE','GOODS RECEIPT','STATEMENT OF ACCOUNT'])
def test_supporting_document_with_invoice_reference(title):
    _,lines=document([[[token(title,40,750)],[token('Invoice Reference: INV-123',40,720)],[token('Document Ref: D-73',40,690)]]])
    r=read(lines);assert r.classification=='SUPPORTING_DOCUMENT' and not r.fields


def test_conflicting_document_titles_remain_unknown():
    _,lines=document([[[token('PURCHASE ORDER',40,750)],[token('INVOICE',40,720)],[token('Reference: X-73',40,690)]]])
    r=read(lines);assert r.classification=='UNKNOWN' and r.outcome=='NEEDS_REVIEW' and not r.fields


@pytest.mark.parametrize('label,value',[
 ('Discount','10.00'),('Round Off','-0.50'),('Freight','100.00'),('CGST','90.00'),
 ('SGST','90.00'),('Grand Total','2,000.00'),('Subtotal','2,000.00'),('Amount Payable','2,000.00')])
def test_sparse_summary_is_not_a_purchased_line(label,value):
    _,lines=invoice(summary=(label,value));r=read(lines)
    assert {f.line for f in r.fields if f.line is not None}=={1}
    assert field(r,'description').value=='Office paper'


@pytest.mark.parametrize('description',['Discounted office chair','Freight service','Discount','Freight'])
def test_structured_product_is_not_dropped_by_summary_vocabulary(description):
    _,lines=document([heading()+[header(),item(desc=description),[token('Grand Total: 2,000.00',40,520)]]])
    r=read(lines);assert field(r,'description').value==description and field(r,'total').value=='2000.00'


@pytest.mark.parametrize('continuation',['A4 80gsm office stock','10mm cable assembly','Model X200 replacement part',
 '500ml bottle','Paper 75 GSM white','HSN 48025690 / white, packed'])
def test_alphanumeric_description_continuation_keeps_both_anchors(continuation):
    _,lines=invoice(wrap=continuation);r=read(lines)
    d=field(r,'description')
    assert d.value=='Office paper '+continuation
    assert len(d.evidence)==2 and continuation in d.evidence[-1].text
    assert {f.line for f in r.fields if f.line is not None}=={1}


def test_numeric_description_with_financial_cells_is_a_new_item():
    _,lines=document([heading()+[header(),item(),item(550,desc='10mm cable assembly'),[token('Total: 4,000.00',40,500)]]])
    r=read(lines);assert field(r,'description',2).value=='10mm cable assembly' and field(r,'total',2).value=='2000.00'


def test_ambiguous_continuation_is_retained_for_review():
    rows=heading()+[header(),item(),[token('Model X200 replacement part',250,556)],[token('Total: 2,000.00',40,510)]]
    _,lines=document([rows]);r=read(lines)
    assert r.outcome=='NEEDS_REVIEW'
    assert any('Model X200' in (f.raw or '') and f.status in ('NEEDS_REVIEW','AMBIGUOUS') and f.evidence for f in r.fields if f.line)


def test_repeated_header_and_supported_page_break_continuation():
    first=heading()+[header(100),item(70)]
    second=[header(750),[token('A4 80gsm office stock',45,724)],item(690,desc='New office stock'),[token('Total: 4,000.00',40,650)]]
    _,lines=document([first,second]);r=read(lines)
    d=field(r,'description')
    assert d.value=='Office paper A4 80gsm office stock'
    assert {e.page for e in d.evidence}=={1,2}
    assert field(r,'description',2).value=='New office stock'


def test_unmeasured_columns_never_assert_financial_values():
    _,lines=invoice()
    source=[TextLine(l.page,l.text,l.box) for l in lines]
    r=read(source)
    assert r.outcome=='NEEDS_REVIEW'
    assert all(f.value is None for f in r.fields if f.line and f.name in ('quantity','unit_price','total'))
    assert field(r,'description').raw and field(r,'description').evidence


def test_missing_printed_line_total_is_explicit_review():
    rows=heading()+[header(),item(),item(550,desc='Paper stock')[:-1],[token('Grand Total: 2,000.00',40,510)]]
    _,lines=document([rows]);r=read(lines)
    total=field(r,'total',2)
    assert total.status=='NEEDS_REVIEW' and total.value is None and total.evidence
    assert r.outcome=='NEEDS_REVIEW'


def test_layout_line_bound_returns_review_without_partial_candidates():
    pages=[(heading() if page==0 else [])+[header()]+
        [item(578-index*24) for index in range(20 if page<10 else 1)] for page in range(11)]
    _,lines=document(pages);r=read(lines)
    assert r.code=='RESOURCE_LIMIT' and r.outcome=='NEEDS_REVIEW' and not r.fields


@pytest.mark.parametrize('case',SPARSE_CASES)
def test_sparse_financial_slots_never_slide_numeric_description(case):
    _,source,expected=sparse_invoice(case);r=read(source);n=expected['line']
    assert r.outcome=='NEEDS_REVIEW'
    if expected['ambiguous']:
        assert field(r,'unit_price',n).value is None
        assert field(r,'unit_price',n).status in ('AMBIGUOUS','NEEDS_REVIEW','MISSING')
        assert any('75' in e.text for f in r.fields if f.line==n for e in f.evidence)
    else:
        assert field(r,'description',n).value==expected['description']
        for name in ('quantity','unit_price','total'):
            f=field(r,name,n)
            assert f.value==expected[name],(name,f)
            if expected[name] is None:assert f.status in ('MISSING','NEEDS_REVIEW','AMBIGUOUS')
            else:assert f.status=='EXTRACTED' and f.evidence


def test_calibration_separators_cannot_intersect_header_boxes():
    from app.understanding.layout import header as table_header,calibrate
    _,source,_=sparse_invoice()
    h=next(l for l in source if table_header(l) is not None)
    layout=table_header(h);calibrate(layout,[l for l in source if l.box[1]>h.box[3]])
    assert not layout.calibrated  # Four cells are not proof of four populated slots.
    for (lo,hi),left,right in zip(layout.intervals,layout.columns,layout.columns[1:]):
        assert left.box[2]<lo<=hi<right.box[0]


@pytest.mark.parametrize('mode,font,label,scale',BOUNDARY_CASES)
def test_boundary_number_needs_meaningful_membership(mode,font,label,scale):
    _,lines=boundary_invoice(mode,font,label,scale);r=read(lines)
    assert field(r,'unit_price').value=='1000.00' and field(r,'total').value=='2000.00'
    if mode=='inside':
        assert field(r,'quantity').value=='200' and field(r,'quantity').status=='EXTRACTED'
        assert field(r,'description').value=='Model'
    else:
        assert field(r,'quantity').value is None and r.outcome=='NEEDS_REVIEW'
        if mode in ('sliver','description','touch'):assert field(r,'description').value=='Model 200'
        assert any('200' in e.text for f in r.fields if f.line for e in f.evidence)


@pytest.mark.parametrize('phrase,name',HEADER_CASES)
def test_recognized_header_owns_every_phrase_token(phrase,name):
    from app.understanding.layout import header as table_header,union,calibrate
    _,lines=phrase_invoice(phrase);h=next(l for l in lines if table_header(l))
    layout=table_header(h);assert not layout.uncertain
    column=next(c for c in layout.columns if c.name==name)
    wanted=set(phrase.split());bounds=[box for text,box in h.words if text in wanted]
    assert column.box==union(bounds)
    original=list(layout.intervals)
    calibrate(layout,[l for l in lines if l.box[1]>h.box[3]])
    assert not layout.uncertain
    assert all(lo>=a and hi<=b for (lo,hi),(a,b) in zip(layout.intervals,original))
    for lo,hi in layout.intervals:
        assert lo<hi
        assert not any(lo<box[2] and hi>box[0] for text,box in h.words)
    r=read(lines)
    expected={'description':'Office paper','quantity':'2','unit_price':'1000.00','total':'2000.00',
        'tax':'2000.00','taxable_value':'2000.00','hsn_sac':'480256'}[name]
    assert field(r,name).value==expected


def test_unrecognized_header_prefix_has_no_forced_separator():
    from app.understanding.layout import header as table_header
    rows=heading()+[[token(t,x,600) for t,x in [('Description',40),('Qty',300),('Rate',400),('Extended Amount',500)]],
        item(),[token('Grand Total: 2,000.00',40,520)]]
    _,lines=document([rows]);layout=next(table_header(l) for l in lines if table_header(l))
    assert layout.uncertain and not layout.intervals
    r=read(lines);assert r.outcome=='NEEDS_REVIEW'
    assert all(f.value is None for f in r.fields if f.line and f.name in ('quantity','unit_price','total'))


def test_separate_tax_and_amount_columns_do_not_merge_across_large_gap():
    from app.understanding.layout import header as table_header
    _,lines=document([[[token(t,x,600) for t,x in [('Description',40),('Qty',250),('Rate',350),('Tax',440),('Amount',530)]]]])
    layout=table_header(lines[0]);assert not layout.uncertain
    assert [c.name for c in layout.columns]==['description','quantity','unit_price','tax','total']


def test_header_phrase_requires_shared_baseline():
    from dataclasses import replace
    from app.understanding.layout import header as table_header
    _,lines=phrase_invoice('Line Amount');h=next(l for l in lines if table_header(l))
    shifted=tuple((t,(b[0],b[1]+.04,b[2],b[3]+.04) if t=='Line' else b) for t,b in h.words)
    layout=table_header(replace(h,words=shifted))
    assert layout.uncertain and not layout.intervals
