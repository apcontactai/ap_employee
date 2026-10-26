"""Bounded spatial table interpretation, with no financial inference.

Reading coordinates are the provider's upright page frame. Evidence continues
to use the unchanged source-page coordinates on TextLine. Separators must fit
both the header anchors and observed complete rows; uncertain cells are withheld.
"""
import math
import re
from dataclasses import dataclass,replace
from statistics import median
from app.understanding.contract import Candidate,LINES
from app.understanding.normalization import MONEY,normalize

COLUMNS={'description':r'description|particulars|product|item','quantity':r'qty|quantity',
 'unit':'unit|uom','unit_price':'rate|price','taxable_value':'taxable|base','tax_rate':'tax%|gst%',
 'tax':'tax','total':'amount|total','hsn_sac':'hsn|sac','discount':'discount|disc',
 'item_reference':'code|sku','_number':r'sl\.?|sr\.?|s\.no\.?|no\.'}
PHRASES={'unit price':'unit_price','unit rate':'unit_price','tax rate':'tax_rate','gst rate':'tax_rate',
 'tax amount':'tax','line total':'total','line amount':'total','net amount':'taxable_value','gross amount':'total',
 'taxable value':'taxable_value','taxable amount':'taxable_value','base amount':'taxable_value',
 'item description':'description','hsn code':'hsn_sac','sac code':'hsn_sac',
 'item code':'item_reference','item reference':'item_reference','item no.':'_number'}
SUMMARY=r'(?:sub\s*total|discount|round\s*off|rounding|freight|shipping|packing|tax(?:\s+amount)?|cgst|sgst|igst|cess|grand\s+total|total(?:\s+amount)?|amount\s+payable|balance\s+due|amount\s+due)'
SUMMARY_ROW=re.compile(r'^\s*('+SUMMARY+r')(?:\s*@?\s*\d+(?:\.\d+)?\s*%)?\s*[:=]?\s+((?:INR\s*|Rs\.?\s*|\u20b9\s*)?[+-]?\d[\d,]*(?:\.\d+)?)\s*$',re.I)
TERMINAL=re.compile(r'^(?:grand\s+total|total(?:\s+amount)?|amount\s+payable|balance\s+due|amount\s+due)$',re.I)
FOOTER=re.compile(r'^\s*(?:payment\s+terms|bank\s+details|terms(?:\s+and\s+conditions)?|notes?|remarks?|thank\s+you)\b',re.I)


def flow(line):return line.flow_box or line.box
def union(boxes):
    return min(b[0] for b in boxes),min(b[1] for b in boxes),max(b[2] for b in boxes),max(b[3] for b in boxes)
def y_overlap(a,b):return max(0,min(a[3],b[3])-max(a[1],b[1]))/max(.00001,min(a[3]-a[1],b[3]-b[1]))


@dataclass(frozen=True)
class Word:
    text:str
    box:tuple
    score:float


@dataclass(frozen=True)
class Cell:
    text:str
    box:tuple
    score:float


@dataclass(frozen=True)
class Column:
    name:str
    box:tuple
    @property
    def center(self):return (self.box[0]+self.box[2])/2


@dataclass
class Layout:
    columns:list
    source:object
    trusted:bool
    intervals:list
    calibrated:bool=False
    uncertain:bool=False


def words(line):
    if line.words:
        return [Word(t,b,line.word_scores[i] if i<len(line.word_scores) else line.score)
            for i,(t,b) in enumerate(line.words)]
    # These positions identify header names only. Never treat inferred token
    # positions as measured financial cell geometry.
    box=flow(line);length=max(1,len(line.text))
    return [Word(m[0],(box[0]+m.start()/length*(box[2]-box[0]),box[1],
        box[0]+m.end()/length*(box[2]-box[0]),box[3]),line.score) for m in re.finditer(r'\S+',line.text)]


