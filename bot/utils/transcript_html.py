from __future__ import annotations

from html import escape


TRANSCRIPT_CSS = r"""
  :root{color-scheme:light;--green:#008c45;--green-dark:#06633b;--green-soft:#e9f5ed;--ink:#173528;--muted:#60766a;--line:#dce9e0;--paper:#fff;--canvas:#f1f7f3;--red:#b42332;--red-soft:#fff0f0;--shadow:0 20px 60px rgba(13,54,34,.10)}
  *{box-sizing:border-box}
  body{margin:0;padding:clamp(16px,4vw,48px);background:radial-gradient(ellipse at 12% 0%,#dcefe2 0,transparent 36%),var(--canvas);color:var(--ink);font:15px/1.6 'DM Sans',Inter,Segoe UI,Arial,sans-serif}
  .transcript{max-width:900px;margin:0 auto}
  .hero{position:relative;display:flex;align-items:center;gap:18px;padding:clamp(22px,4vw,36px);overflow:hidden;border-radius:24px;background:linear-gradient(125deg,#075b36,#008c45 65%,#31a667);color:#fff;box-shadow:var(--shadow)}
  .hero:after{position:absolute;right:-42px;bottom:-92px;width:250px;height:250px;border:1px solid rgba(255,255,255,.16);border-radius:50%;content:'';box-shadow:0 0 0 26px rgba(255,255,255,.035),0 0 0 54px rgba(255,255,255,.025)}
  .brand-mark{display:grid;place-items:center;flex:0 0 54px;width:54px;height:54px;border:1px solid rgba(255,255,255,.32);border-radius:17px;background:rgba(255,255,255,.12);font-size:27px}
  .hero-copy{position:relative;z-index:1;min-width:0;flex:1}.eyebrow{margin:0 0 5px;color:#c9f3d9;font-size:11px;font-weight:800;letter-spacing:.16em;text-transform:uppercase}
  h1{margin:0;font-size:clamp(21px,4vw,31px);line-height:1.2;letter-spacing:-.035em;overflow-wrap:anywhere}.hero-subtitle{margin:8px 0 0;color:#e3f7ea;font-size:14px}
  .status{position:relative;z-index:1;flex:0 0 auto;padding:7px 12px;border:1px solid rgba(255,255,255,.3);border-radius:999px;background:rgba(255,255,255,.13);font-size:12px;font-weight:750}.status-accepted{background:#e5fff0;color:#075b36}.status-rejected{background:#fff0f0;color:#8f1d2c}.status-closed{background:#e7edf0;color:#344b43}
  .facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:11px;margin:16px 0}.fact,.section{border:1px solid var(--line);border-radius:17px;background:var(--paper);box-shadow:0 8px 26px rgba(13,54,34,.045)}
  .fact{min-width:0;padding:15px 17px}.fact-label{display:block;margin-bottom:5px;color:var(--muted);font-size:11px;font-weight:750;letter-spacing:.08em;text-transform:uppercase}.fact-value{display:block;color:var(--ink);font-size:14px;font-weight:700;overflow-wrap:anywhere}
  .section{margin-top:14px;padding:clamp(18px,3vw,26px)}.section-head{display:flex;align-items:center;gap:10px;margin:0 0 15px}.section-icon{display:grid;place-items:center;width:34px;height:34px;border-radius:11px;background:var(--green-soft);font-size:17px}.section h2{margin:0;font-size:17px;letter-spacing:-.02em}.section-caption{margin:-10px 0 17px;color:var(--muted);font-size:13px}
  .description{margin:0;white-space:pre-wrap;overflow-wrap:anywhere;color:#334d40}.conversation{display:grid;gap:11px}.message{display:grid;grid-template-columns:38px minmax(0,1fr);gap:11px;padding:14px;border:1px solid #e6eee8;border-radius:15px;background:#fbfdfb}.avatar{display:grid;place-items:center;width:38px;height:38px;border-radius:13px;background:var(--green-soft);color:var(--green-dark);font-size:12px;font-weight:850}.message-main{min-width:0}.message-meta{display:flex;flex-wrap:wrap;align-items:baseline;gap:7px 11px;margin-bottom:5px}.author{color:var(--ink);font-size:13px;font-weight:800}.time{color:var(--muted);font-size:11px}.message-text{white-space:pre-wrap;overflow-wrap:anywhere;color:#304b3d;font-size:14px}.message-tag{display:inline-flex;margin:5px 5px 0 0;padding:2px 8px;border-radius:999px;background:#edf2ee;color:#52685d;font-size:10px;font-weight:750}.message-tag.deleted{background:var(--red-soft);color:var(--red)}.attachments{display:flex;flex-wrap:wrap;gap:7px;margin-top:9px}.attachment{display:inline-flex;align-items:center;max-width:100%;gap:6px;padding:6px 10px;border:1px solid var(--line);border-radius:9px;color:var(--green-dark);background:#fff;font-size:12px;font-weight:700;text-decoration:none;overflow-wrap:anywhere}.attachment:hover{border-color:var(--green);background:var(--green-soft)}.attachment-image{padding:4px}.attachment-image img{display:block;max-width:min(420px,100%);max-height:360px;border-radius:6px;object-fit:contain}
  .notice{padding:15px 17px;border:1px solid #bfe2ca;border-radius:14px;background:var(--green-soft);color:#28583d;white-space:pre-wrap;overflow-wrap:anywhere}.notice.rejected{border-color:#f1c8cc;background:var(--red-soft);color:#842430}.empty{padding:25px;border:1px dashed #cbdccf;border-radius:14px;color:var(--muted);text-align:center;background:#fbfdfb}
  footer{display:flex;justify-content:space-between;gap:12px;margin:17px 4px 0;color:#789083;font-size:11px}.footer-brand{font-weight:800;color:var(--green-dark)}
  @media(max-width:560px){body{padding:12px}.hero{align-items:flex-start;flex-wrap:wrap;gap:12px;border-radius:19px}.brand-mark{width:45px;height:45px;flex-basis:45px;border-radius:14px}.status{margin-left:57px}.facts{grid-template-columns:repeat(2,minmax(0,1fr))}.fact{padding:12px}.message{grid-template-columns:32px minmax(0,1fr);gap:9px;padding:11px}.avatar{width:32px;height:32px;border-radius:11px}footer{flex-direction:column;gap:2px}}
  @media print{body{padding:0;background:#fff}.hero,.fact,.section{box-shadow:none}.hero{print-color-adjust:exact;-webkit-print-color-adjust:exact}.message{break-inside:avoid}.section{break-inside:avoid}}
"""


def transcript_document(*, title: str, subtitle: str, icon: str, status: str,
                        tone: str, content: str, document_title: str) -> bytes:
    tone_class = tone if tone in {"accepted", "rejected", "closed"} else ""
    safe_title = escape(str(document_title))
    html = f"""<!doctype html>
<html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#008c45"><title>{safe_title}</title><style>{TRANSCRIPT_CSS}</style></head>
<body><div class="transcript"><header class="hero"><div class="brand-mark" aria-hidden="true">{escape(str(icon))}</div>
<div class="hero-copy"><p class="eyebrow">Insel Bot · Vorgangsprotokoll</p><h1>{escape(str(title))}</h1><p class="hero-subtitle">{escape(str(subtitle))}</p></div>
<span class="status {('status-' + tone_class) if tone_class else ''}">{escape(str(status))}</span></header>
<main>{content}</main><footer><span class="footer-brand">Insel Bot</span><span>Dieses Protokoll wurde beim Abschluss automatisch erstellt.</span></footer></div></body></html>"""
    return html.encode("utf-8")


def transcript_fact(label: str, value: str) -> str:
    return f'<div class="fact"><span class="fact-label">{escape(str(label))}</span><strong class="fact-value">{escape(str(value or "—"))}</strong></div>'
