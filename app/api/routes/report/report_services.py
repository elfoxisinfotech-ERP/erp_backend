import io
import json
from datetime import datetime, timedelta
from decimal import Decimal
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.inventory.inventory_services import _status
from app.api.routes.invoice.gst import qty
from app.api.routes.report.report_schemas import (
    DailyWork,
    DashboardRead,
    DepartmentYield,
    IncomingShipment,
    LateJob,
    LowStockItem,
    MachineDown,
    MoneySide,
    ProductionReport,
    PurchaseTile,
    ReadyPiece,
    SalesReport,
    DepartmentScrap,
    PlannerJob,
    PlannerOrder,
    PlannerRead,
    SalesSplit,
    SalesTile,
    ScrapPerson,
    ShopReport,
    UnpaidSplit,
)
from app.api.routes.user.user_model import Role, User
from app.api.security.permissions import VIEW_FINANCIALS, role_has


_IST = ZoneInfo("Asia/Kolkata")


def _period_bounds(period: str) -> tuple[datetime, datetime]:
    now = datetime.now(_IST).replace(hour=0, minute=0, second=0, microsecond=0)
    end = now + timedelta(days=1)
    if period == "yesterday":
        return now - timedelta(days=1), now
    if period == "week":
        start = now - timedelta(days=now.weekday())
    elif period == "days7":
        start = now - timedelta(days=6)
    elif period == "month":
        start = now.replace(day=1)
    elif period == "days30":
        start = now - timedelta(days=29)
    elif period == "year":
        start = now.replace(month=1, day=1)
    else:
        start = now
    return start, end


def _month_bounds(month: str) -> tuple[datetime, datetime]:
    try:
        start = datetime.strptime(month, "%Y-%m").replace(tzinfo=_IST)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Month must be YYYY-MM") from exc
    if start.month == 12:
        end = start.replace(year=start.year + 1, month=1)
    else:
        end = start.replace(month=start.month + 1)
    return start, end


def _stamp(value: datetime | None) -> str:
    if value is None:
        return ""
    local = value.astimezone(_IST)
    return f"{local.day}-{local.strftime('%b-%y')}"


def _range_label(start: datetime, end: datetime) -> str:
    last = end.astimezone(_IST)
    closing = last - timedelta(days=1)
    return f"{_stamp(start)} to {_stamp(closing)}"


def _money(value) -> str:
    amount = Decimal(str(value or 0)).quantize(Decimal("0.01"))
    sign = "-" if amount < 0 else ""
    whole, frac = f"{abs(amount):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while head:
            groups.append(head[-2:])
            head = head[:-2]
        whole = ",".join(reversed(groups)) + "," + tail
    return f"{sign}{whole}.{frac}"


def _cell(value: str, style: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(value).replace("\n", "<br/>"), style)


def _register_pdf(company: dict, title: str, start: datetime, end: datetime, rows: list[dict], amount_label: str) -> bytes:
    amount_total = sum((Decimal(str(row["amount"] or 0)) for row in rows), Decimal("0"))
    cgst_total = sum((Decimal(str(row["cgst"] or 0)) for row in rows), Decimal("0"))
    igst_total = sum((Decimal(str(row["igst"] or 0)) for row in rows), Decimal("0"))
    sgst_total = sum((Decimal(str(row["sgst"] or 0)) for row in rows), Decimal("0"))
    center = ParagraphStyle("center", fontName="Helvetica", fontSize=8, leading=10, alignment=1)
    center_bold = ParagraphStyle("centerbold", fontName="Helvetica-Bold", fontSize=8, leading=10, alignment=1)
    name_style = ParagraphStyle("name", fontName="Helvetica-Bold", fontSize=14, leading=17, alignment=1)
    letter = ParagraphStyle("letter", fontName="Helvetica", fontSize=9, leading=12, alignment=1)
    title_style = ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=12, leading=15, alignment=1)
    range_style = ParagraphStyle("range", fontName="Helvetica-Bold", fontSize=10, leading=13, alignment=1)
    head = ParagraphStyle("head", fontName="Helvetica-Bold", fontSize=7, leading=9, alignment=1)
    data = [[
        Paragraph("Date", head),
        Paragraph("Particulars", head),
        Paragraph("Vch Type", head),
        Paragraph("Vch No.", head),
        Paragraph(amount_label, head),
        Paragraph("CGST", head),
        Paragraph("IGST", head),
        Paragraph("SGST", head),
    ]]
    for row in rows:
        data.append([
            _cell(_stamp(row["at"]), center),
            _cell(str(row["particulars"] or ""), center),
            _cell(str(row["vch_type"] or ""), center),
            _cell(str(row["vch_no"] or ""), center),
            _cell(_money(row["amount"]), center),
            _cell(_money(row["cgst"]), center),
            _cell(_money(row["igst"]), center),
            _cell(_money(row["sgst"]), center),
        ])
    data.append([
        "",
        _cell("Total", center_bold),
        "",
        "",
        _cell(_money(amount_total), center_bold),
        _cell(_money(cgst_total), center_bold),
        _cell(_money(igst_total), center_bold),
        _cell(_money(sgst_total), center_bold),
    ])
    table = Table(
        data,
        colWidths=[20 * mm, 46 * mm, 22 * mm, 28 * mm, 24 * mm, 16 * mm, 16 * mm, 16 * mm],
        repeatRows=1,
    )
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke),
        ("LINEBELOW", (0, 0), (-1, 0), 0.6, colors.black),
        ("LINEABOVE", (0, -1), (-1, -1), 0.6, colors.black),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    letterhead = [
        company["name"],
        company["address"],
        company["state"],
        f"GSTIN : {company['gstin']}" if company["gstin"] else "",
        f"Contact : {company['phone']}" if company.get("phone") else "",
        f"E-Mail : {company['email']}" if company.get("email") else "",
    ]
    story = [_cell(line, name_style if index == 0 else letter) for index, line in enumerate(letterhead) if line]
    story.append(Spacer(1, 1.5 * mm))
    story.append(HRFlowable(width="55%", thickness=0.8, color=colors.black, spaceBefore=0, spaceAfter=3 * mm, hAlign="CENTER"))
    story.extend([
        Paragraph(escape(title), title_style),
        Paragraph(escape(_range_label(start, end)), range_style),
        Spacer(1, 4 * mm),
        table,
    ])
    buffer = io.BytesIO()

    def _page(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.drawRightString(A4[0] - 12 * mm, A4[1] - 8 * mm, f"Page {doc.page}")
        canvas.restoreState()

    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=10 * mm,
        rightMargin=10 * mm,
        topMargin=14 * mm,
        bottomMargin=12 * mm,
        title=title,
    )
    document.build(story, onFirstPage=_page, onLaterPages=_page)
    return buffer.getvalue()