def header(line):
    tokens=words(line);found=[];index=0;recognized=0
    if any(re.fullmatch(r'[+-]?\d[\d,.]*',w.text) for w in tokens):return None
    while index<len(tokens):
        w=tokens[index]
        if index+1<len(tokens):
            other=tokens[index+1];phrase=(w.text+' '+other.text).lower()
            character=max((w.box[2]-w.box[0])/max(1,len(w.text)),
                (other.box[2]-other.box[0])/max(1,len(other.text)))
            if (phrase in PHRASES and y_overlap(w.box,other.box)>=.6
                    and 0<=other.box[0]-w.box[2]<=2.5*character):
                found.append(Column(PHRASES[phrase],union((w.box,other.box))));index+=2;recognized+=2;continue
        for name,pattern in COLUMNS.items():
            if re.fullmatch(pattern,w.text.strip(' :'),re.I):
                found.append(Column(name,w.box));recognized+=1;break
        index+=1
    if len(found)<3 or not any(c.name=='description' for c in found) or recognized<.6*len(tokens):return None
    found.sort(key=lambda c:c.center)
    trusted=bool(line.words)
    # A partially understood header must not hide an occupied prefix token.
    invalid=(recognized!=len(tokens) or len(found)>13 or len({c.name for c in found})!=len(found)
        or any(a.box[2]>b.box[0]+.001 for a,b in zip(found,found[1:])))
    # Every legal separator lies in empty space, never through a header label.
    intervals=[(a.box[2]+.001,b.box[0]-.001) for a,b in zip(found,found[1:])]
    invalid|=any(lo>=hi for lo,hi in intervals)
    if invalid:intervals=[]  # No forced separator for contradictory/partial headers.
    return Layout(found,line,trusted,intervals,uncertain=invalid)


def spatial_rows(lines):
    """Join provider fragments sharing a visual row, never adjacent Y rows."""
    ordered=sorted(lines,key=lambda l:(l.page,flow(l)[1],flow(l)[0]))
    grouped=[]
    for line in ordered:
        if (grouped and line.page==grouped[-1][0].page and line.words
                and all(x.words for x in grouped[-1]) and y_overlap(flow(line),flow(grouped[-1][0]))>=.6):
            grouped[-1].append(line)
        else:grouped.append([line])
    for group in grouped:
        if len(group)==1:yield group[0];continue
        tokens=sorted((w for l in group for w in words(l)),key=lambda w:w.box[0])
        yield replace(group[0],text=' '.join(w.text for w in tokens),box=union([l.box for l in group]),
            flow_box=union([flow(l) for l in group]),words=tuple((w.text,w.box) for w in tokens),word_scores=tuple(w.score for w in tokens))


def cells(line,layout=None):
    if not line.words:return [Cell(line.text,flow(line),line.score)],False
    tokens=sorted(words(line),key=lambda w:w.box[0])
    if not tokens:return [],False
    invalid=any(not all(math.isfinite(v) for v in w.box) or w.box[0]>=w.box[2]
        or w.box[1]>=w.box[3] for w in tokens)
    invalid|=any(y_overlap(tokens[0].box,w.box)<.5 for w in tokens)
    invalid|=any(a.box[2]>b.box[0]+.001 for a,b in zip(tokens,tokens[1:]))
    character=median((w.box[2]-w.box[0])/max(1,len(w.text)) for w in tokens)
    groups=[];previous_slot=None
    for w in tokens:
        slot=None
        if layout is not None and layout.trusted and not layout.uncertain:
            matches=[c.name for c in layout.columns if header_agrees(layout,c,Cell(w.text,w.box,w.score))]
            if len(matches)==1:slot=matches[0]
        # A small printed space can separate two columns. Do not concatenate
        # tokens independently anchored to different measured header regions.
        separate=slot is not None and previous_slot is not None and slot!=previous_slot
        if groups and not separate and 0<=w.box[0]-groups[-1][-1].box[2]<=min(.025,character*1.8):groups[-1].append(w)
        else:groups.append([w])
        previous_slot=slot
    return [Cell(' '.join(w.text for w in g),union([w.box for w in g]),min(w.score for w in g)) for g in groups],invalid


def summary(line):
    m=SUMMARY_ROW.fullmatch(line.text)
    if m and normalize('total',m[2])[1]=='EXTRACTED':return m[1].lower()
    return None


def semantic(name,value):
    if name in MONEY:return normalize(name,value)[1]=='EXTRACTED'
    if name=='_number':return bool(re.fullmatch(r'\d+[.)]?',value))
    return bool(value.strip())


def description_region(layout):
    index=next(i for i,c in enumerate(layout.columns) if c.name=='description')
    return (layout.columns[index-1].box[2]+.001 if index else 0,
        layout.columns[index+1].box[0]-.001 if index+1<len(layout.columns) else 1)


def inside(cell,region):return region[0]<=cell.box[0] and cell.box[2]<=region[1]


