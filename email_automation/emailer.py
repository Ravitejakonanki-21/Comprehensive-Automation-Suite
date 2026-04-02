"""
email_automation/emailer.py — SMTP email automation with Jinja2 templates.

Features:
  • SMTP/TLS sending (Gmail, Outlook, custom SMTP)
  • Jinja2 HTML + plain-text template rendering
  • CC / BCC / attachments support
  • Retry on transient SMTP failures
  • Schedule recurring emails via `schedule` lib
  • CSV + JSON delivery log export
  • Independently runnable:  python -m email_automation.emailer

Usage:
    from email_automation.emailer import Emailer
    em = Emailer()
    em.send(to=["you@example.com"], subject="Hello", template="basic", context={"name": "Ravi"})
"""

import csv
import json
import os
import smtplib
import threading
import time
from datetime import datetime
from email import encoders
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Any

import schedule

try:
    from jinja2 import Environment, FileSystemLoader, TemplateNotFound
    _JINJA2 = True
except ImportError:
    _JINJA2 = False

try:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from config import email_cfg
    from utils.logger import get_logger
except ImportError:
    from types import SimpleNamespace  # type: ignore
    email_cfg = SimpleNamespace(  # type: ignore
        smtp_host="smtp.gmail.com", smtp_port=587, use_tls=True,
        sender_email="TODO@gmail.com", sender_password="TODO",
        default_recipient=["TODO@example.com"],
        template_dir=Path("templates"), smtp_retries=2,
    )
    import logging
    def get_logger(name, **kw):  # type: ignore
        logging.basicConfig(level=logging.DEBUG)
        return logging.getLogger(name)

log = get_logger("email_automation.emailer", log_filename="emailer")

# ── Built-in fallback templates (used when templates/ folder is missing) ──────
_BUILTIN_TEMPLATES: dict[str, str] = {
    "basic": """
<!DOCTYPE html>
<html><body style="font-family:Arial,sans-serif;color:#333;padding:20px;">
  <h2>{{ subject }}</h2>
  <p>Hello {{ name }},</p>
  <p>{{ body }}</p>
  <hr><p style="color:#888;font-size:12px;">Sent by Automation Suite</p>
</body></html>""",

    "alert": """
<!DOCTYPE html>
<html><body style="font-family:Arial,sans-serif;padding:20px;">
  <div style="background:#ff4444;color:white;padding:15px;border-radius:6px;">
    <h2>⚠️ ALERT: {{ alert_type }}</h2>
  </div>
  <p><strong>Metric:</strong> {{ metric }}</p>
  <p><strong>Value:</strong> {{ value }}</p>
  <p><strong>Threshold:</strong> {{ threshold }}</p>
  <p><strong>Time:</strong> {{ timestamp }}</p>
  <p style="color:#888;font-size:12px;">Sent by Automation Suite System Monitor</p>
</body></html>""",

    "report": """
<!DOCTYPE html>
<html><body style="font-family:Arial,sans-serif;padding:20px;">
  <h2>📊 {{ report_title }}</h2>
  <p>Generated: {{ timestamp }}</p>
  <table border="1" cellpadding="8" cellspacing="0" style="border-collapse:collapse;width:100%;">
    <tr style="background:#4CAF50;color:white;">
      {% for header in headers %}<th>{{ header }}</th>{% endfor %}
    </tr>
    {% for row in rows %}
    <tr>{% for cell in row %}<td>{{ cell }}</td>{% endfor %}</tr>
    {% endfor %}
  </table>
  <p style="color:#888;font-size:12px;">Sent by Automation Suite</p>
</body></html>""",
}


# ── Delivery log record ───────────────────────────────────────────────────────

class DeliveryRecord:
    __slots__ = ("timestamp", "to", "subject", "template", "status", "error")

    def __init__(self, to: list[str], subject: str, template: str,
                 status: str, error: str = "") -> None:
        self.timestamp = datetime.now().isoformat(timespec="seconds")
        self.to        = "; ".join(to)
        self.subject   = subject
        self.template  = template
        self.status    = status
        self.error     = error

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in self.__slots__}


# ── Emailer ───────────────────────────────────────────────────────────────────

