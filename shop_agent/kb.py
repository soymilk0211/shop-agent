"""Knowledge base: upload/paste -> chunks in SQLite. Retrieval indexes these chunks next to FAQ and shop docs."""
import csv
import io
import re

MAX_BYTES = 2_000_000
EXTS = (".md", ".txt", ".csv", ".pdf")
SIZE, OVERLAP = 400, 60


class KBError(ValueError):
    pass


def chunk_text(text: str, size: int = SIZE, overlap: int = OVERLAP) -> list[tuple[str, str]]:
    """Paragraph-packed chunks of ~size chars carrying the previous chunk's tail as overlap.
    Returns [(section, text)]; section is the nearest markdown heading."""
    out: list[tuple[str, str]] = []
    section, buf, buf_sec = "", "", ""

    def flush():
        nonlocal buf
        if buf.strip():
            out.append((buf_sec, buf.strip()))
            buf = buf[-overlap:] if overlap else ""

    for para in re.split(r"\n\s*\n", text.replace("\r\n", "\n")):
        para = para.strip()
        if not para:
            continue
        m = re.match(r"#{1,6}\s*(.+)", para)
        if m and "\n" not in para:
            flush()
            buf = ""
            section = m.group(1).strip()
            continue
        if not buf.strip():
            buf_sec = section
        if len(para) > size:  # one huge paragraph: sliding window
            flush()
            step = size - overlap
            for i in range(0, len(para), step):
                out.append((section, para[i:i + size]))
                if i + size >= len(para):
                    break
            buf, buf_sec = para[-overlap:] if overlap else "", section
            continue
        if len(buf) + len(para) > size:
            flush()
            buf_sec = section
        buf += ("\n" if buf.strip() else "") + para
    flush()
    # a trailing chunk that is only overlap from the previous one adds nothing
    return [c for k, c in enumerate(out) if k == 0 or c[1] not in out[k - 1][1]]


def csv_rows(text: str) -> list[tuple[str, str]]:
    """One chunk per row: 'col：value｜col：value'. Section names the row by its first column."""
    try:
        rows = list(csv.DictReader(io.StringIO(text)))
    except csv.Error as e:
        raise KBError("CSV 格式無法解析") from e
    if not rows or not rows[0]:
        raise KBError("CSV 沒有資料列")
    out = []
    for n, r in enumerate(rows, 1):
        cells = [(k.strip(), (v or "").strip()) for k, v in r.items() if k and (v or "").strip()]
        if cells:
            out.append((f"第 {n} 列：{cells[0][1]}", "｜".join(f"{k}：{v}" for k, v in cells)))
    return out


def pdf_pages(data: bytes) -> list[tuple[str, str]]:
    try:
        from pypdf import PdfReader
    except ImportError as e:
        raise KBError("讀取 PDF 需要安裝 pypdf（pip install pypdf）") from e
    try:
        pages = [(p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages]
    except Exception as e:  # pypdf raises many types on malformed files
        raise KBError("PDF 無法解析") from e
    return [(f"第 {n} 頁", t) for n, t in enumerate(pages, 1) if t.strip()]


def decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp950"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            pass
    raise KBError("無法判讀文字編碼（請用 UTF-8）")


def add_doc(db, title: str, filename: str, data: bytes) -> int:
    """Parse by extension, chunk, store. Returns doc id."""
    title = title.strip() or filename
    ext = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in filename else ".txt"
    if ext not in EXTS:
        raise KBError("僅支援 .md .txt .csv .pdf")
    if len(data) > MAX_BYTES:
        raise KBError("檔案太大（上限 2 MB）")
    if ext == ".csv":
        chunks = csv_rows(decode(data))
    elif ext == ".pdf":
        chunks = [(sec, c) for sec, t in pdf_pages(data) for _, c in chunk_text(t)]
    else:
        chunks = chunk_text(decode(data))
    if not chunks:
        raise KBError("文件內容是空的")
    doc_id = db.x("INSERT INTO kb_docs(title,kind) VALUES(?,?)", (title, ext[1:]))
    with db.lock:
        db.conn.executemany("INSERT INTO kb_chunks(doc_id,idx,section,text) VALUES(?,?,?,?)",
                            [(doc_id, i, s, c) for i, (s, c) in enumerate(chunks, 1)])
        db.conn.commit()
    db.touch()
    return doc_id


def add_pasted(db, title: str, text: str) -> int:
    return add_doc(db, title or "貼上的文字", "pasted.md", text.encode())


def delete_doc(db, doc_id: int) -> None:
    db.x("DELETE FROM kb_docs WHERE id=?", (doc_id,))  # chunks cascade
    db.touch()


def list_docs(db) -> list[dict]:
    return db.q("""SELECT d.*, (SELECT COUNT(*) FROM kb_chunks WHERE doc_id=d.id) chunks
                   FROM kb_docs d ORDER BY d.id""")
