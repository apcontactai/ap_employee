"""Synthetic positioned invoice layouts; shared geometry and genuine PDFs."""
from io import BytesIO
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject,NameObject,DecodedStreamObject
from app.understanding.extraction import TextLine

WIDTH,HEIGHT=612,792
FONT=11


def token(text,x,y,align='left',*,font=FONT):
    if align=='right':x-=len(text)*font*.6
    elif align=='center':x-=len(text)*font*.3
    return text,x,y


def document(pages,*,font=FONT,width=WIDTH,height=HEIGHT):
    """Return source bytes and geometry for exactly the same synthetic content."""
    writer=PdfWriter();lines=[]
    for number,rows in enumerate(pages,1):
        page=writer.add_blank_page(width,height)
        font_object=DictionaryObject({NameObject('/Type'):NameObject('/Font'),NameObject('/Subtype'):NameObject('/Type1'),NameObject('/BaseFont'):NameObject('/Courier')})
        page[NameObject('/Resources')]=DictionaryObject({NameObject('/Font'):DictionaryObject({NameObject('/F1'):writer._add_object(font_object)})})
        commands=[f'BT /F1 {font:g} Tf']
        for row in rows:
            words=[]
            for text,x,y in row:
                commands.append(f'1 0 0 1 {x:.3f} {y:.3f} Tm ('+text.replace('\\','\\\\').replace('(','\\(').replace(')','\\)')+') Tj')
                cursor=x
                for word in text.split(' '):
                    if word:
                        box=(cursor/width,(height-y-font)/height,(cursor+len(word)*font*.6)/width,(height-y)/height)
                        words.append((word,box))
                    cursor+=(len(word)+1)*font*.6
            if not words:continue
            words.sort(key=lambda w:w[1][0])
            box=(min(b[0] for t,b in words),min(b[1] for t,b in words),max(b[2] for t,b in words),max(b[3] for t,b in words))
            lines.append(TextLine(number,' '.join(t for t,b in words),box,words=tuple(words)))
        commands.append('ET');stream=DecodedStreamObject();stream.set_data('\n'.join(commands).encode('ascii'))
        page[NameObject('/Contents')]=writer._add_object(stream)
    out=BytesIO();writer.write(out);return out.getvalue(),lines


def heading(title='TAX INVOICE',references=()):
    values=(title,'Supplier: Example Supplies Ltd','Invoice Number: INV-123','Invoice Date: 2026-10-25',
        'Supplier GSTIN: 24ABCDE1234F1Z5',*references)
    return [[token(t,40,750-i*18)] for i,t in enumerate(values)]


def header(y=600,*,narrow=False):
    positions=(40,220,340,480) if narrow else (40,300,400,520)
    return [token(t,x,y) for t,x in zip(('Description','Qty','Rate','Amount'),positions)]


def item(y=578,*,rate='1,000.00',amount='2,000.00',desc='Office paper',narrow=False):
    right=(240,365,540) if narrow else (320,430,580)
    return [token(desc,40,y),token('2',right[0],y,'right'),token(rate,right[1],y,'right'),token(amount,right[2],y,'right')]


def invoice(*,rates=('1,000.00',),narrow=False,summary=None,wrap=None,title='TAX INVOICE',references=()):
    rows=heading(title,references);rows.append(header(narrow=narrow))
    for index,rate in enumerate(rates):rows.append(item(578-index*24,rate=rate,amount=rate,narrow=narrow))
    y=578-len(rates)*24
    if wrap:rows.append([token(wrap,45,y+10)])
    if summary:rows.append([token(summary[0],40,y-14),token(summary[1],580,y-14,'right')])
    rows.append([token('Grand Total: 2,000.00',40,y-42)])
    return document([rows])


SPARSE_CASES=('missing_rate','missing_quantity','missing_amount','near_description_boundary',
    'numeric_description_tokens','narrow_columns','unequal_headers','mixed_widths',
    'after_complete_row','overlapping_cells','unanchored_gap_number','calibrated_unanchored_rate','unequal_adjacent_headers')