def header_agrees(layout,column,cell):
    """Measured header geometry is a ceiling on calibration, not its input guess.

    A nearby right edge alone is insufficient: a cell must also occupy/align
    with the header's span and remain outside neighboring occupied headers.
    Numeric text wholly in the description region cannot fill a financial hole.
    """
    index=layout.columns.index(column)
    if column.name=='description':return inside(cell,description_region(layout))
    if not semantic(column.name,cell.text):return False
    if inside(cell,description_region(layout)):return False
    envelope=(layout.columns[index-1].box[2]+.001 if index else 0,
        layout.columns[index+1].box[0]-.001 if index+1<len(layout.columns) else 1)
    if not inside(cell,envelope):return False
    width=cell.box[2]-cell.box[0];header_width=column.box[2]-column.box[0]
    minimum=min(width,header_width);center=(cell.box[0]+cell.box[2])/2
    overlap=max(0,min(cell.box[2],column.box[2])-max(cell.box[0],column.box[0]))
    margin=.1*minimum
    # Ratios scale with glyphs/columns. A tiny endpoint intersection is never
    # ownership. The description-facing edge also needs a center margin;
    # meaningful occupancy near the right edge supports ordinary alignment.
    if column.box[0]+margin<=center<=column.box[2] and overlap>=.5*minimum:return True
    # A wide right-aligned value may start left of a short label, but its right
    # edge must actually align and substantially cover that label.
    if abs(cell.box[2]-column.box[2])<=.25*minimum and overlap>=.5*minimum:return True
    distance=abs(cell.box[2]-column.box[2])
    if any(abs(cell.box[2]-other.box[2])<=distance+.001 for other in layout.columns if other!=column):return False
    # Short right-aligned values may extend beyond a label on its right. This
    # bounded case still needs overlap and cannot rescue a left-side sliver
    # with a stronger competing description-region attribution.
    return (column.box[2]<center<=column.box[2]+.5*minimum
        and overlap>=.15*minimum)


def calibrate(layout,body):
    if not layout.trusted or layout.uncertain:return
    intervals=list(layout.intervals)
    for line in body:
        if summary(line) or FOOTER.match(line.text):continue
        data,bad=cells(line,layout)
        # Count and numeric syntax do not establish populated slots. Require
        # independent header agreement before any positional refinement.
        if bad or len(data)!=len(layout.columns) or not all(header_agrees(layout,c,v) for c,v in zip(layout.columns,data)):continue
        candidate=[(max(lo,a.box[2]+.001),min(hi,b.box[0]-.001))
            for (lo,hi),a,b in zip(layout.intervals,data,data[1:])]
        if any(lo>=hi for lo,hi in candidate):continue
        combined=[(max(a,c),min(b,d)) for (a,b),(c,d) in zip(intervals,candidate)]
        if any(lo>=hi for lo,hi in combined):layout.uncertain=True;return
        intervals=combined;layout.calibrated=True
    layout.intervals=intervals


def assign(layout,line):
    data,bad=cells(line,layout);mapped={c.name:[] for c in layout.columns};uncertain=set()
    if bad or layout.uncertain or not layout.trusted:return data,mapped,set(mapped),True
    cuts=[(lo+hi)/2 for lo,hi in layout.intervals]
    regions=list(zip([0,*cuts],[*cuts,1]))
    for cell in data:
        if inside(cell,description_region(layout)):
            mapped['description'].append(cell);continue
        desc_index=next(i for i,c in enumerate(layout.columns) if c.name=='description')
        if mapped['description'] and desc_index+1<len(layout.columns):
            neighbor=layout.columns[desc_index+1]
            left,right=description_region(layout)
            share=max(0,min(right,cell.box[2])-max(left,cell.box[0]))/(cell.box[2]-cell.box[0])
            if (share>=.5 and (cell.box[0]+cell.box[2])/2<neighbor.box[0]
                    and not any(header_agrees(layout,c,cell) for c in layout.columns if c.name!='description')):
                mapped['description'].append(cell);uncertain.add(neighbor.name);continue
        eligible=[c.name for c,(left,right) in zip(layout.columns,regions)
            if cell.box[0]>=left-.001 and cell.box[2]<=right+.001]
        if len(eligible)==1:
            name=eligible[0]
            # Revalidate every financial cell, including after calibration.
            nearest=min(layout.columns,key=lambda c:abs(cell.box[2]-c.box[2])).name
            column=next(c for c in layout.columns if c.name==name)
            if name in MONEY and not header_agrees(layout,column,cell):
                uncertain.add(name);uncertain.add(nearest)
            else:mapped[name].append(cell)
        else:
            uncertain.update(c.name for c,(left,right) in zip(layout.columns,regions)
                if min(right,cell.box[2])>max(left,cell.box[0]))
    return data,mapped,uncertain,False