_PRODUCT_HOLDS = text(
    """
    SELECT r.quantity::text AS quantity,
           j.id::text AS job_id,
           p.product_name AS job_name,
           so.id::text AS order_id,
           c.name AS customer_name
    FROM stock_reservations r
    LEFT JOIN production_job_inputs i
      ON r.source_type = 'production_job_input' AND i.id = r.source_id
    LEFT JOIN production_jobs j ON j.id = i.job_id
    LEFT JOIN products p ON p.id = j.product_id
    LEFT JOIN sales_order_lines sl
      ON r.source_type = 'sales_order_line' AND sl.id = r.source_id
    LEFT JOIN sales_orders so ON so.id = sl.sales_order_id
    LEFT JOIN customers c ON c.id = so.customer_id
    WHERE r.status = 'held' AND r.product_id = :item_id
    """
)
_MATERIAL_HOLDS = text(
    """
    SELECT r.quantity::text AS quantity,
           j.id::text AS job_id,
           p.product_name AS job_name,
           so.id::text AS order_id,
           c.name AS customer_name
    FROM stock_reservations r
    LEFT JOIN production_job_inputs i
      ON r.source_type = 'production_job_input' AND i.id = r.source_id
    LEFT JOIN production_jobs j ON j.id = i.job_id
    LEFT JOIN products p ON p.id = j.product_id
    LEFT JOIN sales_order_lines sl
      ON r.source_type = 'sales_order_line' AND sl.id = r.source_id
    LEFT JOIN sales_orders so ON so.id = sl.sales_order_id
    LEFT JOIN customers c ON c.id = so.customer_id
    WHERE r.status = 'held' AND r.raw_material_id = :item_id
    """
)


_PLANNER_PAGE = """
WITH dept AS (
  SELECT o.id, o.name, o.default_scrap_percent,
         coalesce(sum(f.output_quantity), 0) AS good,
         coalesce(sum(f.scrap_quantity), 0) AS scrap
  FROM operations o
  LEFT JOIN floor_entries f
    ON f.operation_id = o.id
   AND f.entry_date >= :start_date
   AND f.entry_date < :end_date
  GROUP BY o.id, o.name, o.default_scrap_percent
),
passed AS (
  SELECT DISTINCT s.id,
         s.operation_id,
         j.quantity,
         coalesce(s.standard_scrap_percent, o.default_scrap_percent, 5) AS percent
  FROM production_job_stages s
  JOIN production_jobs j ON j.id = s.job_id
  JOIN operations o ON o.id = s.operation_id
  WHERE (s.completed_at >= :start AND s.completed_at < :end)
     OR s.id IN (
       SELECT f.stage_id
       FROM floor_entries f
       WHERE f.stage_id IS NOT NULL
         AND f.entry_date >= :start_date
         AND f.entry_date < :end_date
     )
),
allowance AS (
  SELECT operation_id, coalesce(sum(quantity * percent / 100), 0) AS allowance
  FROM passed
  GROUP BY operation_id
),
people AS (
  SELECT w.operation_id,
         w.name,
         coalesce(sum(f.output_quantity), 0) AS good,
         coalesce(sum(f.scrap_quantity), 0) AS scrap
  FROM department_workers w
  LEFT JOIN floor_entry_workers fw ON fw.worker_id = w.id
  LEFT JOIN floor_entries f
    ON f.id = fw.entry_id
   AND f.entry_date >= :start_date
   AND f.entry_date < :end_date
   AND f.operation_id = w.operation_id
  GROUP BY w.id, w.operation_id, w.name, w.active
  HAVING w.active
      OR coalesce(sum(f.output_quantity), 0) <> 0
      OR coalesce(sum(f.scrap_quantity), 0) <> 0
),
linked AS (
  SELECT uo.operation_id,
         btrim(u.first_name || ' ' || coalesce(u.last_name, '')) AS name
  FROM user_operations uo
  JOIN users u ON u.id = uo.user_id
)
SELECT
  coalesce((SELECT role_name FROM roles WHERE id = :role_id), '') AS role_name,
  coalesce((
    SELECT json_agg(json_build_object(
      'id', id,
      'customer_name', customer_name,
      'place', place,
      'created_at', created_at,
      'product_name', product_name
    ) ORDER BY ord)
    FROM (
      SELECT so.id,
             c.name AS customer_name,
             coalesce(nullif(c.state, ''), '—') AS place,
             so.created_at,
             (
               SELECT p.product_name
               FROM sales_order_lines sol
               JOIN products p ON p.id = sol.product_id
               WHERE sol.sales_order_id = so.id
               ORDER BY p.product_name
               LIMIT 1
             ) AS product_name,
             row_number() OVER (ORDER BY so.created_at DESC) AS ord
      FROM sales_orders so
      JOIN customers c ON c.id = so.customer_id
      WHERE so.created_at >= :start AND so.created_at < :end
      ORDER BY so.created_at DESC
      LIMIT 24
    ) orders
  ), '[]'::json) AS orders,
  (
    SELECT coalesce(sum(total_amount) FILTER (
      WHERE cgst_amount + sgst_amount + igst_amount > 0
    ), 0)
    FROM invoices
    WHERE created_at >= :start AND created_at < :end
  ) AS gst_sales,
  (
    SELECT coalesce(sum(total_amount) FILTER (
      WHERE cgst_amount + sgst_amount + igst_amount <= 0
    ), 0)
    FROM invoices
    WHERE created_at >= :start AND created_at < :end
  ) AS non_gst_sales,
  coalesce((
    SELECT json_agg(json_build_object(
      'id', id,
      'product_name', product_name,
      'department', department,
      'status', status,
      'due_at', due_at
    ) ORDER BY ord)
    FROM (
      SELECT j.id, p.product_name, o.name AS department, j.status, j.due_at,
             row_number() OVER (ORDER BY j.due_at NULLS LAST, j.created_at DESC) AS ord
      FROM production_jobs j
      LEFT JOIN products p ON p.id = j.product_id
      LEFT JOIN operations o ON o.id = j.current_operation_id
      WHERE j.status <> 'cancelled'
        AND j.created_at < :end
        AND (j.completed_at IS NULL OR j.completed_at >= :start)
      ORDER BY j.due_at NULLS LAST, j.created_at DESC
      LIMIT 24
    ) jobs
  ), '[]'::json) AS jobs,
  (SELECT count(*) FROM raw_materials) AS raw_count,
  (SELECT count(*) FROM products) AS product_count,
  coalesce((
    SELECT json_agg(json_build_object(
      'id', id,
      'product_name', product_name,
      'due_at', due_at,
      'status', status,
      'current_operation_name', current_operation_name
    ) ORDER BY due_at)
    FROM (
      SELECT j.id, p.product_name, j.due_at, j.status, o.name AS current_operation_name
      FROM production_jobs j
      LEFT JOIN products p ON p.id = j.product_id
      LEFT JOIN operations o ON o.id = j.current_operation_id
      WHERE j.due_at >= :start
        AND j.due_at < :end
        AND j.due_at < now()
        AND j.status IN ('pending', 'in_progress', 'awaiting_approval')
      ORDER BY j.due_at
    ) late
  ), '[]'::json) AS late_jobs,
  (
    SELECT count(*)
    FROM invoices
    WHERE status <> 'paid'
      AND created_at >= :start AND created_at < :end
  ) AS unpaid_count,
  (
    SELECT coalesce(sum(total_amount - amount_paid), 0)
    FROM invoices
    WHERE status <> 'paid'
      AND created_at >= :start AND created_at < :end
  ) AS unpaid_total,
  coalesce((
    SELECT json_agg(json_build_object(
      'id', d.id,
      'name', d.name,
      'default_scrap_percent', d.default_scrap_percent::text,
      'good', d.good::text,
      'scrap', d.scrap::text,
      'allowance', coalesce(a.allowance, 0)::text,
      'people', coalesce((
        SELECT json_agg(json_build_object('name', p.name, 'good', p.good::text, 'scrap', p.scrap::text) ORDER BY p.name)
        FROM people p
        WHERE p.operation_id = d.id
      ), '[]'::json),
      'linked', coalesce((
        SELECT json_agg(l.name ORDER BY l.name)
        FROM linked l
        WHERE l.operation_id = d.id
      ), '[]'::json)
    ))
    FROM dept d
    LEFT JOIN allowance a ON a.operation_id = d.id
  ), '[]'::json) AS departments
"""