def sparse_invoice(case='missing_rate'):
    """Printed slot intent is explicit; no arithmetic constructs expected values."""
    names=('Description','Qty','Rate','Amount');positions=(40,300,400,520)
    right=(320,430,580);description=[('Paper',40),('75',240)]
    quantity,price,total='2',None,'2,000.00'
    if case=='missing_quantity':quantity,price=None,'1,000.00'
    elif case=='missing_amount':price,total='1,000.00',None
    elif case=='near_description_boundary':description=[('Paper',40),('75',283)]
    elif case=='numeric_description_tokens':description=[('Model',40),('200',110),('Grade',160),('304',230)]
    elif case=='narrow_columns':positions=(40,220,300,420);right=(240,330,480);description=[('Paper',40),('75',180)]
    elif case=='unequal_headers':names=('Description','Quantity','Unit Price','Line Total');positions=(40,300,410,530);right=(350,460,600)
    elif case=='unequal_adjacent_headers':names=('Description','HSN','Quantity','Unit Price','Line Total');positions=(40,260,300,410,530);right=(306.6,460,600)
    elif case=='mixed_widths':quantity,price,total=None,'12,345.67','9.00'
    elif case=='overlapping_cells':price='1,000.00';right=(320,330,580)
    elif case=='calibrated_unanchored_rate':price='2';right=(320,458.2,580)
    elif case not in SPARSE_CASES:raise ValueError('UNKNOWN_LAYOUT_FIXTURE')
    calibrated=case in ('after_complete_row','calibrated_unanchored_rate')
    y=550 if calibrated else 578
    rows=heading()+[[token(t,x,600) for t,x in zip(names,positions)]]
    if calibrated:rows.append(item())
    row=[token(t,x,y) for t,x in description]
    if case=='unequal_adjacent_headers':row.append(token('48',260,y))
    row.extend(token(value,x,y,'right') for value,x in zip((quantity,price,total),right) if value is not None)
    if case=='unanchored_gap_number':row.append(token('99',350,y))
    rows.extend([row,[token('Grand Total: 2,000.00',40,500)]])
    data,lines=document([rows])
    expected=dict(description=' '.join(t for t,x in description),quantity=quantity,
        unit_price=price.replace(',','') if price else None,total=total.replace(',','') if total else None,
        line=2 if calibrated else 1,
        ambiguous=case in ('overlapping_cells','unanchored_gap_number','calibrated_unanchored_rate'))
    return data,lines,expected


BOUNDARY_CASES=(('sliver',11,'Qty',1),('description',11,'Qty',1),('touch',11,'Qty',1),
    ('center_boundary',11,'Qty',1),('inside',11,'Qty',1),('right_sliver',11,'Qty',1),
    ('sliver',8,'Qty',1),('sliver',16,'Qty',1),('sliver',11,'Quantity',1),
    ('inside',8,'Quantity',1),('inside',16,'Quantity',1),('sliver',11,'Qty',.75),('sliver',11,'Qty',1.5))


def boundary_invoice(mode='sliver',font=11,label='Qty',scale=1):
    qx=300 if label=='Qty' else 240
    label_width=len(label)*font*.6;cell_width=3*font*.6
    x={'sliver':qx-cell_width+.25*font,'description':qx-60,'touch':qx-cell_width,
        'center_boundary':qx-cell_width/2+.05*font,'inside':qx+.65*label_width-cell_width/2,
        'right_sliver':qx+label_width-.15*font}[mode]
    rows=heading()+[[token(t,p,600,font=font) for t,p in zip(('Description',label,'Rate','Amount'),(40,qx,400,520))],
        [token('Model',40,578),token('200',x,578),
         token('1,000.00',400+4*font*.6+.4*font,578,'right',font=font),
         token('2,000.00',520+6*font*.6+1.5*font,578,'right',font=font)],
        [token('Grand Total: 2,000.00',40,520)]]
    rows=[[(text,x*scale,y*scale) for text,x,y in row] for row in rows]
    return document([rows],font=font*scale,width=WIDTH*scale,height=HEIGHT*scale)


HEADER_CASES=(('Line Amount','total'),('Unit Price','unit_price'),('Unit Rate','unit_price'),
    ('Tax Amount','tax'),('Net Amount','taxable_value'),('Gross Amount','total'),('Line Total','total'),
    ('Item Description','description'),('HSN Code','hsn_sac'),('SAC Code','hsn_sac'),
    ('Rate','unit_price'),('Amount','total'),('Quantity','quantity'),('Qty','quantity'))


def phrase_invoice(phrase):
    names=['Description','Quantity','Unit Price','Line Amount'];positions=[40,260,350,450]
    values=['Office paper','2','1,000.00','2,000.00'];right=[None,300,420,550]
    if phrase in ('HSN Code','SAC Code'):
        names=['Description',phrase,'Quantity','Unit Price','Line Amount'];positions=[40,200,290,380,500]
        values=['Office paper','480256','2','1,000.00','2,000.00'];right=[None,250,330,450,590]
    elif phrase=='Item Description':names[0]=phrase
    elif phrase in ('Quantity','Qty'):
        names[1]=phrase
        if phrase=='Qty':right[1]=positions[1]+len(phrase)*FONT*.6+.2*FONT
    elif phrase in ('Unit Price','Unit Rate','Rate'):
        names[2]=phrase
        if phrase=='Rate':right[2]=positions[2]+len(phrase)*FONT*.6+.4*FONT
    else:
        names[3]=phrase
        if phrase=='Amount':right[3]=positions[3]+len(phrase)*FONT*.6+1.5*FONT
    rows=heading()+[[token(t,x,600) for t,x in zip(names,positions)],
        [token(value,r if r is not None else x,578,'right' if r is not None else 'left')
            for value,x,r in zip(values,positions,right)],
        [token('Grand Total: 2,000.00',40,520)]]
    return document([rows])
