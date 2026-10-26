"""Generated synthetic documents only; no customer files or binary artifacts."""
from io import BytesIO
from PIL import Image,ImageDraw,ImageFont
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject,NameObject,DecodedStreamObject

TEXT=('TAX INVOICE','Supplier: Example Supplies Ltd','Supplier GSTIN: 24ABCDE1234F1Z5',
 'Buyer: Example Buyer Ltd','Invoice Number: INV-123','Invoice Date: 2026-10-25','Currency: INR',
 'Description                 Qty    Rate    Amount','Office paper                 2      100     200',
 'Total: 200.00')


def pdf(pages=(TEXT,),*,scanned=False):
    if scanned:
        images=[image(lines) for lines in pages];out=BytesIO();images[0].save(out,format='PDF',save_all=True,append_images=images[1:]);return out.getvalue()
    writer=PdfWriter()
    for lines in pages:
        page=writer.add_blank_page(612,792)
        font=DictionaryObject({NameObject('/Type'):NameObject('/Font'),NameObject('/Subtype'):NameObject('/Type1'),NameObject('/BaseFont'):NameObject('/Courier')})
        page[NameObject('/Resources')]=DictionaryObject({NameObject('/Font'):DictionaryObject({NameObject('/F1'):writer._add_object(font)})})
        commands=['BT /F1 11 Tf 40 740 Td 20 TL']
        for i,line in enumerate(lines):
            if i:commands.append('T*')
            commands.append('('+line.replace('\\','\\\\').replace('(','\\(').replace(')','\\)')+') Tj')
        commands.append('ET');stream=DecodedStreamObject();stream.set_data('\n'.join(commands).encode('ascii'))
        page[NameObject('/Contents')]=writer._add_object(stream)
    out=BytesIO();writer.write(out);return out.getvalue()


def image(lines=TEXT):
    im=Image.new('RGB',(1400,1100),'white');draw=ImageDraw.Draw(im)
    try:font=ImageFont.truetype('C:/Windows/Fonts/consola.ttf',30)
    except OSError:font=ImageFont.truetype('DejaVuSansMono.ttf',30)
    for i,line in enumerate(lines):draw.text((60,50+i*65),line,font=font,fill='black')
    return im


def raster(im=None,*,format='PNG'):
    out=BytesIO();(im or image()).save(out,format=format);return out.getvalue()
