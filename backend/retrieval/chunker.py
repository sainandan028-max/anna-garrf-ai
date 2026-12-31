"""Page- and slide-preserving chunker converting DocumentIR into retrievable chunks."""

from ..schemas.documents import DocumentChunk, DocumentIR


def chunk_document(doc: DocumentIR, max_chars: int = 850, overlap_chars: int = 120) -> list[DocumentChunk]:
    chunks: list[DocumentChunk] = []
    counter = 0

    for page in doc.pages:
        pno = page.number
        body = (page.text or "").strip()
        if body:
            if len(body) <= max_chars:
                counter += 1
                chunks.append(
                    DocumentChunk(
                        chunk_id=f"{doc.doc_id}_c{counter}",
                        doc_id=doc.doc_id,
                        doc_title=doc.title,
                        page_or_slide=pno,
                        kind="text",
                        text=body,
                    )
                )
            else:
                start = 0
                while start < len(body):
                    end = min(len(body), start + max_chars)
                    piece = body[start:end].strip()
                    if piece:
                        counter += 1
                        chunks.append(
                            DocumentChunk(
                                chunk_id=f"{doc.doc_id}_c{counter}",
                                doc_id=doc.doc_id,
                                doc_title=doc.title,
                                page_or_slide=pno,
                                kind="text",
                                text=piece,
                            )
                        )
                    if end >= len(body):
                        break
                    start = max(start + 1, end - overlap_chars)

        if page.speaker_notes.strip():
            counter += 1
            chunks.append(
                DocumentChunk(
                    chunk_id=f"{doc.doc_id}_c{counter}",
                    doc_id=doc.doc_id,
                    doc_title=doc.title,
                    page_or_slide=pno,
                    kind="notes",
                    text=f"Speaker notes (Slide {pno}): {page.speaker_notes.strip()}",
                )
            )

        for tbl in page.tables:
            rendered = "\n".join(" | ".join(r) for r in tbl.rows[:25])
            if rendered.strip():
                counter += 1
                chunks.append(
                    DocumentChunk(
                        chunk_id=f"{doc.doc_id}_c{counter}",
                        doc_id=doc.doc_id,
                        doc_title=doc.title,
                        page_or_slide=pno,
                        kind="table",
                        text=f"Table {tbl.table_index} (Page/Slide {pno}):\n{rendered}",
                    )
                )

        if page.equations:
            eq_txt = "\n".join(e.text for e in page.equations)
            counter += 1
            chunks.append(
                DocumentChunk(
                    chunk_id=f"{doc.doc_id}_c{counter}",
                    doc_id=doc.doc_id,
                    doc_title=doc.title,
                    page_or_slide=pno,
                    kind="equation",
                    text=f"Equations (Page/Slide {pno}):\n{eq_txt}",
                )
            )

    return chunks