_TILES_SQL = """
SELECT
  (SELECT count(*) FROM production_jobs WHERE status = 'in_progress') AS jobs,
  (
    SELECT coalesce(sum(output_quantity), 0)::text
    FROM floor_entries
    WHERE entry_date >= :start_date AND entry_date < :end_date
  ) AS good_quantity,
  (
    SELECT coalesce(sum(scrap_quantity), 0)::text
    FROM floor_entries
    WHERE entry_date >= :start_date AND entry_date < :end_date
  ) AS scrap_quantity,
  (
    SELECT count(DISTINCT person)
    FROM attendance
    WHERE signed_in_at < :end
      AND coalesce(signed_out_at, :end) >= :start
  ) AS staff_count,
  coalesce((
    SELECT json_agg(json_build_object('name', name) ORDER BY ord)
    FROM (
      SELECT output_name AS name,
             row_number() OVER (ORDER BY sum(output_quantity) DESC, output_name) AS ord
      FROM floor_entries
      WHERE entry_date >= :start_date AND entry_date < :end_date
      GROUP BY output_name
      ORDER BY sum(output_quantity) DESC, output_name
      LIMIT 3
    ) named
  ), '[]'::json) AS products,
  coalesce((
    SELECT json_agg(json_build_object('name', name) ORDER BY ord)
    FROM (
      SELECT p.product_name AS name,
             row_number() OVER (ORDER BY max(j.updated_at) DESC) AS ord
      FROM production_jobs j
      JOIN products p ON p.id = j.product_id
      WHERE j.status = 'in_progress'
      GROUP BY p.product_name
      ORDER BY max(j.updated_at) DESC
      LIMIT 3
    ) named
  ), '[]'::json) AS fallback_products,
  coalesce((
    SELECT json_agg(json_build_object('person', person) ORDER BY ord)
    FROM (
      SELECT person, row_number() OVER (ORDER BY max(signed_in_at) DESC) AS ord
      FROM attendance
      WHERE signed_in_at < :end
        AND coalesce(signed_out_at, :end) >= :start
      GROUP BY person
      ORDER BY max(signed_in_at) DESC
      LIMIT 3
    ) named
  ), '[]'::json) AS staff,
  (
    SELECT count(DISTINCT po.supplier_id)
    FROM purchase_orders po
    WHERE po.status <> 'cancelled'
      AND po.created_at >= :start AND po.created_at < :end
  ) AS suppliers,
  (
    SELECT coalesce(sum(
      l.quantity * coalesce(l.purchase_rate, l.unit_price)
      * CASE WHEN l.gst THEN (1 + l.gst_percent::numeric / 100) ELSE 1 END
    ), 0)::text
    FROM purchase_orders po
    LEFT JOIN purchase_order_lines l ON l.purchase_order_id = po.id
    WHERE po.status <> 'cancelled'
      AND po.created_at >= :start AND po.created_at < :end
  ) AS spend,
  coalesce((
    SELECT json_agg(json_build_object('state', state) ORDER BY state)
    FROM (
      SELECT DISTINCT s.state
      FROM purchase_orders po
      JOIN suppliers s ON s.id = po.supplier_id
      WHERE po.status <> 'cancelled'
        AND po.created_at >= :start AND po.created_at < :end
        AND s.state <> ''
      ORDER BY s.state
      LIMIT 4
    ) places
  ), '[]'::json) AS purchase_places,
  (
    SELECT count(DISTINCT customer_id)
    FROM invoices
    WHERE created_at >= :start AND created_at < :end
  ) AS customers,
  (
    SELECT coalesce(sum(bundles), 0)
    FROM sales
    WHERE created_at >= :start AND created_at < :end
  ) AS bundles,
  (
    SELECT coalesce(sum(
      (il.taxable_amount + il.cgst_amount + il.sgst_amount + il.igst_amount)
      - il.quantity * coalesce(p.last_purchase_price, 0)
    ), 0)::text
    FROM invoice_lines il
    JOIN invoices i ON i.id = il.invoice_id
    JOIN products p ON p.id = il.product_id
    WHERE i.created_at >= :start AND i.created_at < :end
  ) AS profit,
  coalesce((
    SELECT json_agg(json_build_object('state', state) ORDER BY state)
    FROM (
      SELECT DISTINCT c.state
      FROM invoices i
      JOIN customers c ON c.id = i.customer_id
      WHERE i.created_at >= :start AND i.created_at < :end
        AND c.state <> ''
      ORDER BY c.state
      LIMIT 4
    ) places
  ), '[]'::json) AS sales_places,
  coalesce((
    SELECT json_agg(json_build_object(
      'name', name, 'on_hand', on_hand, 'available', available,
      'price', price, 'profit_each', profit_each
    ) ORDER BY ord)
    FROM (
      SELECT product_name AS name,
             quantity::text AS on_hand,
             free_qty::text AS available,
             sale_price_without_gst::text AS price,
             (sale_price_without_gst - coalesce(last_purchase_price, 0))::text AS profit_each,
             row_number() OVER (
               ORDER BY
                 CASE WHEN :stock_sort = 'price' THEN sale_price_without_gst END DESC NULLS LAST,
                 CASE WHEN :stock_sort = 'each'
                   THEN sale_price_without_gst - coalesce(last_purchase_price, 0) END DESC NULLS LAST,
                 CASE WHEN :stock_sort = 'qty' THEN free_qty END DESC NULLS LAST,
                 product_name
             ) AS ord
      FROM (
        SELECT p.product_name,
               p.quantity,
               p.sale_price_without_gst,
               p.last_purchase_price,
               GREATEST(p.quantity - coalesce(h.held, 0), 0) AS free_qty
        FROM products p
        LEFT JOIN (
          SELECT product_id, sum(quantity) AS held
          FROM stock_reservations
          WHERE status = 'held' AND product_id IS NOT NULL
          GROUP BY product_id
        ) h ON h.product_id = p.id
      ) stock
      ORDER BY
        CASE WHEN :stock_sort = 'price' THEN sale_price_without_gst END DESC NULLS LAST,
        CASE WHEN :stock_sort = 'each'
          THEN sale_price_without_gst - coalesce(last_purchase_price, 0) END DESC NULLS LAST,
        CASE WHEN :stock_sort = 'qty' THEN free_qty END DESC NULLS LAST,
        product_name
      LIMIT 12
    ) ready
  ), '[]'::json) AS ready,
  coalesce((
    SELECT json_agg(json_build_object('name', name) ORDER BY created_at)
    FROM (
      SELECT p.product_name AS name, j.created_at
      FROM production_jobs j
      JOIN products p ON p.id = j.product_id
      WHERE j.status = 'awaiting_approval'
      ORDER BY j.created_at
      LIMIT 8
    ) waiting
  ), '[]'::json) AS approvals,
  coalesce((
    SELECT json_agg(json_build_object(
      'supplier', supplier, 'status', status, 'created_at', created_at,
      'amount', amount, 'load', load
    ) ORDER BY created_at)
    FROM (
      SELECT s.supplier_company_name AS supplier,
             po.status,
             po.created_at,
             coalesce(sum(
               l.quantity * coalesce(l.purchase_rate, l.unit_price)
               * CASE WHEN l.gst THEN (1 + l.gst_percent::numeric / 100) ELSE 1 END
             ), 0)::text AS amount,
             coalesce(sum(l.quantity), 0)::text AS load
      FROM purchase_orders po
      JOIN suppliers s ON s.id = po.supplier_id
      LEFT JOIN purchase_order_lines l ON l.purchase_order_id = po.id
      WHERE po.stock_received = false
        AND po.status <> 'cancelled'
      GROUP BY po.id, s.supplier_company_name, po.status, po.created_at
      ORDER BY po.created_at
    ) shipments
  ), '[]'::json) AS incoming,
  coalesce((
    SELECT json_agg(json_build_object('name', name, 'due', due, 'gst', gst) ORDER BY created_at)
    FROM (
      SELECT c.name,
             (i.total_amount - i.amount_paid)::text AS due,
             (i.cgst_amount + i.sgst_amount + i.igst_amount) > 0 AS gst,
             i.created_at
      FROM invoices i
      JOIN customers c ON c.id = i.customer_id
      WHERE i.status <> 'paid'
      ORDER BY i.created_at
    ) open_invoices
  ), '[]'::json) AS unpaid,
  (
    SELECT coalesce(sum(total_amount) FILTER (
      WHERE cgst_amount + sgst_amount + igst_amount > 0
    ), 0)::text
    FROM invoices
    WHERE created_at >= :start AND created_at < :end
  ) AS gst,
  (
    SELECT coalesce(sum(total_amount) FILTER (
      WHERE cgst_amount + sgst_amount + igst_amount <= 0
    ), 0)::text
    FROM invoices
    WHERE created_at >= :start AND created_at < :end
  ) AS non_gst
"""