class Emailer:
    """
    SMTP emailer with Jinja2 templates, attachments, scheduling, and logging.
    """

    def __init__(self) -> None:
        self._log:    list[DeliveryRecord] = []
        self._lock    = threading.Lock()
        self._scheduler_thread: threading.Thread | None = None
        self._scheduler_running = False

        # Set up Jinja2 if available
        tpl_dir = Path(email_cfg.template_dir)
        if _JINJA2 and tpl_dir.exists():
            self._jinja_env = Environment(
                loader=FileSystemLoader(str(tpl_dir)),
                autoescape=True,
            )
        else:
            self._jinja_env = None  # type: ignore

        log.info("Emailer ready | smtp=%s:%d | sender=%s",
                 email_cfg.smtp_host, email_cfg.smtp_port, email_cfg.sender_email)

    # ── Template rendering ────────────────────────────────────────────────────

    def render_template(self, template_name: str, context: dict[str, Any]) -> tuple[str, str]:
        """
        Render a Jinja2 template.
        Returns (html_body, plain_text_body).
        Falls back to built-in templates if file not found.
        """
        html = ""
        # Try file-based template first
        if self._jinja_env:
            for ext in (".html", ".jinja2", ".j2", ""):
                try:
                    tpl  = self._jinja_env.get_template(f"{template_name}{ext}")
                    html = tpl.render(**context)
                    break
                except TemplateNotFound:
                    continue

        # Fall back to built-in
        if not html:
            raw = _BUILTIN_TEMPLATES.get(template_name, "")
            if raw and _JINJA2:
                from jinja2 import Template
                html = Template(raw).render(**context)
            else:
                # Plain fallback
                html = f"<p>{context.get('body', str(context))}</p>"

        # Derive plain text by stripping HTML tags
        plain = self._html_to_plain(html)
        return html, plain

    @staticmethod
    def _html_to_plain(html: str) -> str:
        """Rough HTML → plain-text conversion."""
        import re
        text = re.sub(r"<br\s*/?>", "\n", html, flags=re.IGNORECASE)
        text = re.sub(r"<[^>]+>", "", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()

    # ── Message builder ───────────────────────────────────────────────────────

    def _build_message(
        self,
        to:          list[str],
        subject:     str,
        html_body:   str,
        plain_body:  str,
        cc:          list[str] | None = None,
        bcc:         list[str] | None = None,
        attachments: list[str | Path] | None = None,
    ) -> MIMEMultipart:
        msg = MIMEMultipart("alternative")
        msg["From"]    = email_cfg.sender_email
        msg["To"]      = ", ".join(to)
        msg["Subject"] = subject
        if cc:
            msg["Cc"] = ", ".join(cc)

        msg.attach(MIMEText(plain_body, "plain", "utf-8"))
        msg.attach(MIMEText(html_body,  "html",  "utf-8"))

        if attachments:
            msg_mixed = MIMEMultipart("mixed")
            msg_mixed.attach(msg)
            for path in attachments:
                path = Path(path)
                if not path.exists():
                    log.warning("Attachment not found: %s", path)
                    continue
                with open(path, "rb") as f:
                    part = MIMEBase("application", "octet-stream")
                    part.set_payload(f.read())
                encoders.encode_base64(part)
                part.add_header("Content-Disposition", f'attachment; filename="{path.name}"')
                msg_mixed.attach(part)
            return msg_mixed  # type: ignore[return-value]

        return msg

    # ── Core send ─────────────────────────────────────────────────────────────

    def send(
        self,
        to:           list[str] | None = None,
        subject:      str = "Automation Suite Notification",
        template:     str = "basic",
        context:      dict[str, Any] | None = None,
        cc:           list[str] | None = None,
        bcc:          list[str] | None = None,
        attachments:  list[str | Path] | None = None,
        html_body:    str | None = None,   # bypass template if supplied
    ) -> bool:
        """
        Send a single email. Returns True on success, False on failure.
        """
        recipients = to or list(email_cfg.default_recipient)
        ctx        = context or {}
        ctx.setdefault("subject",   subject)
        ctx.setdefault("timestamp", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))

        if html_body:
            html  = html_body
            plain = self._html_to_plain(html)
        else:
            html, plain = self.render_template(template, ctx)

        msg = self._build_message(
            to=recipients, subject=subject, html_body=html, plain_body=plain,
            cc=cc, bcc=bcc, attachments=attachments,
        )

        all_rcpt = recipients + (cc or []) + (bcc or [])
        success  = False
        last_err = ""

        for attempt in range(1, email_cfg.smtp_retries + 2):
            try:
                with smtplib.SMTP(email_cfg.smtp_host, email_cfg.smtp_port,
                                  timeout=15) as server:
                    if email_cfg.use_tls:
                        server.ehlo()
                        server.starttls()
                        server.ehlo()
                    server.login(email_cfg.sender_email, email_cfg.sender_password)
                    server.sendmail(email_cfg.sender_email, all_rcpt, msg.as_string())
                success = True
                log.info("Email sent → %s | subject=%r", recipients, subject)
                break
            except smtplib.SMTPAuthenticationError as exc:
                log.error("SMTP auth failed: %s", exc)
                last_err = f"AuthError: {exc}"
                break   # no point retrying auth failures
            except smtplib.SMTPException as exc:
                log.warning("SMTPException attempt %d: %s", attempt, exc)
                last_err = str(exc)
                if attempt <= email_cfg.smtp_retries:
                    time.sleep(2 ** attempt)
            except OSError as exc:
                log.error("Network error: %s", exc)
                last_err = str(exc)
                break

        status = "sent" if success else "failed"
        with self._lock:
            self._log.append(DeliveryRecord(recipients, subject, template, status, last_err))
        return success

    # ── Scheduling ────────────────────────────────────────────────────────────

    def schedule_email(
        self,
        interval:   str,        # "daily", "hourly", "every:N:unit" e.g. "every:30:minutes"
        at_time:    str | None = None,  # "HH:MM" — for daily only
        **send_kwargs,
    ) -> None:
        """
        Schedule a recurring email.

        Examples:
            emailer.schedule_email("daily", at_time="08:00", to=["x@y.com"], subject="Morning Report")
            emailer.schedule_email("hourly", to=["x@y.com"], subject="Hourly ping")
            emailer.schedule_email("every:15:minutes", to=["x@y.com"], subject="15-min check")
        """
        def _job():
            self.send(**send_kwargs)

        if interval == "daily" and at_time:
            schedule.every().day.at(at_time).do(_job)
            log.info("Scheduled daily email at %s", at_time)
        elif interval == "hourly":
            schedule.every().hour.do(_job)
            log.info("Scheduled hourly email")
        elif interval.startswith("every:"):
            _, n, unit = interval.split(":")
            getattr(schedule.every(int(n)), unit).do(_job)
            log.info("Scheduled email every %s %s", n, unit)
        else:
            log.error("Unknown interval format: %s", interval)
            return

        if not self._scheduler_running:
            self._start_scheduler()

    def _start_scheduler(self) -> None:
        def _run():
            self._scheduler_running = True
            while self._scheduler_running:
                schedule.run_pending()
                time.sleep(1)

        self._scheduler_thread = threading.Thread(target=_run, daemon=True, name="emailer-scheduler")
        self._scheduler_thread.start()
        log.info("Email scheduler thread started")

    def stop_scheduler(self) -> None:
        self._scheduler_running = False
        schedule.clear()

    # ── Convenience senders ───────────────────────────────────────────────────

    def send_alert(self, alert_type: str, metric: str, value: Any, threshold: Any,
                   to: list[str] | None = None) -> bool:
        return self.send(
            to=to, subject=f"⚠️ Alert: {alert_type}",
            template="alert",
            context={"alert_type": alert_type, "metric": metric,
                     "value": value, "threshold": threshold},
        )

    def send_report(self, title: str, headers: list[str], rows: list[list],
                    to: list[str] | None = None) -> bool:
        return self.send(
            to=to, subject=f"📊 Report: {title}",
            template="report",
            context={"report_title": title, "headers": headers, "rows": rows},
        )

    # ── Export ────────────────────────────────────────────────────────────────

    def export_csv(self, path: Path | str | None = None) -> Path:
        path = Path(path or "logs/email_log.csv")
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=DeliveryRecord.__slots__)
            writer.writeheader()
            writer.writerows(r.to_dict() for r in self._log)
        log.info("Email log CSV → %s", path)
        return path

    def export_json(self, path: Path | str | None = None) -> Path:
        path = Path(path or "logs/email_log.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump([r.to_dict() for r in self._log], f, indent=2)
        log.info("Email log JSON → %s", path)
        return path

    def get_log(self) -> list[dict]:
        with self._lock:
            return [r.to_dict() for r in self._log]


# ── Standalone entry point ────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Emailer — Automation Suite")
    parser.add_argument("--to",       required=True, help="Recipient email")
    parser.add_argument("--subject",  default="Test from Automation Suite")
    parser.add_argument("--template", default="basic")
    parser.add_argument("--name",     default="User")
    parser.add_argument("--body",     default="This is a test email from the Automation Suite.")
    args = parser.parse_args()

    em = Emailer()
    ok = em.send(
        to=[args.to], subject=args.subject,
        template=args.template,
        context={"name": args.name, "body": args.body},
    )
    print("Sent!" if ok else "Failed — check logs/emailer.log")
    em.export_csv()
