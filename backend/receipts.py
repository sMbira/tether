"""Receipt rendering utilities for Tether booking fee and full payment receipts."""

from __future__ import annotations

import html
from typing import Any


SERVICE_LABELS = {
    "in_clinic": "In-Clinic Veterinary Visit",
    "telemedicine": "Telemedicine Video Consultation",
    "home_visit": "Mobile Home Visit",
}

METHOD_LABELS = {
    "card": "Credit / Debit Card",
    "mpesa": "Mobile Money (M-Pesa)",
    "bank_transfer": "Bank Transfer",
    "cash": "Cash at Clinic",
}


def build_receipt_payload(appointment: dict[str, Any], receipt_type: str) -> dict[str, Any]:
    """Build structured receipt metadata for 'booking' or 'full' receipts."""
    is_full = receipt_type == "full"
    booking_fee = float(appointment["booking_fee"])
    consultation_fee = float(appointment["consultation_fee"])
    total_amount = float(appointment["total_amount"])
    pets_count = int(appointment.get("pets_count") or 1)
    pets_label = appointment.get("pets_summary") or f"{appointment['pet_name']} ({appointment['pet_species']})"
    consult_desc = (
        f"Veterinary Consultation Fee ({appointment['vet_name']} — {pets_count} pets)"
        if pets_count > 1
        else f"Veterinary Consultation Fee ({appointment['vet_name']})"
    )

    if is_full:
        receipt_number = appointment["full_receipt_number"]
        paid_at = appointment["full_paid_at"] or appointment["updated_at"]
        title = "Full Payment Receipt"
        status_label = "PAID IN FULL"
        line_items = [
            {"label": "Booking Reservation Fee (Previously Paid)", "amount": booking_fee},
            {"label": consult_desc, "amount": consultation_fee},
        ]
        amount_this_receipt = consultation_fee
        total_paid_to_date = total_amount
        balance_remaining = 0.0
    else:
        receipt_number = appointment["booking_receipt_number"]
        paid_at = appointment["booking_paid_at"] or appointment["created_at"]
        title = "Booking Fee Receipt"
        status_label = "BOOKING FEE PAID"
        line_items = [
            {"label": f"Appointment Slot Booking Fee ({pets_count} pet{'s' if pets_count != 1 else ''})", "amount": booking_fee},
        ]
        amount_this_receipt = booking_fee
        total_paid_to_date = booking_fee
        balance_remaining = consultation_fee if appointment["payment_status"] != "fully_paid" else 0.0

    return {
        "receipt_type": receipt_type,
        "receipt_title": title,
        "receipt_number": receipt_number,
        "status_label": status_label,
        "paid_at": paid_at,
        "reference_code": appointment["reference_code"],
        "owner_name": appointment["owner_name"],
        "owner_email": appointment["owner_email"],
        "owner_phone": appointment["owner_phone"],
        "pet_name": pets_label,
        "pet_species": f"{pets_count} pet{'s' if pets_count != 1 else ''}" if pets_count > 1 else appointment["pet_species"],
        "pets_count": pets_count,
        "vet_name": appointment["vet_name"],
        "clinic_name": appointment["clinic_name"],
        "service_type": SERVICE_LABELS.get(appointment["service_type"], appointment["service_type"]),
        "scheduled_at": appointment["scheduled_at"],
        "payment_method": METHOD_LABELS.get(appointment["payment_method"], appointment["payment_method"]),
        "line_items": line_items,
        "booking_fee": round(booking_fee, 2),
        "consultation_fee": round(consultation_fee, 2),
        "total_appointment_cost": round(total_amount, 2),
        "amount_this_receipt": round(amount_this_receipt, 2),
        "total_paid_to_date": round(total_paid_to_date, 2),
        "balance_remaining": round(balance_remaining, 2),
    }


