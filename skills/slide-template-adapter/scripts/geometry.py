"""Keep a whole slide at one scale. Target layouts and all original shape IDs are retained."""
import re, math, sys
from copy import deepcopy
sys.dont_write_bytecode=True
try:
    from pptx import Presentation
    from pptx.util import Pt
except ImportError as exc:
    raise RuntimeError("Install python-pptx to run this component. Missing module: " + str(exc.name)) from exc


def fit_dense(shape,force=False):
    if not shape.has_text_frame or not shape.text.strip():
        return
    f=shape.text_frame
    if len(shape.text)<240 and not force:
        return
    w=max(1,(shape.width-f.margin_left-f.margin_right)/12700-20)
    h=max(1,(shape.height-f.margin_top-f.margin_bottom)/12700)
    for pt in range(20 if not force else 13,9,-1):
        lines=sum(max(1,math.ceil(sum(1 if ord(ch)>255 else .54 for ch in p.text)*pt/w)) for p in f.paragraphs)
        if lines*pt*1.26+2*len(f.paragraphs)<h:
            break
    f.word_wrap=True
    for para in f.paragraphs:
        para.space_before=Pt(0);para.space_after=Pt(2);para.line_spacing=1.0
        if para.font.size is None or para.font.size>Pt(pt):
            para.font.size=Pt(pt)
        for run in para.runs:
            if run.font.size is not None and run.font.size>Pt(pt):
                run.font.size=Pt(pt)
    return pt


def clone(old, sl, sh, bounds, rebind):
    xml = deepcopy(sh._element)
    rebind(xml, old, sl)
    permitted = {ph.placeholder_format.idx for ph in sl.slide_layout.placeholders}
    if sh.is_placeholder and sh.placeholder_format.idx not in permitted:
        for node in xml.xpath(".//p:ph"):
            node.getparent().remove(node)
    sl.shapes._spTree.insert_element_before(xml,"p:extLst")
    result = sl.shapes[-1]
    if result.has_table:
        for cells, attr, extent in [(result.table.rows,"height",bounds[3]),
                                     (result.table.columns,"width",bounds[2])]:
            sizes = [getattr(cell,attr) for cell in cells]
            pos = 0
            for i,cell in enumerate(cells):
                end = round(sum(sizes[:i+1])*extent/sum(sizes))
                setattr(cell,attr,end-pos)
                pos = end
    result.left,result.top,result.width,result.height=bounds
    fit_dense(result)
    return result


def positions(prs, original, slide, items):
    scale = min(prs.slide_width/original.slide_width,prs.slide_height/original.slide_height)
    x=(prs.slide_width-original.slide_width*scale)/2
    y=(prs.slide_height-original.slide_height*scale)/2
    for obj in list(slide.shapes):
        if obj.is_placeholder:
            slide.shapes._spTree.remove(obj._element)
    return {s.shape_id:(None,[round(x+scale*s.left),round(y+scale*s.top),
                              round(scale*s.width),round(scale*s.height)]) for s in items}


def text_proof(path, preview):
    """Compare native paragraphs and table cells with extracted physical PDF pages."""
    state=dict(checked=False, checked_paragraphs=0, missing=[], scope="native text frames and table cells")
    if not preview.get("pdf_file"):
        return state
    try:
        import contextlib
        with contextlib.redirect_stdout(sys.stderr):
            try:
                import pymupdf as pdf  # type: ignore
            except ImportError:
                import fitz as pdf  # type: ignore
        import unicodedata
        from collections import Counter
        norm=lambda s:re.sub(r"[\s\u00ad\u200b]+","",unicodedata.normalize("NFKC",s))
        deck=Presentation(str(path))
        with pdf.open(path.parent/preview["pdf_file"]) as doc:
            if len(doc)!=len(deck.slides):
                state["issue"]="page count mismatch"
                return state
            for i,slide in enumerate(deck.slides,1):
                visible=norm(doc[i-1].get_text())
                seen=Counter()
                for s in slide.shapes:
                    frames=([s.text_frame] if s.has_text_frame else
                            [c.text_frame for row in s.table.rows for c in row.cells if not c.is_spanned] if s.has_table else [])
                    for frame in frames:
                        for para in frame.paragraphs:
                            literal=norm(para.text)
                            if not literal:continue
                            state["checked_paragraphs"]+=1
                            seen[literal]+=1
                            if visible.count(literal)<seen[literal]:
                                state["missing"].append(dict(page=i,shape_id=s.shape_id,table=s.has_table,
                                                          text_start=para.text[:60],characters=len(literal)))
        state["checked"]=True
    except Exception as exc:
        state["issue"]=type(exc).__name__
    return state

def refit(path,gaps):
    deck=Presentation(str(path))
    wanted={(it["page"],it["shape_id"]) for it in gaps if not it["table"]}
    edited=[]
    for i,page in enumerate(deck.slides,1):
        for shape in page.shapes:
            if (i,shape.shape_id) not in wanted or not shape.has_text_frame:
                continue
            if shape==page.shapes.title or len(shape.text.strip())<55:
                continue
            pt=fit_dense(shape,force=True)
            if pt:edited.append(dict(page=i,shape_id=shape.shape_id,cap_pt=pt))
    if edited:deck.save(str(path))
    return edited