class _Row(dict):
    def __getattr__(self, key: str):
        try:
            return self[key]
        except KeyError as error:
            raise AttributeError(key) from error


def _rows(value: object) -> list[_Row]:
    return [_Row(item) for item in _json_list(value)]


class ReportService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def sales_report(self, actor: User) -> SalesReport:
        role = await self.session.get(Role, actor.role_id)
        row = (
            await self.session.execute(
                text(
                    """
                    SELECT
                      (SELECT count(*) FROM sales_orders) AS total_orders,
                      (SELECT count(*) FROM sales_orders WHERE status IN ('open', 'initiated', 'process', 'in_delivery')) AS pending_orders,
                      (SELECT coalesce(sum(total_amount), 0) FROM invoices) AS total_sales,
                      (SELECT coalesce(sum(total_amount), 0) FROM invoices
                        WHERE cgst_amount + sgst_amount + igst_amount > 0) AS gst_sales,
                      (SELECT coalesce(sum(total_amount), 0) FROM invoices
                        WHERE cgst_amount + sgst_amount + igst_amount <= 0) AS non_gst_sales
                    """
                )
            )
        ).one()
        report = SalesReport(total_orders=int(row.total_orders), pending_orders=int(row.pending_orders))
        if not role_has(role.role_name if role else None, VIEW_FINANCIALS):
            return report
        report.total_sales = row.total_sales
        report.gst_sales = row.gst_sales
        report.non_gst_sales = row.non_gst_sales
        return report

    async def production_report(self) -> ProductionReport:
        row = (
            await self.session.execute(
                text(
                    """
                    SELECT
                      count(*) AS total_jobs,
                      count(*) FILTER (WHERE status = 'completed') AS completed_jobs,
                      count(*) FILTER (WHERE status = 'in_progress') AS jobs_in_progress,
                      count(*) FILTER (WHERE status = 'pending') AS pending_jobs
                    FROM production_jobs
                    """
                )
            )
        ).one()
        return ProductionReport(
            total_jobs=int(row.total_jobs),
            completed_jobs=int(row.completed_jobs),
            jobs_in_progress=int(row.jobs_in_progress),
            pending_jobs=int(row.pending_jobs),
        )

    async def inventory_rows(self) -> list[dict]:
        row = (
            await self.session.execute(
                text(
                    """
                    SELECT
                      coalesce((
                        SELECT json_agg(json_build_object(
                          'id', id, 'name', product_name,
                          'quantity', quantity::text, 'alert', alert_quantity::text
                        ) ORDER BY product_name)
                        FROM products
                      ), '[]'::json) AS products,
                      coalesce((
                        SELECT json_agg(json_build_object(
                          'id', id, 'name', name,
                          'quantity', quantity::text, 'alert', alert_quantity::text
                        ) ORDER BY name)
                        FROM raw_materials
                      ), '[]'::json) AS materials,
                      coalesce((
                        SELECT json_object_agg(product_id::text, total::text)
                        FROM (
                          SELECT product_id, sum(quantity) AS total
                          FROM stock_reservations
                          WHERE status = 'held' AND product_id IS NOT NULL
                          GROUP BY product_id
                        ) held_products
                      ), '{}'::json) AS held_products,
                      coalesce((
                        SELECT json_object_agg(raw_material_id::text, total::text)
                        FROM (
                          SELECT raw_material_id, sum(quantity) AS total
                          FROM stock_reservations
                          WHERE status = 'held' AND raw_material_id IS NOT NULL
                          GROUP BY raw_material_id
                        ) held_materials
                      ), '{}'::json) AS held_materials,
                      coalesce((
                        SELECT json_object_agg(product_id::text, total)
                        FROM (
                          SELECT product_id, count(*) AS total
                          FROM production_jobs
                          WHERE status IN ('pending', 'in_progress', 'awaiting_approval')
                          GROUP BY product_id
                        ) making
                      ), '{}'::json) AS making
                    """
                )
            )
        ).one()
        held_products = _json_map(row.held_products)
        held_materials = _json_map(row.held_materials)
        making = _json_map(row.making)
        items: list[dict] = []
        for product in _json_list(row.products):
            snapshot = _status(
                qty(product["quantity"]),
                qty(held_products.get(str(product["id"]), 0)),
                qty(product["alert"]),
                str(product["id"]) in making,
            )
            items.append({"kind": "product", "id": product["id"], "name": product["name"], **snapshot})
        for material in _json_list(row.materials):
            snapshot = _status(
                qty(material["quantity"]),
                qty(held_materials.get(str(material["id"]), 0)),
                qty(material["alert"]),
                False,
            )
            items.append({"kind": "raw_material", "id": material["id"], "name": material["name"], **snapshot})
        return items

    async def inventory_holds(self, kind: str, item_id: UUID) -> list[dict]:
        if kind == "product":
            statement = _PRODUCT_HOLDS
        elif kind == "raw_material":
            statement = _MATERIAL_HOLDS
        else:
            raise HTTPException(status_code=400, detail="kind must be product or raw_material")
        rows = (await self.session.execute(statement, {"item_id": item_id})).mappings()
        holds: list[dict] = []
        for row in rows:
            if row["job_id"]:
                holds.append({
                    "quantity": row["quantity"],
                    "label": row["job_name"] or "Job",
                    "kind": "job",
                    "to": f"/production?job={row['job_id']}",
                })
            elif row["order_id"]:
                holds.append({
                    "quantity": row["quantity"],
                    "label": f"Order · {row['customer_name'] or 'Customer'}",
                    "kind": "order",
                    "to": "/sales",
                })
            else:
                holds.append({
                    "quantity": row["quantity"],
                    "label": "Held stock",
                    "kind": "hold",
                    "to": None,
                })
        return holds

    async def ca_pdf(self, month: str, kind: str) -> tuple[bytes, str]:
        start, end = _month_bounds(month)
        company = (
            await self.session.execute(
                text(
                    """
                    SELECT company_name, address, state, gstin
                    FROM company_settings
                    ORDER BY created_at
                    LIMIT 1
                    """
                )
            )
        ).mappings().first()
        header = {
            "name": ((company["company_name"] if company else None) or "Sai Daya Steel").upper(),
            "address": (company["address"] if company else "") or "",
            "state": (company["state"] if company else "") or "",
            "gstin": (company["gstin"] if company else "") or "",
            "phone": "",
            "email": "",
        }
        if kind == "sales":
            rows = await self._sales_register(start, end)
            title = "Sale GST Register"
            filename = f"sale_report_{month}.pdf"
            amount_label = "Debit<br/>Amount"
        else:
            rows = await self._purchase_register(start, end)
            title = "Purchase Register"
            filename = f"purchase_report_{month}.pdf"
            amount_label = "Credit<br/>Amount"
        return _register_pdf(header, title, start, end, rows, amount_label), filename

    async def _sales_register(self, start: datetime, end: datetime) -> list[dict]:
        rows = (
            await self.session.execute(
                text(
                    """
                    SELECT i.created_at, c.name AS particulars, i.number AS vch_no,
                           i.total_amount AS amount,
                           i.cgst_amount AS cgst,
                           i.igst_amount AS igst,
                           i.sgst_amount AS sgst
                    FROM invoices i
                    JOIN customers c ON c.id = i.customer_id
                    WHERE i.created_at >= :start AND i.created_at < :end
                    ORDER BY i.created_at, i.number
                    """
                ),
                {"start": start, "end": end},
            )
        ).mappings().all()
        return [
            {
                "at": row["created_at"],
                "particulars": row["particulars"],
                "amount": row["amount"],
                "cgst": row["cgst"],
                "igst": row["igst"],
                "sgst": row["sgst"],
                "vch_no": row["vch_no"],
                "vch_type": "Sale GST" if (row["cgst"] or 0) + (row["igst"] or 0) + (row["sgst"] or 0) > 0 else "Sale",
            }
            for row in rows
        ]

    async def _purchase_register(self, start: datetime, end: datetime) -> list[dict]:
        rows = (
            await self.session.execute(
                text(
                    """
                    SELECT po.created_at,
                           s.supplier_company_name AS particulars,
                           numbered.vch_no,
                           coalesce(sum(
                             l.quantity * coalesce(l.purchase_rate, l.unit_price)
                             * CASE WHEN l.gst THEN (1 + l.gst_percent / 100.0) ELSE 1 END
                           ), 0) AS amount,
                           0::numeric AS cgst,
                           0::numeric AS igst,
                           0::numeric AS sgst
                    FROM purchase_orders po
                    JOIN suppliers s ON s.id = po.supplier_id
                    JOIN (
                      SELECT id, row_number() OVER (ORDER BY created_at, id) AS vch_no
                      FROM purchase_orders
                      WHERE status <> 'cancelled'
                    ) numbered ON numbered.id = po.id
                    LEFT JOIN purchase_order_lines l ON l.purchase_order_id = po.id
                    WHERE po.created_at >= :start AND po.created_at < :end
                      AND po.status <> 'cancelled'
                    GROUP BY po.id, po.created_at, s.supplier_company_name, numbered.vch_no
                    ORDER BY po.created_at, numbered.vch_no
                    """
                ),
                {"start": start, "end": end},
            )
        ).mappings().all()
        return [
            {
                "at": row["created_at"],
                "particulars": row["particulars"],
                "amount": row["amount"],
                "cgst": row["cgst"],
                "igst": row["igst"],
                "sgst": row["sgst"],
                "vch_no": str(row["vch_no"]),
                "vch_type": "Purchase",
            }
            for row in rows
        ]

    async def _tiles(self, period: str, show_money: bool, stock_sort: str = "qty") -> dict:
        start, end = _period_bounds(period)
        if stock_sort not in {"qty", "price", "each"} or (not show_money and stock_sort != "qty"):
            stock_sort = "qty"
        params = {
            "start": start,
            "end": end,
            "start_date": start.date(),
            "end_date": end.date(),
            "stock_sort": stock_sort,
        }
        tile = (await self.session.execute(text(_TILES_SQL), params)).one()
        daily = tile
        product_rows = _rows(tile.products) or _rows(tile.fallback_products)
        staff_rows = _rows(tile.staff)
        purchase = tile
        purchase_places = _rows(tile.purchase_places)
        sales = tile
        sales_places = _rows(tile.sales_places)
        ready_rows = _rows(tile.ready)
        approval_rows = _rows(tile.approvals)
        incoming_rows = _rows(tile.incoming)
        unpaid_rows = _rows(tile.unpaid)
        split = tile

        def side(gst: bool) -> MoneySide:
            rows = [row for row in unpaid_rows if bool(row["gst"]) is gst]
            names: list[str] = []
            for row in rows:
                if row["name"] not in names:
                    names.append(row["name"])
                if len(names) == 6:
                    break
            due = sum((Decimal(str(row["due"] or 0)) for row in rows), Decimal("0"))
            return MoneySide(count=len(rows), amount=due if show_money else None, names=names)

        return {
            "daily_work": DailyWork(
                jobs_in_progress=int(daily.jobs or 0),
                good_quantity=daily.good_quantity or 0,
                scrap_quantity=daily.scrap_quantity or 0,
                staff_count=int(daily.staff_count or 0),
                products=[row.name for row in product_rows if row.name],
                staff=[row.person for row in staff_rows if row.person],
            ),
            "purchase_tile": PurchaseTile(
                suppliers=int(purchase.suppliers or 0),
                places=[row.state for row in purchase_places if row.state],
                spend=purchase.spend if show_money else None,
            ),
            "sales_tile": SalesTile(
                customers=int(sales.customers or 0),
                places=[row.state for row in sales_places if row.state],
                profit=sales.profit if show_money else None,
                bundles=int(sales.bundles or 0),
            ),
            "ready_stock": [
                ReadyPiece(
                    name=row["name"],
                    on_hand=row["on_hand"],
                    available=row["available"],
                    price=row["price"] if show_money else None,
                    profit_each=row["profit_each"] if show_money else None,
                )
                for row in ready_rows
            ],
            "approval_names": [row.name for row in approval_rows if row.name],
            "incoming": [
                IncomingShipment(
                    supplier=row["supplier"],
                    status=row["status"],
                    amount=row["amount"] if show_money else None,
                    load=row["load"] or 0,
                    created_at=row["created_at"],
                )
                for row in incoming_rows
            ],
            "unpaid_split": UnpaidSplit(gst=side(True), non_gst=side(False)),
            "sales_split": SalesSplit(
                gst=split.gst if show_money else None,
                non_gst=split.non_gst if show_money else None,
            ),
        }

    async def dashboard(self, actor: User, period: str = "today", stock_sort: str = "qty") -> DashboardRead:
        row = (
            await self.session.execute(
                text(
                    """
                    SELECT
                      coalesce((SELECT role_name FROM roles WHERE id = :role_id), 'staff') AS role_name,
                      (SELECT count(*) FROM production_jobs WHERE status = 'awaiting_approval') AS approvals,
                      (SELECT count(*) FROM invoices WHERE status <> 'paid') AS unpaid,
                      (SELECT coalesce(sum(total_amount - amount_paid), 0) FROM invoices WHERE status <> 'paid') AS unpaid_amount,
                      (SELECT count(*) FROM production_jobs
                        WHERE due_at < now()
                          AND status IN ('pending', 'in_progress', 'awaiting_approval')) AS late_jobs,
                      (SELECT count(*) FROM production_job_stages s
                        JOIN production_jobs j ON j.id = s.job_id
                        WHERE s.problem_reason IS NOT NULL
                          AND j.status IN ('pending', 'in_progress', 'awaiting_approval')) AS open_problems,
                      (SELECT count(*) FROM production_job_stages
                        WHERE assigned_user_id = :user_id AND status = 'active') AS my_jobs,
                      (SELECT count(*) FROM purchase_orders
                        WHERE status IN ('initiated', 'process', 'in_delivery')
                          AND stock_received = false) AS incoming,
                      (SELECT count(*) FROM sales_orders) AS total_orders,
                      (SELECT count(*) FROM sales_orders WHERE status IN ('open', 'initiated', 'process', 'in_delivery')) AS pending_orders,
                      (SELECT coalesce(sum(total_amount), 0) FROM invoices) AS total_sales,
                      (SELECT coalesce(sum(total_amount), 0) FROM invoices
                        WHERE cgst_amount + sgst_amount + igst_amount > 0) AS gst_sales,
                      (SELECT coalesce(sum(total_amount), 0) FROM invoices
                        WHERE cgst_amount + sgst_amount + igst_amount <= 0) AS non_gst_sales,
                      (SELECT count(*) FROM production_jobs) AS total_jobs,
                      (SELECT count(*) FILTER (WHERE status = 'completed') FROM production_jobs) AS completed_jobs,
                      (SELECT count(*) FILTER (WHERE status = 'in_progress') FROM production_jobs) AS jobs_in_progress,
                      (SELECT count(*) FILTER (WHERE status = 'pending') FROM production_jobs) AS pending_jobs,
                      coalesce((
                        SELECT json_agg(json_build_object(
                          'kind', 'product',
                          'id', id,
                          'name', product_name,
                          'on_hand', quantity::text,
                          'minimum', alert_quantity::text,
                          'product_type', product_type
                        ) ORDER BY product_name)
                        FROM products WHERE quantity < alert_quantity
                      ), '[]'::json) AS low_products,
                      coalesce((
                        SELECT json_agg(json_build_object(
                          'name', m.name,
                          'operation_name', o.name
                        ) ORDER BY o.name, m.name)
                        FROM machines m
                        JOIN operations o ON o.id = m.operation_id
                        WHERE m.status = 'down'
                      ), '[]'::json) AS machines_down,
                      coalesce((
                        SELECT json_agg(json_build_object(
                          'kind', 'raw_material',
                          'id', id,
                          'name', name,
                          'on_hand', quantity::text,
                          'minimum', alert_quantity::text
                        ) ORDER BY name)
                        FROM raw_materials WHERE quantity < alert_quantity
                      ), '[]'::json) AS low_materials
                    """
                ),
                {"role_id": actor.role_id, "user_id": actor.id},
            )
        ).one()
        role_name = row.role_name or "staff"
        shortages = [_stock_item(item) for item in _json_list(row.low_products)]
        shortages.extend(_stock_item(item) for item in _json_list(row.low_materials))
        sales = None
        production = None
        if role_name != "staff":
            sales = SalesReport(total_orders=int(row.total_orders), pending_orders=int(row.pending_orders))
            if role_has(role_name, VIEW_FINANCIALS):
                sales.total_sales = row.total_sales
                sales.gst_sales = row.gst_sales
                sales.non_gst_sales = row.non_gst_sales
            production = ProductionReport(
                total_jobs=int(row.total_jobs),
                completed_jobs=int(row.completed_jobs),
                jobs_in_progress=int(row.jobs_in_progress),
                pending_jobs=int(row.pending_jobs),
            )
        show_money = role_has(role_name, VIEW_FINANCIALS)
        tiles = await self._tiles(period, show_money, stock_sort)
        return DashboardRead(
            role_name=role_name,
            sales=sales,
            production=production,
            low_stock=len(shortages),
            low_stock_items=shortages,
            approvals=int(row.approvals or 0),
            unpaid_invoices=int(row.unpaid or 0),
            unpaid_amount=row.unpaid_amount if show_money else None,
            late_jobs=int(row.late_jobs or 0),
            open_problems=int(row.open_problems or 0),
            machines_down=[
                MachineDown(name=item["name"], operation_name=item["operation_name"])
                for item in _json_list(row.machines_down)
                if item.get("name") and item.get("operation_name")
            ],
            my_jobs=int(row.my_jobs or 0),
            incoming_shipments=int(row.incoming or 0),
            **tiles,
        )

    async def planner(self, actor: User, period: str) -> PlannerRead:
        start, end = _period_bounds(period)
        bounds = {
            "start": start,
            "end": end,
            "start_date": start.date(),
            "end_date": end.date(),
            "role_id": actor.role_id,
        }
        page = (await self.session.execute(text(_PLANNER_PAGE), bounds)).one()
        role_name = page.role_name or ""
        show_money = role_has(role_name, VIEW_FINANCIALS)
        order_rows = _json_list(page.orders)
        job_rows = _json_list(page.jobs)
        late_rows = _json_list(page.late_jobs)
        departments = _scrap_departments(_json_list(page.departments))
        billing = page
        counts = page
        unpaid = page
        return PlannerRead(
            orders=[
                PlannerOrder(
                    id=row["id"],
                    label=row["product_name"] or "Order",
                    customer_name=row["customer_name"],
                    place=row["place"],
                    created_at=row["created_at"],
                )
                for row in order_rows
            ],
            gst_sales=billing.gst_sales if show_money else None,
            non_gst_sales=billing.non_gst_sales if show_money else None,
            jobs=[
                PlannerJob(
                    id=row["id"],
                    product_name=row["product_name"],
                    department=row["department"],
                    status=row["status"],
                    due_at=row["due_at"],
                )
                for row in job_rows
            ],
            raw_count=int(counts.raw_count or 0),
            product_count=int(counts.product_count or 0),
            departments=departments,
            late_jobs=[
                LateJob(
                    id=row["id"],
                    product_name=row["product_name"],
                    due_at=row["due_at"],
                    status=row["status"],
                    current_operation_name=row["current_operation_name"],
                )
                for row in late_rows
            ],
            unpaid_count=int(unpaid.unpaid_count or 0),
            unpaid_total=unpaid.unpaid_total if show_money else None,
        )


    async def shop_report(self, actor: User, period: str = "today") -> ShopReport:
        role = await self.session.get(Role, actor.role_id)
        role_name = role.role_name if role else ""
        start, end = _period_bounds(period)
        bounds = {"start": start, "end": end, "start_date": start.date(), "end_date": end.date()}
        yield_rows = (
            await self.session.execute(
                text(
                    """
                    SELECT o.name AS name,
                           coalesce(sum(f.output_quantity), 0) AS good,
                           coalesce(sum(f.scrap_quantity), 0) AS scrap
                    FROM floor_entries f
                    JOIN operations o ON o.id = f.operation_id
                    WHERE f.entry_date >= :start_date AND f.entry_date < :end_date
                    GROUP BY o.name
                    ORDER BY o.name
                    """
                ),
                bounds,
            )
        ).mappings().all()
        late_rows = (
            await self.session.execute(
                text(
                    """
                    SELECT j.id, p.product_name, j.due_at, j.status, o.name AS current_operation_name
                    FROM production_jobs j
                    LEFT JOIN products p ON p.id = j.product_id
                    LEFT JOIN operations o ON o.id = j.current_operation_id
                    WHERE j.due_at >= :start
                      AND j.due_at < :end
                      AND j.due_at < now()
                      AND j.status IN ('pending', 'in_progress', 'awaiting_approval')
                    ORDER BY j.due_at
                    """
                ),
                bounds,
            )
        ).mappings().all()
        money = (
            await self.session.execute(
                text(
                    """
                    SELECT count(*) AS unpaid_count,
                           coalesce(sum(total_amount - amount_paid), 0) AS unpaid_total
                    FROM invoices
                    WHERE status <> 'paid'
                      AND created_at >= :start AND created_at < :end
                    """
                ),
                bounds,
            )
        ).one()
        show_money = role_has(role_name, VIEW_FINANCIALS)
        return ShopReport(
            yields=[
                DepartmentYield(name=row["name"], good=row["good"], scrap=row["scrap"])
                for row in yield_rows
            ],
            late_jobs=[
                LateJob(
                    id=row["id"],
                    product_name=row["product_name"],
                    due_at=row["due_at"],
                    status=row["status"],
                    current_operation_name=row["current_operation_name"],
                )
                for row in late_rows
            ],
            unpaid_count=int(money.unpaid_count or 0),
            unpaid_total=money.unpaid_total if show_money else None,
        )


