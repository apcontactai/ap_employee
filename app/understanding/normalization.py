"""Conservative, reversible normalization. No totals/GST/accounting inference."""
import re
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation

MONEY={'subtotal','discount','freight','other_charges','taxable_value','cgst','sgst','igst','cess','rounding','tax','total','unit_price','quantity','tax_rate'}


def normalize(name, raw):
    value=' '.join(unicodedata.normalize('NFKC',raw).split())
    if not value:return None,'UNREADABLE'
    if name in MONEY:
        number=re.sub(r'^(?:INR|Rs\.?|\u20b9)\s*','',value,flags=re.I).rstrip('%').strip()
        if not re.fullmatch(r'[+-]?(?:\d+|\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})*,\d{3})(?:\.\d{1,6})?',number):return None,'AMBIGUOUS'
        try:
            n=Decimal(number.replace(',',''))
            if abs(n)>Decimal('9999999999999999.99'):return None,'NEEDS_REVIEW'
            return format(n,'f'),'EXTRACTED'
        except InvalidOperation:return None,'AMBIGUOUS'
    if name in ('invoice_date','due_date'):
        m=re.fullmatch(r'(\d{4})[-/](\d{1,2})[-/](\d{1,2})',value)
        if m:y,mo,d=map(int,m.groups())
        else:
            m=re.fullmatch(r'(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})',value)
            if not m:return None,'AMBIGUOUS'
            d,mo,y=map(int,m.groups())
            if d<=12 and mo<=12 and d!=mo:return None,'AMBIGUOUS'
        try:return date(y,mo,d).isoformat(),'EXTRACTED'
        except ValueError:return None,'AMBIGUOUS'
    if name in ('supplier_gstin','buyer_gstin'):
        value=re.sub(r'\s','',value).upper()
        return (value,'EXTRACTED') if re.fullmatch(r'\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]Z[A-Z0-9]',value) else (None,'NEEDS_REVIEW')
    if name=='currency':
        return ('INR','EXTRACTED') if value.upper() in ('INR','RS','RS.','\u20b9') else ((value.upper(),'EXTRACTED') if value.upper() in ('USD','EUR','GBP','AED') else (None,'AMBIGUOUS'))
    return value,'EXTRACTED'
