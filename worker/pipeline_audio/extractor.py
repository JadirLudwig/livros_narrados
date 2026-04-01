import pdfplumber
import ebooklib
from ebooklib import epub
import html2text
import os
import fitz  # PyMuPDF
from PIL import Image
import io

def extract_pdf_content(pdf_path: str, output_dir: str):
    """
    Extrai texto página a página de um PDF e salva a primeira como capa.
    """
    pages_content = []
    
    # 1. Extrair Capa (Página 1)
    doc = fitz.open(pdf_path)
    if len(doc) > 0:
        page = doc[0]
        pix = page.get_pixmap(dpi=150)
        capa_path = os.path.join(output_dir, "capa_base.jpg")
        img = Image.open(io.BytesIO(pix.tobytes()))
        img.convert('RGB').save(capa_path, "JPEG", quality=90)
    doc.close()

    # 2. Extrair Texto
    with pdfplumber.open(pdf_path) as pdf:
        for i, page in enumerate(pdf.pages):
            text = page.extract_text(x_tolerance=3, y_tolerance=3)
            if text:
                pages_content.append({
                    "page": i + 1,
                    "text": text
                })
                
    return pages_content

def extract_epub_content(epub_path: str, output_dir: str):
    """
    Extrai texto e tenta localizar a capa de um EPUB.
    """
    book = epub.read_epub(epub_path)
    pages_content = []
    
    # 1. Tentar Extrair Capa
    # EPUBs guardam capas de jeitos variados, buscando por itens com 'cover' no ID ou nome
    capa_path = os.path.join(output_dir, "capa_base.jpg")
    cover_item = None
    for item in book.get_items():
        if item.get_type() == ebooklib.ITEM_IMAGE and ('cover' in item.get_id().lower() or 'cover' in item.get_name().lower()):
            cover_item = item
            break
    
    if cover_item:
        img = Image.open(io.BytesIO(cover_item.get_content()))
        img.convert('RGB').save(capa_path, "JPEG", quality=90)
    
    # 2. Extrair Texto (convertendo HTML para texto limpo)
    h = html2text.HTML2Text()
    h.ignore_links = True
    h.ignore_images = True
    h.ignore_emphasis = True
    
    page_num = 1
    for item in book.get_items():
        if item.get_type() == ebooklib.ITEM_DOCUMENT:
            content = item.get_content().decode('utf-8')
            text = h.handle(content)
            if text.strip():
                pages_content.append({
                    "page": page_num,
                    "text": text
                })
                page_num += 1
                
    return pages_content