def table_fields(lines,observe,evidence_for):
    """Return complete candidate rows; unresolved text is explicit review data."""
    items=[];current=None;body=[];last=None;last_source=None;carry=False;overflow=False

    def unresolved(line):
        nonlocal last,last_source,overflow
        if len(items)>=200:overflow=True;return
        n=len(items)+1
        row={name:Candidate(name=name,line=n,status='MISSING') for name in LINES}
        row['description']=Candidate(name='description',line=n,status='NEEDS_REVIEW',raw=line.text[:400],evidence=(evidence_for(line),))
        for c in current.columns:
            if c.name in MONEY:
                row[c.name]=Candidate(name=c.name,line=n,status='AMBIGUOUS',raw=line.text[:400],evidence=(evidence_for(line),))
        items.append(row);last=None;last_source=None

    def append_description(line,value):
        nonlocal last_source
        old=last['description'];raw=((old.raw or '')+' '+value).strip()
        if len(raw)>400 or len(old.evidence)>=4:
            last['description']=old.model_copy(update=dict(status='NEEDS_REVIEW',value=None))
            unresolved(line);return
        status='EXTRACTED' if old.status=='EXTRACTED' and line.score>=.55 else 'NEEDS_REVIEW'
        last['description']=Candidate(name='description',line=old.line,status=status,raw=raw,
            value=normalize('description',raw)[0] if status=='EXTRACTED' else None,
            evidence=(*old.evidence,evidence_for(line)),confidence=min(old.confidence if old.confidence is not None else 1,line.score))
        last_source=line

    def flush():
        nonlocal body,last,last_source,carry,overflow
        if current is None:return
        calibrate(current,body)
        stopped=False;footer=False
        for position,line in enumerate(body):
            if overflow:break
            label=summary(line)
            if label:
                # Exact sparse labels are adjustments, not keyword-prefixed
                # products. Structured items such as Freight service retain all
                # their cells and do not match this whole-row summary grammar.
                nearby_total=any(TERMINAL.fullmatch(summary(next_line) or '') for next_line in body[position+1:position+4])
                if not items and not footer and not nearby_total:
                    unresolved(line);continue
                footer=True;last=None;last_source=None
                if TERMINAL.fullmatch(label):stopped=True
                continue
            if FOOTER.match(line.text):last=None;last_source=None;stopped=True;continue
            if stopped:continue
            data,mapped,ambiguous,bad=assign(current,line)
            if last is not None and current.trusted and not current.uncertain and not bad:
                # Description wrapping may use the available separator interval,
                # not just its arbitrary midpoint. A long description can extend
                # past the midpoint while still clearly preceding every measured
                # quantity/rate cell and the next header anchor.
                index=next(i for i,c in enumerate(current.columns) if c.name=='description')
                left=0 if index==0 else current.intervals[index-1][0]
                right=1 if index==len(current.intervals) else current.intervals[index][1]
                if (data and all(left<=c.box[0] and c.box[2]<=right for c in data)
                        and re.search(r'[A-Za-z]',line.text) and normalize('total',line.text)[1]!='EXTRACTED'):
                    mapped={c.name:[] for c in current.columns};mapped['description']=data;ambiguous=set();bad=False
            desc=mapped.get('description',[])
            finance=[v for name,values in mapped.items() if name in MONEY for v in values]
            has_row_number=bool(mapped.get('_number'))
            if desc and not finance and not ambiguous and not has_row_number:
                close=False
                if last is not None and last_source is not None:
                    before,after=flow(last_source),flow(line)
                    close=(line.page==last_source.page and 0<=after[1]-before[3]<=min(.05,max(.015,2*(before[3]-before[1]))))
                    close|=(carry and line.page==last_source.page+1 and before[3]>.7 and after[1]<.3)
                value=' '.join(c.text for c in desc)
                if close and re.search(r'[A-Za-z]',value) and not re.match(r'^\d+[.)]\s',value):
                    append_description(line,value);carry=False;continue
                unresolved(line);continue
            if bad or not desc or (not finance and ambiguous):unresolved(line);continue
            if len(items)>=200:overflow=True;break
            n=len(items)+1;result={}
            for name in LINES:
                if name in ambiguous:
                    result[name]=Candidate(name=name,line=n,status='AMBIGUOUS',raw=line.text[:400],evidence=(evidence_for(line),))
                else:
                    values=mapped.get(name,[])
                    source=replace(line,score=min((c.score for c in values),default=line.score))
                    result[name]=observe(name,[(' '.join(c.text for c in values),source)] if values else [],line=n)
            if 'total' in mapped and result['total'].status=='MISSING':
                result['total']=Candidate(name='total',line=n,status='NEEDS_REVIEW',evidence=(evidence_for(line),))
            items.append(result);last=result;last_source=line;carry=False
        body=[]

    for line in spatial_rows(lines):
        layout=header(line)
        if layout is not None:
            previous=current
            flush()
            carry=bool(previous and last_source is not None and line.page==last_source.page+1
                and [c.name for c in previous.columns]==[c.name for c in layout.columns])
            if not carry:last=None;last_source=None
            current=layout
        elif current is not None:body.append(line)
    flush()
    if overflow:return [],True
    return [f for row in items for f in row.values()],False
