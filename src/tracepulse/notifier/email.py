from __future__ import annotations

import os
import smtplib
from dataclasses import dataclass
from email.mime.text import MIMEText
from typing import Optional


@dataclass(frozen=True)
class SmtpConfig:
    host: str
    port: int
    user: str
    password: str
    mail_from: str
    use_tls: bool  # STARTTLS (usually 587)
    use_ssl: bool  # Implicit SSL (usually 465)


def load_smtp_config() -> SmtpConfig:
    host = os.getenv("SMTP_HOST")
    port = int(os.getenv("SMTP_PORT", "587"))
    user = os.getenv("SMTP_USER")
    password = os.getenv("SMTP_PASS")
    mail_from = os.getenv("SMTP_FROM", user or "")
    use_tls = os.getenv("SMTP_USE_TLS", "true").lower() in ("1", "true", "yes")
    use_ssl = os.getenv("SMTP_USE_SSL", "").lower() in ("1", "true", "yes")
    # Heuristic: port 465 typically means implicit SSL, not STARTTLS.
    if port == 465 and not use_ssl:
        use_ssl = True
        use_tls = False
    if not host or not user or not password or not mail_from:
        raise RuntimeError("SMTP 配置缺失：需要 SMTP_HOST/SMTP_USER/SMTP_PASS/SMTP_FROM")
    # Avoid conflicting settings
    if use_ssl and use_tls:
        use_tls = False
    return SmtpConfig(
        host=host,
        port=port,
        user=user,
        password=password,
        mail_from=mail_from,
        use_tls=use_tls,
        use_ssl=use_ssl,
    )


def send_email(*, cfg: SmtpConfig, to_email: str, subject: str, text_body: str) -> None:
    msg = MIMEText(text_body, "plain", "utf-8")
    msg["Subject"] = subject
    msg["From"] = cfg.mail_from
    msg["To"] = to_email

    if cfg.use_ssl:
        server_cls = smtplib.SMTP_SSL
    else:
        server_cls = smtplib.SMTP

    with server_cls(cfg.host, cfg.port, timeout=30) as server:
        server.ehlo()
        if (not cfg.use_ssl) and cfg.use_tls:
            server.starttls()
            server.ehlo()
        server.login(cfg.user, cfg.password)
        server.sendmail(cfg.mail_from, [to_email], msg.as_string())

