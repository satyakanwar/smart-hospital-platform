"""Invoice PDF rendering and storage (local directory or Azure Blob Storage via managed identity)."""
from __future__ import annotations

from contextlib import asynccontextmanager

import io
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .config import settings
from .models import Invoice


def render_invoice_pdf(inv: Invoice, patient_label: str) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title=inv.invoice_number)
    styles = getSampleStyleSheet()
    story = [Paragraph("CityCare Multi-Specialty Hospital", styles["Title"]),
             Paragraph(f"Invoice {inv.invoice_number} &middot; {inv.type.upper()} &middot; "
                       f"{inv.issued_at:%d %b %Y}", styles["Normal"]),
             Paragraph(f"Patient: {patient_label}", styles["Normal"]), Spacer(1, 12)]
    rows = [["Code", "Description", "Qty", "Unit (INR)", "Amount (INR)"]]
    rows += [[c.code, c.description, f"{c.quantity:g}", f"{c.unit_price:,.2f}", f"{c.amount:,.2f}"] for c in inv.lines]
    rows += [["", "", "", "Subtotal", f"{inv.subtotal:,.2f}"], ["", "", "", "Tax", f"{inv.tax:,.2f}"],
             ["", "", "", "Total", f"{inv.total:,.2f}"]]
    table = Table(rows, colWidths=[80, 220, 40, 70, 90])
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, len(inv.lines)), 0.4, colors.grey),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                               ("ALIGN", (2, 0), (-1, -1), "RIGHT"), ("FONTSIZE", (0, 0), (-1, -1), 9)]))
    story += [table, Spacer(1, 18), Paragraph("Synthetic demonstration data. Not a real bill.", styles["Italic"])]
    doc.build(story)
    return buf.getvalue()


@asynccontextmanager
async def _blob_service():
    """Connection string when configured (e.g. a VM without managed identity), otherwise managed identity."""
    from azure.storage.blob.aio import BlobServiceClient

    if settings.blob_connection_string:
        async with BlobServiceClient.from_connection_string(settings.blob_connection_string) as svc:
            yield svc
        return
    from azure.identity.aio import DefaultAzureCredential

    async with DefaultAzureCredential() as cred, BlobServiceClient(settings.blob_account_url, credential=cred) as svc:
        yield svc


async def store(name: str, data: bytes) -> str:
    if settings.storage_backend == "blob":
        async with _blob_service() as svc:
            blob = svc.get_blob_client(settings.blob_container, name)
            await blob.upload_blob(data, overwrite=True, content_type="application/pdf")
        return f"blob://{settings.blob_container}/{name}"
    path = Path(settings.invoice_dir) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return f"file://{path}"


async def load(ref: str) -> bytes:
    if ref.startswith("blob://"):
        container, name = ref[len("blob://"):].split("/", 1)
        async with _blob_service() as svc:
            stream = await svc.get_blob_client(container, name).download_blob()
            return await stream.readall()
    return Path(ref[len("file://"):]).read_bytes()
