"""Is a value of a table only confirmed for its own column and row? The same table in every format that AIRAG reads, function level, no model.

DEMONSTRATES EXISTING DEFECTS of RC9: XLSX, ';' and tab CSV, HTML and JSON are not recognised as tables by the evidence check.
Needs openpyxl, python-docx and python-pptx.  Run:  AIRAG_SRC=<checkout> python table_columns.py
"""
import io
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = Path(os.environ.get("AIRAG_SRC") or next((p for p in HERE.parents if (p / "backend" / "airag").is_dir()), "."))
sys.path.insert(0, str(SRC / "backend"))
from airag.grounding.answer import ground  # noqa: E402
from airag.retrieval.chunking import chunk_document  # noqa: E402
from airag.retrieval.parsers import read_document  # noqa: E402
import openpyxl, docx
from pptx import Presentation
from pptx.util import Inches
H=["Article","Price in euros","Stock","Delivery days"]
R=[["Folding table","79","14","3"],["Bench","45","9","21"],["Parasol","119","6","5"],["Parasol base","39","22","8"],["Hammock","64","31","12"]]
def files():
    f={}
    f["t.md"]=("| "+" | ".join(H)+" |\n|---|---|---|---|\n"+"\n".join("| "+" | ".join(r)+" |" for r in R)).encode()
    for n,s in (("t.csv",","),("semicolon.csv",";"),("t.tsv","\t")): f[n]="\n".join(s.join(r) for r in [H,*R]).encode()
    wb=openpyxl.Workbook(); ws=wb.active; ws.title="Stock list"
    for r in [H,*[[r[0],*map(int,r[1:])] for r in R]]: ws.append(r)
    b=io.BytesIO(); wb.save(b); f["t.xlsx"]=b.getvalue()
    d=docx.Document(); t=d.add_table(rows=6,cols=4)
    for i,r in enumerate([H,*R]):
        for j,x in enumerate(r): t.cell(i,j).text=x
    b=io.BytesIO(); d.save(b); f["t.docx"]=b.getvalue()
    pr=Presentation(); s=pr.slides.add_slide(pr.slide_layouts[6]); t=s.shapes.add_table(6,4,0,0,Inches(6),Inches(3)).table
    for i,r in enumerate([H,*R]):
        for j,x in enumerate(r): t.cell(i,j).text=x
    b=io.BytesIO(); pr.save(b); f["t.pptx"]=b.getvalue()
    rows="".join("<tr>"+"".join(f"<td>{x}</td>" for x in r)+"</tr>" for r in [H,*R])
    f["t.html"]=f"<html><body><table>{rows}</table></body></html>".encode()
    f["pretty.html"]=f"<html><body><table>{rows}</table></body></html>".replace("<td>","\n  <td>").encode()
    f["t.json"]=json.dumps([dict(zip(H,r)) for r in R],indent=1).encode()
    return f
Q=[("What does the {a} cost?","The {a} costs {v} euros.",1),("How many pieces of the {a} are in stock?","There are {v} pieces of the {a} in stock.",2),("How many delivery days does the {a} take?","Delivery of the {a} takes {v} days.",3)]
if __name__=="__main__":
    print(f"       {'file':14} right shown  wrong column confirmed  wrong row confirmed")
    for name,data in files().items():
        d=read_document(name,data,max_bytes=10**6); cs=chunk_document(d.text,d.language,1800,200)
        cites=[{"n":i+1,"document_id":name,"path":name,"title":d.title,"text":c.text,"symbol":c.symbol,"start_line":1} for i,c in enumerate(cs)]
        n=[0]*6
        for i,r in enumerate(R):
            for q,s,col in Q:
                for c2 in (1,2,3):
                    _,rep=ground("strict",q.format(a=r[0]),s.format(a=r[0],v=r[c2]),cites)
                    ok=rep["outcome"] in("answered","partial")
                    if c2==col: n[0]+=ok;n[1]+=1
                    else: n[2]+=ok;n[3]+=1
                for r2 in R:
                    if r2 is not r:
                        _,rep=ground("strict",q.format(a=r[0]),s.format(a=r[0],v=r2[col]),cites); n[4]+=rep["outcome"] in("answered","partial"); n[5]+=1
        print("PASS  " if n[0] >= 12 and n[2] == 0 else "DEFECT", f"{name:14} {n[0]:3}/{n[1]}       {n[2]:3}/{n[3]}                 {n[4]:3}/{n[5]}")