def _scrap_departments(rows: list[dict]) -> list[DepartmentScrap]:
    route = ["cutting", "shaping", "assembly", "polishing", "coloring", "packaging"]
    built = []
    for row in rows:
        people = [
            ScrapPerson(name=person["name"], good=_pieces(person.get("good")), scrap=_pieces(person.get("scrap")))
            for person in row.get("people") or []
            if person.get("name")
        ]
        known = {person.name for person in people}
        for name in row.get("linked") or []:
            if name and name not in known:
                people.append(ScrapPerson(name=name))
                known.add(name)
        good = _pieces(row.get("good"))
        built.append(
            DepartmentScrap(
                name=row["name"],
                percent=_pieces(row.get("default_scrap_percent") or 5),
                good=good,
                scrap=_pieces(row.get("scrap")),
                allowance=_pieces(row.get("allowance")),
                good_after=good,
                people=people,
            )
        )
    built.sort(key=lambda item: (route.index(item.name.lower()) if item.name.lower() in route else 99, item.name))
    return built


def _pieces(value) -> Decimal:
    return Decimal(str(value or 0)).quantize(Decimal("0.001"))


def _json_list(value: object) -> list[dict]:
    if value is None:
        return []
    parsed = json.loads(value) if isinstance(value, str) else value
    if not isinstance(parsed, list):
        return []
    return [item for item in parsed if isinstance(item, dict)]


def _json_map(value: object) -> dict:
    if value is None:
        return {}
    parsed = json.loads(value) if isinstance(value, str) else value
    return parsed if isinstance(parsed, dict) else {}


def _stock_item(item: dict) -> LowStockItem:
    return LowStockItem(
        kind=str(item.get("kind") or ""),
        id=item["id"],
        name=str(item.get("name") or ""),
        on_hand=item.get("on_hand") or 0,
        minimum=item.get("minimum") or 0,
        product_type=item.get("product_type"),
    )