def render_receipt_text(receipt: dict[str, Any]) -> str:
    """Render a clean plain-text receipt."""
    lines = [
        "============================================================",
        f"TETHER VETERINARY PLATFORM — {receipt['receipt_title'].upper()}",
        "============================================================",
        f"Receipt Number : {receipt['receipt_number']}",
        f"Status         : {receipt['status_label']}",
        f"Date Paid      : {receipt['paid_at']}",
        f"Booking Ref    : {receipt['reference_code']}",
        "------------------------------------------------------------",
        f"Client         : {receipt['owner_name']} ({receipt['owner_email']})",
        f"Phone          : {receipt['owner_phone']}",
        f"Pet            : {receipt['pet_name']} ({receipt['pet_species']})",
        f"Veterinarian   : {receipt['vet_name']} — {receipt['clinic_name']}",
        f"Service        : {receipt['service_type']}",
        f"Scheduled For  : {receipt['scheduled_at']}",
        f"Payment Method : {receipt['payment_method']}",
        "------------------------------------------------------------",
        "CHARGES:",
    ]
    for item in receipt["line_items"]:
        lines.append(f"  - {item['label']:<44} ${item['amount']:>7.2f}")
    lines.extend(
        [
            "------------------------------------------------------------",
            f"Total Appointment Cost : ${receipt['total_appointment_cost']:>8.2f}",
            f"Amount This Receipt    : ${receipt['amount_this_receipt']:>8.2f}",
            f"Total Paid To Date     : ${receipt['total_paid_to_date']:>8.2f}",
            f"Remaining Balance Due  : ${receipt['balance_remaining']:>8.2f}",
            "============================================================",
            "Thank you for trusting Tether with your pet's care!",
            "Support: Tether@gmail.com | (123) 456-7890",
        ]
    )
    return "\n".join(lines) + "\n"


def render_receipt_html(receipt: dict[str, Any]) -> str:
    """Render a standalone printable HTML receipt suitable for download & Save-as-PDF."""
    esc = html.escape
    is_full = receipt["receipt_type"] == "full"
    accent = "#0f5c52" if is_full else "#1d4ed8"
    badge_bg = "#dcfce7" if is_full else "#dbeafe"
    badge_fg = "#14532d" if is_full else "#1e3a8a"

    rows_html = "".join(
        f"<tr><td>{esc(item['label'])}</td><td class='amt'>${item['amount']:.2f}</td></tr>"
        for item in receipt["line_items"]
    )
    note_html = (
        "<p class='note'>This document confirms <strong>payment in full</strong> for your Tether veterinary appointment. No further balance is due.</p>"
        if is_full
        else f"<p class='note'>This document confirms payment of your <strong>booking reservation fee</strong>. A remaining consultation balance of <strong>${receipt['balance_remaining']:.2f}</strong> is payable upon completion or via your Tether account to receive your Full Payment Receipt.</p>"
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>{esc(receipt['receipt_title'])} - {esc(receipt['receipt_number'])}</title>
<style>
  body {{ font-family: Arial, Helvetica, sans-serif; background: #f3f7f4; color: #1f2937; margin: 0; padding: 28px 16px; }}
  .receipt {{ max-width: 680px; margin: 0 auto; background: #ffffff; border-radius: 12px; box-shadow: 0 8px 24px rgba(0,0,0,0.08); overflow: hidden; border: 1px solid #e5e7eb; }}
  .header {{ background: {accent}; color: #ffffff; padding: 24px 28px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px; }}
  .header h1 {{ margin: 0; font-size: 1.5em; }}
  .header p {{ margin: 4px 0 0; opacity: 0.9; font-size: 0.92em; }}
  .badge {{ background: {badge_bg}; color: {badge_fg}; padding: 6px 14px; border-radius: 999px; font-weight: bold; font-size: 0.85em; }}
  .body {{ padding: 26px 28px; }}
  .meta-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 14px 20px; margin-bottom: 22px; font-size: 0.94em; }}
  .meta-box {{ background: #f9fafb; border: 1px solid #e5e7eb; border-radius: 8px; padding: 12px 14px; }}
  .meta-box strong {{ color: #111827; }}
  table {{ width: 100%; border-collapse: collapse; margin: 14px 0 18px; }}
  th, td {{ padding: 11px 10px; border-bottom: 1px solid #e5e7eb; text-align: left; }}
  th {{ background: #f3f4f6; font-size: 0.9em; color: #374151; }}
  td.amt, th.amt {{ text-align: right; white-space: nowrap; }}
  .summary {{ max-width: 340px; margin-left: auto; }}
  .summary td {{ border-bottom: none; padding: 6px 8px; }}
  .summary tr.total td {{ border-top: 2px solid #111827; font-weight: bold; font-size: 1.08em; padding-top: 10px; }}
  .note {{ background: #f8fafc; border-left: 4px solid {accent}; padding: 12px 14px; border-radius: 4px; font-size: 0.92em; line-height: 1.5; margin-top: 20px; }}
  .footer {{ text-align: center; padding: 16px 24px 24px; color: #6b7280; font-size: 0.86em; }}
  .print-btn {{ display: inline-block; margin-top: 10px; background: {accent}; color: white; border: none; padding: 10px 18px; border-radius: 6px; font-weight: bold; cursor: pointer; }}
  @media print {{ body {{ background: white; padding: 0; }} .receipt {{ box-shadow: none; border: none; }} .print-btn {{ display: none; }} }}
</style>
</head>
<body>
  <div class="receipt">
    <div class="header">
      <div>
        <h1>Tether Veterinary Care</h1>
        <p>{esc(receipt['receipt_title'])} &bull; #{esc(receipt['receipt_number'])}</p>
      </div>
      <span class="badge">{esc(receipt['status_label'])}</span>
    </div>
    <div class="body">
      <div class="meta-grid">
        <div class="meta-box">
          <strong>Client Details</strong><br>
          {esc(receipt['owner_name'])}<br>
          {esc(receipt['owner_email'])}<br>
          {esc(receipt['owner_phone'])}
        </div>
        <div class="meta-box">
          <strong>Appointment Details</strong><br>
          Booking Ref: <strong>{esc(receipt['reference_code'])}</strong><br>
          Pet: {esc(receipt['pet_name'])} ({esc(receipt['pet_species'])})<br>
          Vet: {esc(receipt['vet_name'])} ({esc(receipt['clinic_name'])})<br>
          Service: {esc(receipt['service_type'])}<br>
          Scheduled: {esc(receipt['scheduled_at'])}
        </div>
      </div>

      <p style="font-size:0.92em; color:#374151; margin-bottom:6px;">
        <strong>Payment Date:</strong> {esc(receipt['paid_at'])} &nbsp;&bull;&nbsp;
        <strong>Payment Method:</strong> {esc(receipt['payment_method'])}
      </p>

      <table>
        <thead>
          <tr><th>Description</th><th class="amt">Amount (USD)</th></tr>
        </thead>
        <tbody>
          {rows_html}
        </tbody>
      </table>

      <table class="summary">
        <tr><td>Total Appointment Cost:</td><td class="amt">${receipt['total_appointment_cost']:.2f}</td></tr>
        <tr><td>Amount Paid (This Receipt):</td><td class="amt">${receipt['amount_this_receipt']:.2f}</td></tr>
        <tr><td>Total Paid To Date:</td><td class="amt">${receipt['total_paid_to_date']:.2f}</td></tr>
        <tr class="total"><td>Remaining Balance Due:</td><td class="amt">${receipt['balance_remaining']:.2f}</td></tr>
      </table>

      {note_html}
    </div>
    <div class="footer">
      <p>Tether Veterinary Care &bull; 123 Pet Lane, Vet City, VC 12345 &bull; Tether@gmail.com &bull; (123) 456-7890</p>
      <button class="print-btn" onclick="window.print()">Print / Save as PDF</button>
    </div>
  </div>
</body>
</html>
"""
